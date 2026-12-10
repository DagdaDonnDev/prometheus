"""
What of the chat goes to the model each time.

The whole chat is always kept (and shown). The model gets the newest
messages that fit its window; whatever no longer fits is covered by a
rolling summary, written in the background before it's needed — never by
deleting messages (that used to happen, and with it everything the model
had said before).
"""

from typing import List, Dict
from core.you.tabs import Tab


MAX_MESSAGES = 20
SUMMARIZE_OLDEST = 10


class ContextManager:
    def __init__(self, llm_engine):
        self.llm = llm_engine

    def messages_for(self, tab: Tab, reserve_chars: int = 0, reply_tokens: int = 0) -> List[Dict]:
        """
        The messages to send now, never waiting on a summary.

        Step 1: the newest MAX_MESSAGES (half on low power), plus the summary
        Step 2: and no more than fits the model's window. 20 messages plus
                this question's library passages could pass 4096 tokens, and
                Ollama then quietly drops the START of the chat — the owner:
                "it doesn't remember the context". reserve_chars = what else
                goes in (instructions, passages); reply_tokens = the room this
                reply may take (650 for steps, more when thinking it through —
                it used to keep room for 300 only, so long answers pushed the
                chat out of the window while they were being written).
        Step 3: the last reply always goes in — at least its end, which is
                what "go on" carries on from
        """
        from core.ai.llm import CUT_SHORT_NOTE
        cfg = self.llm.config
        limit = MAX_MESSAGES // 2 if getattr(cfg, "low_power_active", False) else MAX_MESSAGES
        history = tab.history
        first = max(0, len(history) - limit)
        # (the "say go on" line is for the person, not the model)
        # An answer worked out in the sandbox carries its program and output, so
        # the model can retrace it ("now for 20 m", "why that number?")
        from core.sandbox import code_note
        from core.ai.tool_calls import tools_note
        body = [{"role": m["role"], "content": m["content"].replace(CUT_SHORT_NOTE, "").rstrip()
                 + code_note(m.get("code")) + tools_note(m.get("tools"))
                 if m["role"] == "assistant" else m["content"]} for m in history[first:]]
        upto = min(getattr(tab, "summary_upto", 0), len(history))
        head = ([{"role": "system", "content": f"[Conversation summary so far: {tab.summary}]"}]
                if tab.summary else [])
        # ~3.5 characters per token; keep the reply's tokens and a margin free
        room = reply_tokens or getattr(cfg, "max_tokens", 300)
        budget = int((self._window(tab) - room - 200) * 3.5)
        budget -= reserve_chars + sum(len(m["content"]) for m in head)
        kept, used = [], 0
        for m in reversed(body):                    # newest first
            if kept and used + len(m["content"]) > budget:
                left = budget - used
                if m["role"] == "assistant" and not any(k["role"] == "assistant" for k in kept) \
                        and left > 300:
                    kept.append({"role": "assistant", "content": "…" + m["content"][-left:]})
                break
            kept.append(m)
            used += len(m["content"])
        start = len(history) - len(kept)            # first message sent as it is
        tab._first_sent = start                     # (not saved: should_summarize reads it)
        # The whole chat went in word for word: the summary isn't needed. (A
        # summary with upto 0 is from before this change — it stands for
        # messages already gone, so it always goes.)
        if start == 0 and upto > 0:
            head = []
        return head + list(reversed(kept))

    RECALL_WORDS = 110              # each earlier line, cut around what matches
    RECALL_LINES = 2

    def recall(self, tab: Tab, topic: str) -> str:
        """
        Earlier lines of this chat about the same thing that are no longer in
        the model's view (messages_for sets where its view starts) — so it can
        still say what it told them. Owner: "it has a very hard time remembering
        things it previously said".

        Step 1: the messages before the view (not the summary's — those are
                summarised, but a summary has no amounts or steps word for word)
        Step 2: those on the subject (core/ai/librarian.relevant), most of the
                subject's words first, the assistant's own replies first on ties
        Step 3: at most two, each cut to the part that matches
        """
        from core.ai.librarian import coverage, relevant, subject_words
        from core.answers.confidence import trim_passage
        start = min(getattr(tab, "_first_sent", 0), len(tab.history))
        if start == 0 or not subject_words(topic):
            return ""
        scored = []
        for i, m in enumerate(tab.history[:start]):
            text = m.get("content", "")
            if m.get("role") not in ("user", "assistant") or not relevant(topic, text):
                continue
            hits, _ = coverage(topic, text)
            scored.append((hits, m["role"] == "assistant", i, m))
        if not scored:
            return ""
        picked = sorted(scored, key=lambda x: (x[0], x[1], x[2]), reverse=True)[:self.RECALL_LINES]
        lines = []
        for _, _, _, m in sorted(picked, key=lambda x: x[2]):        # in the order they were said
            who = "You said" if m["role"] == "assistant" else "They said"
            lines.append(f'- {who}: "{trim_passage(m["content"], topic, self.RECALL_WORDS)}"')
        return ("From earlier in this chat (no longer in view above) — use it if it helps, "
                "and keep to what was said:\n" + "\n".join(lines))

    def _window(self, tab: Tab) -> int:
        """The speaker's window for this tab, in tokens (8,192 on our own server, else 4,096)."""
        cfg = self.llm.config
        context_for = getattr(self.llm, "context_for", None)
        if context_for is None:
            return getattr(cfg, "context_window", 4096)
        return context_for(cfg.model_for_tab(tab.id) if hasattr(cfg, "model_for_tab") else "")

    # What one summary call may read: the librarian's window is 4,096 tokens,
    # and ten long answers (~20,000 characters) went to it at once — Ollama
    # cut the start, so the summary only knew the end
    SUMMARY_CHARS = 9000
    REPLY_CHARS = 1200              # each reply's first part — the answer itself
    QUESTION_CHARS = 400

    def summarise_job(self, tab: Tab):
        """
        Step 1 (window thread): what to summarise — the messages between the
                last summary and the start of what's sent (the gap), as much
                of it as one call can read. Returns ((start, end, first message), text).
        Step 2 (background thread): llm.summarize(text).
        Step 3 (window thread): apply_summary().
        """
        start = min(getattr(tab, "summary_upto", 0), len(tab.history))
        stop = max(start, min(getattr(tab, "_first_sent", start), len(tab.history)))
        lines, size, end = [], len(tab.summary or ""), start
        for i in range(start, stop):
            m = tab.history[i]
            cap = self.REPLY_CHARS if m["role"] == "assistant" else self.QUESTION_CHARS
            text = m["content"] if len(m["content"]) <= cap else m["content"][:cap] + " …"
            line = f"{'YOU' if m['role'] == 'assistant' else 'THEM'}: {text}"
            if lines and size + len(line) > self.SUMMARY_CHARS:
                break
            lines.append(line)
            size += len(line)
            end = i + 1
        text = "\n".join(lines)
        if tab.summary:
            text = f"Previous summary: {tab.summary}\n\nContinuation:\n{text}"
        first = tab.history[start] if end > start else None
        return (start, end, first), text

    @staticmethod
    def apply_summary(tab: Tab, job, new_summary: str) -> bool:
        """The summary now stands for the first `end` messages — only if the
        chat is still the one summarised (it may have changed meanwhile).
        The messages stay in the chat."""
        start, end, first = job
        if not new_summary or end <= start or len(tab.history) < end or \
                getattr(tab, "summary_upto", 0) != start or tab.history[start] is not first:
            return False
        tab.summary = new_summary
        tab.summary_upto = end
        return True

    def should_summarize(self, tab: Tab) -> bool:
        """
        Messages have left the model's window and the summary doesn't cover
        them yet (it used to wait for 10+ messages, so for a while long
        answers just vanished). One to spare is fine; two or more → summarise.
        """
        gap = getattr(tab, "_first_sent", 0) - min(getattr(tab, "summary_upto", 0), len(tab.history))
        return gap >= 2
