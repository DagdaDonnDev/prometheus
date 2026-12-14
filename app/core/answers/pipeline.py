"""
Query Pipeline — the decision layers in one place
=================================================
Everything that decides HOW to answer lives here, with no UI code.
The window (ui/main_window.py) only handles threads, widgets and the
voice. The phone app (phone/) doesn't run this: it asks a Hub that does
(core/hub/brain.py), over WiFi.

Flow for every query:
    route()                    Step 1: intent + domain tiers + Training Path flag
    Training Path (optional)   DerivationEngine.run() — see core/training/
    prepare_knowledge()        Steps 2–10 of the Knowledge Path:
        2  tiered retrieval
        3  source sufficiency gate
        4  contradiction detection
        5  decision gate (+ sufficiency override)
        6  LLM bounds
        7  memory relevance filter (+ map context)
        8  system prompt
        9  status message for the user
        10 CLARIFY → questions only, no LLM call
    Step 11 (streaming + voice) is done by the front end.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from core.answers.intent_router import IntentRouter, RoutingPlan
from core.ai.librarian import Facts, facts_block, loose_block, relevant, steps_block, subject_words
from core.ai.reply_format import writes_code
from core.library.figures import wants_picture
from core.answers.tracer import short
from core.answers.sufficiency_gate import SourceSufficiencyGate
from core.answers.contradiction import ContradictionDetector
from core.answers.decision_gate import DecisionGate, ResponseMode
from core.ai.llm_bounds import build_bounds, COMPANION_PERSONALITY
from core.answers.intent_router import Intent
from core.answers.memory_filter import MemoryRelevanceFilter

# Companion tab only looks things up when the message is about these
COMPANION_TOPICS = [
    "stoic", "frankl", "camus", "jung", "aristotle", "epictetus", "aurelius",
    "seneca", "thoreau", "walden", "nietzsche", "philosoph", "psycholog",
    "existential", "absurd", "meaning of life", "buddh", "ethics", "virtue",
]

CRISIS_PROMPT = """
Someone has just told you they may want to die or hurt themselves. Nothing matters more right now.
- Be warm, calm and direct. Short sentences. No lists, no lectures.
- Take it seriously. Ask if they're safe right now.
- Encourage them to reach a real person today: someone they trust nearby, or the local
  emergency number or a crisis line if there's any way to reach one.
- Stay with them. Ask what's going on. Don't change the subject.
- Don't promise everything will be fine.
""".strip()

# Short follow-ups that ask about the previous answer ("why?", "yes but why")
FOLLOW_UP_STARTS = (
    "why", "how come", "how so", "what do you mean", "are you sure", "really",
    "says who", "based on what", "source", "proof", "explain", "but why",
    "yes but", "ok but", "okay but", "how do you know", "what makes",
    "go on", "continue", "keep going", "carry on", "and then", "what next", "next step",
)
# "go on" after a reply that was cut short (or any reply): carry on from there
CONTINUE_WORDS = ("go on", "continue", "keep going", "carry on", "and then", "what next",
                  "next step", "more please", "finish it", "finish that")
CONTINUE_NOTE = ("They want you to CONTINUE your last reply from exactly where it stopped. "
                 "Don't repeat what you already said — pick up at the next step.")


# "What did you say about the iodine?", "remind me what I told you about my sister"
_RECALL = re.compile(r"\b(what (did|was it) (you|i) (say|said|tell|told|mention)|you (said|told me|mentioned)|"
                     r"i (said|told you|mentioned)|remind me|(do|did) you remember|said (earlier|before)|"
                     r"earlier you|you were saying|what was (that|the) .{0,30}\bagain)\b", re.I)
RECALL_NOTE = ("They're asking about something said earlier in THIS chat. Answer from the conversation "
               "— what you or they said, as it was said — not from the library. If it isn't in the "
               "conversation, say you don't see it in this chat.")


# "what?", "huh?", "I don't get it" — they didn't follow the last reply (owner, 2026-12-11: Cave Johnson
# answered "what?" with a brand-new "SHEEP OF FURY" instead of saying it again plainly)
_CLARIFY = re.compile(r"^\s*(?:wait,?\s*)?(?:what|wha|huh|eh|sorry|pardon|come again|say (?:that|it) again|"
                      r"what\?+\s*what|what do you mean|what does that mean|what are you (?:on about|talking about|"
                      r"saying)|i don'?t (?:get it|understand|follow)|you lost me|that makes no sense|"
                      r"that doesn'?t make sense|meaning what)\s*[?!.]*\s*$", re.I)


def wants_clarify(text: str) -> bool:
    return bool(_CLARIFY.match(text or ""))


def clarify_note(reply: str) -> str:
    """Say the last reply again, simpler — nothing new."""
    text = " ".join((reply or "").split())
    start = text if len(text) <= 240 else text[:240] + "…"
    return ("They didn't follow your last reply" + (f" (it began: \"{start}\")" if start else "") +
            ". Say the same thing again, simpler and clearer, in a few short sentences — in character, but add "
            "nothing new and make nothing up. If it was a joke, say plainly what you meant.")


def wants_recall(text: str) -> bool:
    return bool(_RECALL.search(text or ""))


def continue_note(reply: str) -> str:
    """
    "go on": where the last reply stopped, in its own words, so the speaker
    picks up there — the bare instruction left a 1.7B model guessing what
    "it" was, with a page of library text in between.
    Stopped inside a program: carry on the program, in a code block (owner,
    2026-12-10: the snake script's "continue" came back as giant headings and
    a list of facts about the game's history).
    """
    from core.ai.llm import CUT_SHORT_NOTE
    from core.ai.reply_format import ends_in_code, last_code_lines
    text = (reply or "").replace(CUT_SHORT_NOTE.strip(), "").strip()
    if ends_in_code(text):
        return ("They said \"go on\": your last reply was cut off in the middle of the program. It ended with "
                f"these lines:\n{last_code_lines(text)}\nWrite the REST of the program only, starting from the "
                "line after those, inside one ```python block. Don't repeat lines already written, don't start "
                "again, no history or facts — then one short line on how to run it.")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return CONTINUE_NOTE
    end = lines[-1] if len(lines[-1]) >= 40 or len(lines) == 1 else " ".join(lines[-2:])
    end = end if len(end) <= 220 else "…" + end[-220:]
    return ("They said \"go on\": CONTINUE your last reply from where it stopped. It ended with: "
            f"\"{end}\". Carry on from the next step or point — don't start again and don't repeat "
            "what you've said. If you've already given everything the library has on it, say so in "
            "a sentence instead of going over it again under new numbers.")
FOLLOW_UP_NOTE = (
    "FOLLOW-UP: they're asking about your previous answer. Explain the reasoning "
    "behind it, using the sources above. If the sources don't support something "
    "you said, say so plainly and correct it."
)


def _with_method(addendum: str, question: str, intent: str, tab_id: str, trace=None) -> str:
    """
    How to think this kind of question through, from the thinking guide
    (core/answers/methods.py) — after the answer's own rules. Not on the medical
    section: there the books' steps and the safety rules lead.
    """
    if tab_id == "medical":
        return addendum
    from core.answers.methods import method_note, shape
    note = method_note(question, intent)
    if trace is not None and note:
        trace.method = shape(question, intent)
    return (addendum + "\n\n" + note).strip() if note else addendum


def previous_question(tab, current: str) -> str:
    """
    What they were last asking about, in their own words, or "".

    Step 1: the user's messages before this one (the current one is already
            in the history)
    Step 2: skip back over "go on" and bare "why?" — they name nothing. The
            second "go on" in a row used to be "about" the first "go on", and
            the subject was gone (owner: "I ask it to go on and it doesn't
            know what I'm asking about")
    Step 3: a question that leans on the one before ("what's the story of
            it?") takes that one with it: "tell me about halo the game what's
            the story of it?"
    """
    users = [m["content"] for m in getattr(tab, "history", []) if m.get("role") == "user"]
    if users and users[-1].strip() == current.strip():
        users = users[:-1]
    picked = []
    for text in reversed(users[-6:]):
        if wants_continue(text) or not subject_words(text):
            if picked:
                break
            continue
        picked.insert(0, text)
        if not leans_on_last(text) or len(picked) >= 2:
            break
    if picked:
        return " ".join(picked)
    return users[-1] if users else ""


def last_reply(tab) -> str:
    """The assistant's last reply in the tab, or ""."""
    replies = [m["content"] for m in getattr(tab, "history", []) if m.get("role") == "assistant"]
    return replies[-1] if replies else ""


# Words that point back at what was just being talked about
_LEANS_BACK = re.compile(r"\b(it|its|it's|they|them|their|theirs|he|him|his|she|her|hers|that|this|"
                         r"those|these|one|ones|more|story|lore|plot|ending|sequel|sequels|else|"
                         r"too|also|same|another)\b", re.I)


def leans_on_last(text: str) -> bool:
    """A short message that refers back ("what's the story of it?", "the game")."""
    q = text.lower()
    return len(q.split()) <= 10 and bool(_LEANS_BACK.search(q))


_INTERESTING = re.compile(
    r"\b(tell|teach|give|show) me (something|anything|a fact|some facts?|a thing)\b.*"
    r"\b(interesting|cool|fun|new|random|surprising|weird|amazing)\b|"
    r"\b(random|fun|interesting|cool) fact\b|\bsurprise me\b|\bteach me something\b|"
    r"\btell me something\s*[.!?]*$", re.I)


def wants_something_interesting(text: str) -> bool:
    """ "tell me something interesting", "random fact", "surprise me" """
    return bool(_INTERESTING.search(text.strip()))


def wants_continue(text: str) -> bool:
    """ "go on", "continue", "keep going" — carry on from the last reply."""
    q = text.lower().strip(" ?!.")
    return len(q.split()) <= 5 and q.startswith(CONTINUE_WORDS)


def is_follow_up(text: str) -> bool:
    q = text.lower().strip(" ?!.")
    return len(q.split()) <= 6 and (q.startswith(FOLLOW_UP_STARTS) or q in ("why", "how", "source"))


# Training results that are shown to the user; anything else falls back
TRAINING_SHOW_STATUSES = {"DERIVED", "NEEDS_DATA"}

BOUNDARY_SIGNALS = {
    "emergency": "🚨 Emergency mode — immediate action protocol",
    "safe_mode": "🛡 Safe mode — limited sources, conservative guidance only",
    "clarify":   "❓ Clarification needed before proceeding",
    "cautious":  "⚠ Caution mode — verify before acting",
}



def _facts_note(facts) -> str:
    """The librarian's answer for the log."""
    if facts.failed:
        return "(couldn't be asked)"
    if facts.found and facts.text:
        return short(facts.text, 500)
    said = short(getattr(facts, "raw", ""), 160)
    return "NOT FOUND" + (f" (it wrote: {said})" if said and said.upper() != "NOT FOUND" else "")


def _name_phrase(text: str) -> str:
    """Lower-case words only, "(series)" dropped: "Magic: The Gathering" → "magic the gathering"."""
    text = re.sub(r"\([^)]*\)", " ", text or "")
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def picture_note(lines: List[str], asked: bool) -> str:
    """What the speaker is told about pictures under its reply."""
    if lines:
        captioned = any(" — " in l for l in lines)
        return ("A picture is shown under your reply (you can show pictures — never say you can't): "
                + "; ".join(lines) + ". Say in a few words that it's there"
                + ("; describe it only by its caption above." if captioned else
                   " — you can't see it: say only what the library's words here say about the "
                   "thing, no colours or shapes they don't mention.")
                + " No \"Source:\" line — sources are listed under your reply.")
    if asked:
        return ("They'd like to see a picture, and the library has none of this — say that in a few words of "
                "your own.")
    return ""


def _trace_librarian(trace, facts):
    """Time, words and Ollama's timing for the librarian's call."""
    trace.librarian_ms = facts.ms
    trace.librarian_text = _facts_note(facts)
    st = getattr(facts, "stats", None) or {}
    if st:
        trace.librarian_stats = (f"load {st.get('load_ms', 0)} ms · read {st.get('prompt_tokens', 0)} "
                                 f"tokens {st.get('prompt_eval_ms', 0)} ms · wrote "
                                 f"{st.get('gen_tokens', 0)} tokens {st.get('gen_ms', 0)} ms")


@dataclass
class PreparedAnswer:
    """Everything a front end needs to finish the answer."""
    system_prompt: str
    mode:          ResponseMode
    intent:        str
    sufficiency:   str                 # SUFFICIENT / WEAK / CONFLICTING / NONE
    status_text:   str = ""            # short note for the status bar / snackbar
    clarify_text:  str = ""            # non-empty → show this, skip the LLM
    images:        List[str] = field(default_factory=list)   # page images of the passages used
    sources:       List[str] = field(default_factory=list)   # "Book, p. 12" for each passage used
    # The same, as records a click can open (source to page, owner 2026-12-04):
    # {"label", "kind": book|wiki|note|text, "domain", "source", "page", "passage", "title"}
    source_links:  List[Dict] = field(default_factory=list)
    # What changes every message (facts found, rules for this answer, tone).
    # It travels WITH the newest message instead of in system_prompt, so the
    # model can reuse its memory of the chat so far: Ollama skips re-reading
    # whatever starts the same as last time (with_turn_context below).
    turn_context:  str = ""
    # What the question is about, in their words (the last question carried
    # along for "go on", "what's the story of it?") — the window uses it to
    # find earlier lines of the chat that have left the model's view
    topic:         str = ""
    # The passages the speaker was given (book and Wikipedia text) — a high-risk
    # answer is checked against them afterwards (core/answers/verify.py)
    passages:      List[str] = field(default_factory=list)
    # The library fell short (core/library/gaps.py): why ("nothing", "no steps",
    # "missing") and what to read about — the window records it once the answer is shown
    gap:           str = ""
    gap_topic:     str = ""

    @property
    def full_prompt(self) -> str:
        """Everything the speaker is told, in order (for tests and the trace)."""
        return "\n\n".join(x for x in (self.system_prompt, self.turn_context) if x)


def with_turn_context(messages: List[Dict], turn_context: str) -> List[Dict]:
    """
    The chat to send: history unchanged (so it matches what the model read
    last time), and this message's context put in front of the newest
    message only. The saved history keeps just what the person typed.
    """
    if not turn_context or not messages or messages[-1].get("role") != "user":
        return messages
    last = dict(messages[-1])
    last["content"] = (f"[For this reply — not part of their message]\n{turn_context}\n\n"
                       f"[Their message]\n{last['content']}")
    return messages[:-1] + [last]


class QueryPipeline:

    def __init__(self, memory, knowledge, llm, map_engine=None):
        self.config        = getattr(llm, "config", None)
        self.memory        = memory
        self.knowledge     = knowledge
        self.llm           = llm
        self.map_engine    = map_engine
        self.router        = IntentRouter()
        self.sufficiency   = SourceSufficiencyGate()
        self.contradiction = ContradictionDetector()
        self.gate          = DecisionGate()
        self.mem_filter    = MemoryRelevanceFilter()
        from core.ai.librarian import Librarian
        self.librarian     = Librarian(llm)

    # ── Step 1 ─────────────────────────────────────────────────────────────

    def route(self, user_input: str, tab_id: str, trace=None, tab=None) -> RoutingPlan:
        """
        Which kind of answer, and which path. With the tab (the window passes
        it): "go on" is the same kind of answer as the question it continues
        (a how-to stays a how-to — it was routed as a fresh "explain", got
        different passages and "Explain it simply"), and a message that leans
        on the last one never takes the Training Path, which can't see the
        conversation ("go on", "why?", "what about step 3" all went there in
        Chemistry, Electronics, Build and Navigation).
        """
        plan = self.router.route(user_input, tab_id)
        prev = previous_question(tab, user_input) if tab is not None else ""
        if prev and not plan.is_crisis:
            if wants_continue(user_input):
                plan = self.router.route(prev, tab_id)
                plan.use_training_path = False
            elif is_follow_up(user_input) or leans_on_last(user_input) or not subject_words(user_input):
                plan.use_training_path = False
        if trace:
            trace.intent           = plan.intent.value
            trace.is_strict        = plan.is_strict
            trace.allow_discussion = plan.allow_discussion
        return plan

    # ── Training Path helpers ──────────────────────────────────────────────

    @staticmethod
    def training_should_show(result: Dict) -> bool:
        return result.get("status") in TRAINING_SHOW_STATUSES

    @staticmethod
    def training_fallback_note(result: Dict) -> str:
        """Chat note explaining why a derivation fell back. Empty = say nothing."""
        reason = result.get("reason", "")
        if not reason or result.get("status") == "NO_MATCH":
            return ""
        return f"🧮 {reason} This answer is from the library."

    # ── Steps 2–10 ─────────────────────────────────────────────────────────

    def decide(self, user_input: str, tab_id: str, top_score: int, suff, has_contradiction: bool,
               intent=None):
        """
        The four checks together → the answer's mode (DIRECT, CAUTIOUS, …):
          Step 1: the decision gate, from the top confidence score, how many
                  sources, and the sufficiency verdict (conflict / complete)
          Step 2: sufficiency can only tighten it (WEAK → at least CAUTIOUS,
                  NONE / CONFLICTING → SAFE_MODE; emergencies never downgraded)
          Step 3: passages that say opposite things are never answered DIRECT —
                  the gate only heard about conflict from the sufficiency check
                  (a spread in scores), so plenty of good sources that disagreed
                  went through direct (found 2026-12-04 testing them together)
        tests/test_gates_together.py holds every combination to this.
        """
        verdict = suff.verdict.value
        plan = self.gate.evaluate(
            query=user_input,
            tab_id=tab_id,
            confidence_score=top_score,
            sources_found=suff.chunk_count,
            sources_conflict=verdict == "CONFLICTING",
            context_complete=verdict == "SUFFICIENT",
        )
        override = self.sufficiency.gate_mode_override(suff, plan.mode.value, intent=intent)
        if override:
            plan.mode = ResponseMode(override)
        if has_contradiction and plan.mode == ResponseMode.DIRECT:
            plan.mode = ResponseMode.CAUTIOUS
        return plan

    def prepare_knowledge(self, tab, user_input: str,
                          routing_plan: RoutingPlan, trace=None, progress=None) -> PreparedAnswer:
        """
        Everything before the speaker starts talking. With two models this
        makes up to two short model calls (the brief, the librarian), so the
        window runs it on a background thread; progress(text) reports
        "Checking the library…" while it works.
        """

        # Each source line said under the answer → the book, page and passage
        # it came from (filled in as passages are labelled; see _source_links)
        self._links = {}

        # Crisis wording → crisis response, in any tab
        if routing_plan.is_crisis:
            return self._prepare_crisis(trace)

        # Companion tab: a short friend-like prompt instead of the knowledge
        # pipeline (emergencies still go the full way below)
        if tab.id == "prometheus" and routing_plan.intent != Intent.EMERGENCY:
            return self._prepare_companion(user_input, routing_plan, trace, tab=tab,
                                           progress=progress)

        # Step 2: tiered retrieval. A short follow-up ("yes but why") has nothing
        # to search for on its own — search with the previous question too, so
        # the model keeps the sources behind the answer it's being asked about.
        prev = previous_question(tab, user_input)
        # "go on": the same question again, the same kind of answer (so the
        # same passages), and a note quoting where the last reply stopped
        continuing = wants_continue(user_input) and bool(prev)
        if continuing:
            again = self.router.route(prev, tab.id)
            if again.intent != routing_plan.intent and not routing_plan.is_crisis:
                again.use_training_path = False
                routing_plan = again
        follow_up = is_follow_up(user_input) and bool(prev) and not continuing
        # What the message is about, in their own words. One that names nothing
        # ("do you have pictures to demonstrate?") is about the last question.
        # Owner: "it doesn't remember the context of the last message at all" —
        # "what's the story of it?" was looked up on its own ("story"), found
        # nothing, and the speaker was told the library had nothing. A short
        # message that points back now carries the last question with it.
        about = (prev if continuing else
                 f"{prev} {user_input}" if prev and (not subject_words(user_input) or follow_up
                                                     or leans_on_last(user_input))
                 else user_input)
        search_q = (f"{prev} {user_input}" if follow_up else about)
        # Two models: the speaker writes the librarian a clear request first —
        # search words and the full question ("their missions" → which missions).
        # Not in an emergency: there the message is searched as written, and the
        # speaker reads the field-manual passages itself, word for word.
        use_librarian = self.librarian.enabled() and routing_plan.intent != Intent.EMERGENCY
        if trace and getattr(self.config, "two_models", False) and getattr(self.llm, "thrashing", False):
            trace.librarian_text = "(off for this run — the graphics card can't hold both models)"
        question = about
        # Low power: no separate request step — the librarian works from the
        # message as written (one model call fewer per question)
        low_power = getattr(self.config, "low_power_active", False)
        # The speaker's request (SEARCH words) only when the message leans on the
        # last one ("their missions", "pictures of that?"). For a message that
        # names its subject it did harm: "hemlock" → "hemlock tree forest",
        # "log shelter" → "materials construction safety" (straw-bale pages) —
        # and cost ~0.5 s every time.
        needs_brief = about != user_input and not continuing
        if use_librarian and not low_power and needs_brief:
            if progress:
                progress("Checking the library")
            brief = self.librarian.brief(user_input, previous_question(tab, user_input),
                                         last_reply(tab))
            search_q = f"{brief.search} {search_q}"
            # The brief's QUESTION is NOT passed on: the speaker rewrote "How do
            # I make soap from fat?" as "…from coconut oil" and "what movies can
            # you tell me about" as "the latest releases". The librarian gets
            # their own words (with the last question when they name nothing).
            if trace:
                trace.brief_ms = brief.ms
                trace.brief_text = short(f"SEARCH {brief.search} | QUESTION {brief.question}", 300)
        import time as _time
        _searched = _time.time()
        knowledge_context, confidence_note = self.knowledge.search(
            query=search_q, routing_plan=routing_plan,
        )
        if trace:
            trace.search_ms = int((_time.time() - _searched) * 1000)
        scores = self.knowledge.get_last_scores()
        if trace:
            trace.retrieval.has_sources  = scores.get("has_sources", False)
            trace.retrieval.conflict     = scores.get("conflict", False)
            trace.retrieval.top_score    = scores.get("top_score", 0)
            trace.retrieval.total_chunks = scores.get("sources_found", 0)

        # Step 3: source sufficiency
        raw_chunks = getattr(self.knowledge, "_last_raw_chunks", [])
        suff = self.sufficiency.evaluate(
            scored_chunks=raw_chunks,
            intent=routing_plan.intent,
            routing_plan=routing_plan,
        )
        verdict = suff.verdict.value
        if trace:
            trace.sufficiency.verdict        = verdict
            trace.sufficiency.chunk_count    = suff.chunk_count
            trace.sufficiency.avg_confidence = suff.avg_conf

        # Step 4: contradiction detection
        has_contradiction, desc = self.contradiction.detect(raw_chunks, tab_id=tab.id, query=about)
        contradiction_instruction = ""
        if has_contradiction and desc:
            contradiction_instruction = self.contradiction.format_contradiction_response(
                desc, raw_chunks
            )

        # Step 5: decision gate, then sufficiency and contradiction tighten the mode
        plan = self.decide(user_input, tab.id, scores.get("top_score", 75), suff,
                           has_contradiction, routing_plan.intent)
        if trace:
            trace.contradiction = desc or ""
        if trace:
            trace.gate_mode           = plan.mode.value
            trace.worst_case          = plan.worst_case_assumed
            trace.risk_domains        = plan.risk_domains
            trace.safe_mode_triggered = plan.mode.value == "safe_mode"

        # Step 6: LLM bounds
        bounds = build_bounds(
            plan=routing_plan,
            mode=plan.mode,
            has_sources=verdict == "SUFFICIENT",
            sources_conflict=verdict == "CONFLICTING",
            tab_id=tab.id,
        )
        if contradiction_instruction:
            bounds = contradiction_instruction + "\n\n" + bounds

        # Step 7: only the most relevant memory, plus map context if known
        context = self.mem_filter.filter(
            memory_data=self.memory.data, query=user_input, tab_id=tab.id,
        )
        # Step 7a: the group's people cards — everyone's medical line for medical
        # questions, the whole card of anyone named (core/you/people.py)
        group = self._people_context(user_input, tab.id, routing_plan)
        if group:
            context = (context + "\n\n" + group).strip()
        # Step 7a: their journal, when the question looks back ("when did we last…")
        diary = self._journal_context(user_input)
        if diary:
            context = (context + "\n\n" + diary).strip()
        from core.app import weather as _weather
        map_context = self._map_context(_weather.wanted(tab.id, user_input))
        if map_context:
            context = context + "\n\n" + map_context

        # Step 7b: a named thing with its own Wikipedia article (never for
        # medical or strict questions — those stay on the field manuals)
        wiki_sources = []
        if not routing_plan.is_strict and tab.id != "medical":
            wiki_text, wiki_sources = self._wikipedia_background(search_q, 100)
            if wiki_text:
                knowledge_context = (knowledge_context + "\n\n---\n\n" if knowledge_context else "") + \
                    "[General reference — lower priority than the sources above]\n" + wiki_text
            else:
                missing = self._not_in_library_note(user_input)
                if missing:
                    knowledge_context = (knowledge_context + "\n\n" if knowledge_context else "") + missing

        # Step 7c: only passages that are on the subject go any further — to the
        # librarian, under the answer as "From:", as pictures. ("who is
        # confuscious" was being answered from the film "Your Name".)
        used = list(getattr(self.knowledge, "_last_used_chunks", None)
                    or raw_chunks[:max(1, getattr(self.knowledge, "prompt_passages", 3))])
        # Asked for a picture: the pages that show it, and what's written on
        # them, go first — with no text about it, the speaker described a
        # picture it can't see ("white flowers") and made up steps
        asked = wants_picture(user_input)
        figure_pages = []
        if asked:
            from core.library.figures import find_pictures
            figure_pages = find_pictures(about)
            have = {(r.get("source"), int(r.get("page_num", 0) or 0)) for r in used}
            on_page = getattr(self.knowledge, "on_page", None)
            for f in reversed(figure_pages[:2]):
                if on_page and (f["source"], f["page"]) not in have:
                    for chunk in on_page(f["source"], f["page"])[:1]:
                        used.insert(0, {**chunk, "image_path": f["image"]})
        candidates = [("book", i, self.knowledge.scorer._source_label(r.get("source", ""), r.get("domain", "")),
                       r.get("content", "")) for i, r in enumerate(used)]
        if wiki_sources:
            candidates += [("wiki", None, label, text)
                           for label, text in self._wiki_passages(search_q, 200, question=about)]
        # Rare words count more (the library's word weights): "soap" must be in
        # a passage about soap-making, not just "wood" and "ash" (a paper mill)
        weights = getattr(self.knowledge, "word_weights", lambda t: {})(about)
        # An article found by its title IS the subject, whatever words the
        # question uses ("what's the story of it?" → Halo's article had no
        # "story" in its opening, so nothing reached the speaker and it made one up)
        on_subject = [c for c in candidates
                      if c[2] in wiki_sources or relevant(about, f"{c[2]} {c[3]}", weights)]
        # A named thing with its own article ("Magic: The Gathering"): a book
        # passage must name it, not just have its words — a woodcraft book's
        # "gathering" firewood and "magic" was a source for the card game
        names = [_name_phrase(label.split("—", 1)[-1]) for label in wiki_sources]
        names = [n for n in names if " " in n]          # one-word names: the words rule is all there is
        if names:
            on_subject = [c for c in on_subject
                          if c[0] != "book" or any(n in _name_phrase(c[3]) for n in names)]
        # Step 7c+: no book on the subject, or a section you made yourself (the
        # Entertainment one has no books — it "never worked") → search inside
        # Wikipedia's articles, not just their titles
        # (not when an article was already found by its title — "halo the game"
        # also pulled in the article about haloes of light)
        if not routing_plan.is_strict and tab.id != "medical" and not wiki_sources and (
                getattr(tab, "custom", False) or not any(c[0] == "book" for c in on_subject)):
            have = {c[2] for c in candidates}
            extra = [("wiki", None, label, text) for label, text in self._wiki_search_passages(about)
                     if label not in have]
            extra = [c for c in extra if relevant(about, f"{c[2]} {c[3]}", weights)]
            if extra:
                candidates += extra
                on_subject += extra
                if not use_librarian:
                    knowledge_context = (knowledge_context + "\n\n" if knowledge_context else "") + \
                        loose_block([(c[2], c[3]) for c in extra], user_input)
        shown = [c[1] for c in on_subject if c[0] == "book"]
        wiki_shown = [c[2] for c in on_subject if c[0] == "wiki"]

        no_steps = False
        # Step 7d: the librarian reads them and keeps only the facts that answer
        # the question; the speaker gets those instead of the passages
        if use_librarian and candidates and not subject_words(about):
            # Nothing to judge passages by ("list 50 movies", "tell me something
            # interesting") — passages would be whatever matched, OCR noise
            # included. No library for this one; the speaker just answers.
            knowledge_context = ""
            on_subject = []
            if trace:
                trace.librarian_text = "(not asked — the message names no subject)"
        elif routing_plan.intent == Intent.PROCEDURE and any(c[0] == "book" for c in on_subject):
            # A how-to: the books' own steps, complete and in order, from the
            # line that matches — no librarian in between. Its summaries lost
            # and mixed steps (bench: soap "with lemon juice", no lye; lye
            # "heat the ash until dry"); the emergency path, which reads the
            # steps directly, gave the best answer. Also ~1 s quicker.
            low = getattr(self.config, "low_power_active", False)
            books = [c for c in on_subject if c[0] == "book"][:2]
            # The second book only if it's as much about it as the first (the
            # bench's soap answer took its 2nd passage from a tanning manual:
            # "shave the flesh down to the hide")
            from core.ai.librarian import weighted_share
            if len(books) == 2 and weighted_share(about, books[1][3], weights) < \
                    0.8 * weighted_share(about, books[0][3], weights):
                books = books[:1]
            hows = []
            knowledge_context = steps_block([(c[2], c[3]) for c in books], user_input, 110 if low else 170,
                                            report=hows)
            shown = [c[1] for c in books]
            wiki_shown = []
            no_steps = bool(hows) and all(h == "mention" for h in hows)
            if trace:
                trace.librarian_text = "(not asked — a how-to: the steps are read from the books directly)"
                trace.steps_from = "; ".join(f"{c[2]}: {h}" for c, h in zip(books, hows)) + (
                    " — told the books don't give the steps" if all(h == "mention" for h in hows) else "")
        elif use_librarian and candidates:
            if not on_subject:
                # Nothing on the subject: don't ask it at all (saves ~0.5 s)
                knowledge_context = facts_block(Facts("", False))
                if trace:
                    trace.librarian_text = "(not asked — nothing found was on the subject)"
            else:
                facts = self.librarian.extract(question, [(c[2], c[3]) for c in on_subject])
                if trace:
                    _trace_librarian(trace, facts)
                if facts.found:
                    knowledge_context = facts_block(facts)
                    cited = [on_subject[n - 1] for n in sorted(facts.cited()) if 0 < n <= len(on_subject)]
                    if cited:
                        shown = [c[1] for c in cited if c[0] == "book"]
                        wiki_shown = [c[2] for c in cited if c[0] == "wiki"]
                elif not facts.failed:
                    # "NOT FOUND" from a 1.2B model is often wrong — the passages
                    # are on the subject, so the speaker reads them itself
                    knowledge_context = loose_block([(c[2], c[3]) for c in on_subject], user_input)

        # Step 7d+: a gap in the library — named a subject and nothing was on it,
        # or a how-to whose books only mention it (Study fills these when online)
        gap = ""
        if not continuing and not wants_recall(user_input) and subject_words(about):
            if not on_subject:
                gap = "nothing"
            elif no_steps:
                gap = "no steps"

        if trace and routing_plan.intent == Intent.PROCEDURE and not trace.steps_from:
            trace.steps_from = "no book passage on the subject — " + (
                "the librarian read what there was" if on_subject else "nothing from the library")
        # Step 7e: pictures. Asked for one → the figure pages whose caption or
        # labels name the thing (find_pictures), not the page a text passage
        # happened to come from. Otherwise only pictures on the passages used.
        # Either way the speaker is told what's shown — it said "I don't have
        # pictures" with one right under its reply.
        # A passage's page picture only if what's printed on it (caption,
        # labels) is about the subject — a steam-boiler drawing came with an
        # answer about a deep cut, a page captioned "84." with soap-making
        from core.library.figures import page_shows
        from core.ai.librarian import coverage

        def fits(chunk) -> bool:
            # what's printed on the page must be about the subject the same way
            # a passage must (all of 1-2 subject words, the rarer half of more)
            shows = page_shows(chunk.get("domain", ""), chunk.get("source", ""), chunk.get("page_num", 0))
            return shows is None or relevant(about, shows, weights)
        images, picture_lines = [], []
        for i in shown:
            if used[i].get("image_path") and fits(used[i]) and used[i]["image_path"] not in images:
                images.append(used[i]["image_path"])
                picture_lines.append(self._source_line(used[i]))
        if asked:
            images, picture_lines = self._pictures_for(about, images, picture_lines, figure_pages)
        else:
            # Owner: instructions and plants should come with their pictures
            # without asking — a figure whose caption names the subject
            # ("Fig. 9-5 Water hemlock", "Figure 7. Bow drill") goes with the answer
            from core.library.figures import find_pictures
            label = self.knowledge.scorer._source_label
            # Only this section's books, and only a caption naming ALL of the
            # subject (3 of 4+ words): "Figure 7. Bow drill" for a bow drill —
            # not a plant guide's "North American…" for finding north
            own = list(routing_plan.tier1_domains) + list(routing_plan.tier2_domains)
            for f in find_pictures(about, limit=1, domains=own or None):
                enough = f["wanted"] if f["wanted"] <= 3 else -(-3 * f["wanted"] // 4)
                if f["in_caption"] >= enough and f["image"] not in images:
                    images.append(f["image"])
                    self._remember_link(f"{label(f['source'], f['domain'])}, p. {f['page']}", f["domain"],
                                        f["source"], f["page"], f.get("shows", ""))
                    picture_lines.append(f"{label(f['source'], f['domain'])}, p. {f['page']}"
                                         + (f" — {f['shows']}" if f["shows"] else ""))
        note = picture_note(picture_lines, asked)
        if note:
            knowledge_context = (knowledge_context + "\n\n" if knowledge_context else "") + note

        # Step 7f: say what they're following on from, so the speaker keeps the
        # thread (owner: "memory is a huge issue … not remembering context")
        if continuing:
            # last, right before their "go on" — what a small model reads most
            knowledge_context = ((knowledge_context or "") + "\n\n" + continue_note(last_reply(tab))).strip()
        elif wants_clarify(user_input) and last_reply(tab):
            knowledge_context = ((knowledge_context or "") + "\n\n" + clarify_note(last_reply(tab))).strip()
        elif wants_recall(user_input):
            # "what did you tell me about the iodine?" — the chat, not the books
            knowledge_context = ((knowledge_context or "") + "\n\n" + RECALL_NOTE).strip()
        elif about != user_input and prev:
            knowledge_context = (f'They\'re following on from their last question: "{prev}". '
                                 "Keep to that subject.\n\n" + (knowledge_context or "")).strip()

        # Step 8: the section's role is the fixed instructions; everything
        # decided for THIS question (rules, facts, guidance — guidance last)
        # goes with the newest message
        system_prompt = self._tab_system(tab)
        turn_context = self.llm.build_system_prompt(
            tab_system="",
            user_context=context,
            knowledge_context=knowledge_context,
            confidence_note=confidence_note,
            decision_addendum=_with_method(plan.system_addendum + "\n\n" + FOLLOW_UP_NOTE
                                           if follow_up else plan.system_addendum,
                                           about, "code" if writes_code(about) else routing_plan.intent.value,
                                           tab.id, trace),
            llm_bounds=bounds,
        )
        turn_context = turn_context.strip()
        # …and the character's reminder last, nearest their message (not in an emergency)
        reminder = self.character_reminder(routing_plan.intent.value)
        if reminder:
            turn_context = (turn_context + "\n\n" + reminder).strip()
        if trace:
            trace.prompt_chars = len(system_prompt) + len(turn_context)

        # Step 9: what the user is told about the system's state
        status = self.boundary_message(plan.mode.value, verdict, verdict != "NONE")

        # Step 10: CLARIFY → ask questions, no LLM call
        clarify_text = ""
        if plan.mode == ResponseMode.CLARIFY and plan.clarifications:
            if trace:
                trace.clarify_triggered = True
            questions = "\n".join(f"{i+1}. {q}" for i, q in enumerate(plan.clarifications))
            clarify_text = (
                "Before I can give you the right guidance, I need a few details:\n\n"
                + questions
            )

        sources = list(dict.fromkeys([self._source_line(used[i]) for i in shown] + wiki_shown +
                                     [l.split(" — ")[0] for l in picture_lines]))

        return PreparedAnswer(
            system_prompt=system_prompt,
            turn_context=turn_context,
            mode=plan.mode,
            # A program to write gets a program's room and a steady hand (core/ai/reply_format)
            intent="code" if writes_code(about) and routing_plan.intent != Intent.EMERGENCY
            else routing_plan.intent.value,
            sufficiency=verdict,
            status_text=status,
            clarify_text=clarify_text,
            images=images,
            sources=sources,
            source_links=self._source_links(sources),
            topic=about,
            passages=[c[3] for c in on_subject],
            gap=gap,
            gap_topic=about if gap else "",
        )

    def _pictures_for(self, about: str, images: List[str], lines: List[str], found=None):
        """
        A picture was asked for: the figure pages that show it, best first,
        then (if none of those) the pictures on the passages used.
        Returns (image paths, "Book, p. 12 — Fig. 3 Water hemlock" lines).
        """
        from core.library.figures import find_pictures
        found = find_pictures(about) if found is None else found
        if not found:
            return images, lines
        label = self.knowledge.scorer._source_label
        for f in found:
            self._remember_link(f"{label(f['source'], f['domain'])}, p. {f['page']}", f["domain"],
                                f["source"], f["page"], f.get("shows", ""))
        return ([f["image"] for f in found],
                [f"{label(f['source'], f['domain'])}, p. {f['page']}" +
                 (f" — {f['shows']}" if f["shows"] else "") for f in found])

    def _name_origin(self, user_input: str) -> str:
        """
        If they're asking about the assistant or its name, what that name comes
        from (owner: "it would stand to reason it knows the name it was given,
        and if it's based on someone from history or media, tell me about them").

        Step 1: is the message about it? — "who are you", "your name", "named
                after", "based on", or the name itself, even misspelt
        Step 2: the Wikipedia article closest to the name ("confuscious" →
                Confucius); nothing close → only the name itself
        """
        import difflib
        name = self.assistant_name()
        q = user_input.lower()
        words = re.findall(r"[a-z']+", q)
        says_name = bool(difflib.get_close_matches(name.lower(), words, n=1, cutoff=0.8))
        if not (says_name or re.search(r"\b(who|what) are you\b|\byour name\b|\bnamed after\b|"
                                       r"\bbased on\b|\bcalled that\b|\byourself\b", q)):
            return ""
        from core.library.wiki_lookup import closest_article, lead
        found = closest_article(name)
        if not found:
            return f"About you: your name is {name}."
        title, path = found
        return (f"About you: your name is {name}, after {title}. If they ask who you're named "
                f"after or who {title} is or was, tell them from this (your library's article "
                f"on {title}), in your own words:\n{lead(path, 120)}")

    def _source_line(self, chunk: Dict) -> str:
        """"Book title, p. 12" for one passage (as under every answer)."""
        label = self.knowledge.scorer._source_label(chunk.get("source", ""), chunk.get("domain", ""))
        line = label + (f", p. {chunk['page_num']}" if chunk.get("page_num") else "")
        self._remember_link(line, chunk.get("domain", ""), chunk.get("source", ""),
                            chunk.get("page_num", 0), chunk.get("content", ""))
        return line

    def _remember_link(self, label: str, domain: str, source: str, page, passage: str):
        """A source line → the book, page and passage behind it (for source to page)."""
        links = getattr(self, "_links", None)
        if links is None or label in links:
            return
        links[label] = {"label": label, "kind": "book", "domain": domain or "", "source": source or "",
                        "page": int(page or 0), "passage": " ".join((passage or "").split())[:600],
                        "title": label.rsplit(", p. ", 1)[0]}

    def _source_links(self, sources: List[str]) -> List[Dict]:
        """
        The lines under the answer as records a click can open:
          a book passage / picture page → book (folder, file, page, passage)
          "Wikipedia — Title"           → the article
          "Obsidian — Title"            → their own note
          anything else                 → just the words
        """
        links = getattr(self, "_links", None) or {}
        out = []
        for line in sources:
            if line in links:
                out.append(links[line])
            elif line.startswith("Wikipedia — "):
                out.append({"label": line, "kind": "wiki", "title": line.split(" — ", 1)[1]})
            elif line.startswith("Obsidian — "):
                out.append({"label": line, "kind": "note", "title": line.split(" — ", 1)[1]})
            else:
                out.append({"label": line, "kind": "text"})
        return out

    def assistant_name(self) -> str:
        return (getattr(self.config, "assistant_name", "") or "Prometheus").strip()

    MEDICAL_TABS = ("medical", "emergency_medicine", "first_aid")

    def _people_context(self, user_input: str, tab_id: str, routing_plan=None) -> str:
        """The people cards this answer should know about ("" if none)."""
        try:
            from core.you.people import People
            medical = tab_id in self.MEDICAL_TABS or getattr(getattr(routing_plan, "intent", None), "value",
                                                              "") in ("emergency", "diagnose")
            return People().for_prompt(user_input, medical)
        except Exception:
            return ""

    def _journal_context(self, user_input: str) -> str:
        """Their journal entries for a question that looks back ("" if off or none)."""
        if not getattr(self.llm.config, "journal_for_ai", True):
            return ""
        try:
            from core.you.journal import Journal
            return Journal().for_prompt(user_input)
        except Exception:
            return ""

    def companion_personality(self) -> str:
        """The companion prompt with the chosen name and persona filled in."""
        # A voice's character leads (core/voice/personas); without one, a plain real person
        from core.ai.llm_bounds import PLAIN_MANNER, CHARACTER_MANNER
        persona = (getattr(self.config, "assistant_persona", "") or "").strip()
        style = (f" Talk in character: {persona}" if persona else
                 " Talk like a real person — calm, plain, a bit dry. Not a performer.")
        return COMPANION_PERSONALITY.strip().format(name=self.assistant_name(), style=style,
                                                    manner=CHARACTER_MANNER if persona else PLAIN_MANNER)

    def character_reminder(self, intent: str = "", tone: str = "") -> str:
        """
        The last line next to their message while a character speaks: "Stay in
        character as Cave Johnson: LOUD, fast…". A small model follows what's
        nearest the message; the character only at the top of the prompt faded
        (owner, 2026-12-11). None in an emergency or when they sound low — the
        act is dropped then (personas.STEP_BACK).
        """
        persona = (getattr(self.config, "assistant_persona", "") or "").strip()
        if not persona or tone == "low" or intent in ("emergency", "crisis"):
            return ""
        from core.voice.personas import cue, NO_MAKING_UP
        how = cue(persona)
        # the character AND the rule against making things up, side by side next to their message:
        # with the character pushed and the rule only far up, a small model invented readings,
        # weather and "99.8% efficiency" to stay in role (real-model check, 2026-12-14)
        return (f"Stay in character as {self.assistant_name()}" + (f": {how}." if how else ".") +
                " " + NO_MAKING_UP)

    def _tab_system(self, tab) -> str:
        """Tab prompt with the assistant's chosen name."""
        name = self.assistant_name()
        text = tab.system_prompt.replace("You are Prometheus", f"You are {name}")
        if tab.id == "coding":                       # the code style chosen in Settings › Model
            from core import code_styles
            text += "\n\nCode style unless they ask for another — " + code_styles.get(
                getattr(self.config, "code_style", "procedural")).line()
        # The voice's character carries into every section (owner, 2026-12-10) — in
        # manner only: the library's facts, numbers and steps stay exact
        persona = (getattr(self.config, "assistant_persona", "") or "").strip()
        if persona:
            text += (f"\n\nHow you come across: {persona}\nKeep the library's facts, numbers and steps "
                     "exactly; the character is only in how you say them.")
        return text

    def _prepare_crisis(self, trace=None) -> PreparedAnswer:
        if trace:
            trace.gate_mode = "emergency"
            trace.risk_domains = ["crisis"]
        return PreparedAnswer(
            system_prompt=CRISIS_PROMPT,
            mode=ResponseMode.EMERGENCY,
            intent="crisis",
            sufficiency="NONE",
            status_text="",
        )

    def _prepare_companion(self, user_input: str, routing_plan: RoutingPlan,
                           trace=None, tab=None, progress=None) -> PreparedAnswer:
        """
        Friend-like chat. Kept deliberately small: every extra token in the
        prompt is read by the model before its first word (that was ~3 s).

        Step 1: the companion personality
        Step 2: their name, if known, then a short line of what they've told
                you about themselves (core/you/profile) and earlier chat topics
        Step 3: only for philosophy/psychology questions, two short
                passages from the companion shelf as background
        Step 4: if the message names something with a Wikipedia article
                (a film, show, band, book, person), that article's opening
        """
        gap_topic = ""                          # a named thing with no article (core/library/gaps)
        parts = [self.companion_personality()]

        name = (self.memory.data.get("user", {}) or {}).get("name")
        if name:
            parts.append(f"Their name is {name}.")

        # Step 2b: what they've told you about themselves, and what earlier
        # chats in this tab were about (titles only — a new chat stays fresh)
        from core.you.profile import about_line, earlier_topics
        for line in (about_line(self.memory), earlier_topics(tab)):
            if line:
                parts.append(line)

        # Everything above changes rarely → the fixed instructions. Everything
        # below changes per message → turn context (see with_turn_context).
        stable, parts = parts, []

        # With two models, anything looked up goes to the librarian first and
        # only its facts reach this prompt (collected here, read in Step 4b)
        use_librarian = self.librarian.enabled()
        passages = []

        q = user_input.lower()
        if any(t in q for t in COMPANION_TOPICS):
            from core.answers.confidence import trim_passage
            search = getattr(self.knowledge, "_search_domains", None)
            chunks = search(user_input, ["companion"], 2) if search else []
            if chunks and use_librarian:
                passages += [("Companion shelf", c["content"]) for c in chunks]
            elif chunks:
                notes = "\n\n".join(trim_passage(c["content"], user_input, 90) for c in chunks)
                parts.append(
                    "Background you can draw on, in your own words, only if it helps:\n" + notes
                )
            if trace:
                trace.retrieval.total_chunks = len(chunks)
                trace.retrieval.has_sources = bool(chunks)

        # Step 3b: a note of theirs (Obsidian) that the message names by title
        from core.library.obsidian import notes_named_in
        own = notes_named_in(user_input)
        if own and use_librarian:
            passages += [(f"Their note — {t}", b) for t, b in own]
        elif own:
            parts.append("From their own notes (they wrote this):\n" +
                         "\n\n".join(f"{t}: {b}" for t, b in own))

        # Step 4 — what Wikipedia has on the thing being talked about, or, if
        # it's something we have nothing on, say so. A follow-up that doesn't
        # name it ("go into the lore", "their missions") keeps the subject
        # from the last few messages — that's where the made-up lore came from.
        # Step 3c: about the assistant itself — "who is confuscious", "who are
        # you named after": what its name comes from, instead of a Wikipedia
        # search on the message (that found the film "Your Name")
        origin = self._name_origin(user_input)
        if origin:
            parts.append(origin)
        subject = self._subject_text(tab, user_input) if not own else user_input
        carried = subject != user_input
        wiki_notes, sources = ("", []) if origin else self._wikipedia_background(subject)
        sources = [f"Obsidian — {t}" for t, _ in own] + sources
        if wiki_notes and use_librarian:
            passages += self._wiki_passages(subject, 250,
                                            question=f"{subject} {user_input}" if carried else user_input)
        elif wiki_notes:
            parts.append(("Earlier in this chat they asked about this — use it only if they "
                          "still are.\n" if carried else "") + wiki_notes)
        elif not own and not passages and not origin:
            missing = self._not_in_library_note(subject)
            if missing and not carried:
                from core.library.wiki_lookup import asked_about
                gap_topic = asked_about(subject) or ""
            if missing and carried:
                missing = "If they're still on the same subject — " + missing
            if missing:
                parts.append(missing)

        # Step 4b: the librarian reads what was found and keeps only the facts
        # that answer them; the speaker may say nothing else about it
        question = (f"{user_input} (about: {subject})" if carried else user_input)
        if passages:
            # Only passages on the subject — in their own words if they named
            # one ("who is confuscious" got the film "Your Name" read to it)
            about = question if (carried or not subject_words(user_input)) else user_input
            dropped = [p[0] for p in passages if not relevant(about, f"{p[0]} {p[1]}")]
            passages = [p for p in passages if p[0] not in dropped]
            sources = [x for x in sources if x not in dropped]
            if not passages:
                if trace:
                    trace.librarian_text = "(not asked — nothing found was on the subject)"
                missing = self._not_in_library_note(user_input)
                if missing:
                    parts.append(missing)
                    from core.library.wiki_lookup import asked_about
                    gap_topic = asked_about(user_input) or ""
        if passages:
            if progress:
                progress("Checking the library")
            facts = self.librarian.extract(question, passages)
            if trace:
                _trace_librarian(trace, facts)
            lead_in = "If they're still on the same subject — " if carried else ""
            if facts.failed:            # librarian unreachable: the speaker reads them itself
                parts.append("Background from the library — use only this for facts about it:\n" +
                             "\n\n".join(f"{label}: {' '.join(text.split()[:110])}"
                                           for label, text in passages))
            elif not facts.found:
                # Step 4c: the librarian said NOT FOUND, but the article is on the
                # subject (it did that with the Magic: The Gathering article)
                parts.append(lead_in + loose_block(passages, user_input, 90))
            else:
                parts.append(lead_in + facts_block(facts, "it"))

        # Step 4c+: "tell me something interesting" — something true from their
        # own Wikipedia, at random (it handed the question back: "What's
        # something interesting to you?")
        if wants_something_interesting(user_input):
            from core.library.wiki_lookup import random_article, lead
            pick = random_article()
            if pick:
                title, path = pick
                # Bench: it said "I don't have a library, but…", repeated the
                # question, and added a career injury the article didn't mention
                parts.append(f"Something interesting to tell them, from the Wikipedia in your library. "
                             f"Start straight in with it, in 2-3 sentences of your own, using only what's "
                             f"written here; then you may ask what they think:\n{title}: {lead(path, 90)}")
                sources = sources + [f"Wikipedia — {title}"]
            else:
                parts.append("They want you to tell them something interesting: share one surprising, "
                             "true thing you're sure of, in 2-3 sentences — don't hand the question back.")

        # Step 4d: a picture asked for here too ("show me a picture of a bow
        # drill") — the figure page that shows it, from any book
        images = []
        if wants_picture(user_input):
            images, lines = self._pictures_for(
                user_input if subject_words(user_input) else question, [], [])
            parts.append(picture_note(lines, True))
            sources = sources + [l.split(" — ")[0] for l in lines]

        # Step 4e: "go on" — carry on from the last reply, don't start again;
        # "what did I tell you about…" — from the chat
        if wants_continue(user_input) and tab is not None and previous_question(tab, user_input):
            parts.append(continue_note(last_reply(tab)))
        elif wants_clarify(user_input) and tab is not None and last_reply(tab):
            parts.append(clarify_note(last_reply(tab)))
        elif wants_recall(user_input):
            parts.append(RECALL_NOTE)

        # Step 4f: the weather where they are, only when they ask about it
        # ("when does it get dark?", "will it freeze tonight?")
        from core.app import weather as _weather
        if _weather.wanted("prometheus", user_input):
            today = self._weather_here()
            if today:
                parts.append("Where they are today:\n" + today)

        # Step 4g: anyone they name from the group's people cards
        group = self._people_context(user_input, "prometheus", routing_plan)
        if group:
            parts.append(group)
        diary = self._journal_context(user_input)
        if diary:
            parts.append(diary)

        # Step 4h: a question to think through (a number, something broken, a
        # decision…) — the thinking guide's method for it (core/answers/methods.py)
        from core.answers.methods import method_note
        method = method_note(user_input, routing_plan.intent.value)
        if method:
            parts.append(method)

        # Step 5: how to sound right now — read from their message in code,
        # last in the prompt (a small model can't pick tone up on its own)
        from core.ai.tone import detect_tone
        tone, how = detect_tone(user_input, previous_question(tab, user_input) if tab else "")
        if (getattr(self.config, "assistant_persona", "") or "").strip():
            from core.ai.tone import IN_CHARACTER
            how = IN_CHARACTER.get(tone, "")              # the mood, not a manner that flattens the character
        if how:
            parts.append(f"Right now: {how}")
        reminder = self.character_reminder(routing_plan.intent.value, tone)
        if reminder:
            parts.append(reminder)

        system_prompt = "\n\n".join(stable)
        turn_context = "\n\n".join(parts)
        if trace:
            trace.gate_mode = "direct"
            trace.risk_domains = [f"tone:{tone}"]
            trace.prompt_chars = len(system_prompt) + len(turn_context)
        return PreparedAnswer(
            system_prompt=system_prompt,
            turn_context=turn_context,
            mode=ResponseMode.DIRECT,
            intent=f"chat_{tone}",          # sets the temperature (core/ai/llm.py)
            sufficiency="NONE",
            status_text="",
            images=images,
            sources=sources,
            source_links=self._source_links(sources),
            # "go on", "what's her name again?" — about the last thing they asked
            topic=(question if subject_words(user_input) and not leans_on_last(user_input)
                   else f"{previous_question(tab, user_input) if tab else ''} {user_input}".strip()),
            gap="missing" if gap_topic else "",
            gap_topic=gap_topic,
        )

    @staticmethod
    def _subject_text(tab, user_input: str) -> str:
        """
        The message that names what's being talked about.

        Step 1: the current message, if it names something (an article, or a
                specific thing we don't have)
        Step 2: otherwise, if it reads like a continuation (short, "more",
                "it/they/their", "lore"…), the newest of the last 4 messages
                that did name something
        Step 3: otherwise the current message (a new topic)
        """
        from core.library.wiki_lookup import asked_about, find_articles
        # Step 1
        if find_articles(user_input, max_articles=1) or asked_about(user_input):
            return user_input
        # Step 2 — "anyway…", "how was your day" start something new
        q = user_input.lower()
        if re.match(r"(anyway|anyways|by the way|btw|different question|new question|"
                    r"forget that|never ?mind|how are you|how was your|how's your|good morning|"
                    r"good night|hey|hi|hello)\b", q) or \
                re.search(r"\b(who|what) are you\b|\byour (name|quest|purpose|job)\b|\byourself\b", q):
            # …and so do questions about the assistant ("who are you")
            return user_input
        continuing = (len(q.split()) <= 8 or is_follow_up(user_input) or re.search(
            r"\b(more|it|its|it's|they|them|their|he|his|she|her|that|this|those|lore|story|"
            r"plot|ending|character|characters|details?|history)\b", q))
        if continuing and tab is not None:
            users = [m["content"] for m in getattr(tab, "history", []) if m.get("role") == "user"]
            if users and users[-1].strip() == user_input.strip():
                users = users[:-1]
            for earlier in reversed(users[-4:]):
                if find_articles(earlier, max_articles=1) or asked_about(earlier):
                    return earlier
        # Step 3
        return user_input

    @staticmethod
    def _not_in_library_note(user_input: str) -> str:
        """
        They asked about a specific thing (a film, book, person…) and there's
        no article for it: the model must say so, not invent a plot.
        """
        from core.library.wiki_lookup import asked_about
        thing = asked_about(user_input)
        if not thing:
            return ""
        return (f'NOT IN YOUR LIBRARY: you have nothing about "{thing}" — it isn\'t in your '
                f'offline database. Say that plainly, e.g. "I don\'t have {thing} in my '
                f'database." Don\'t guess, and don\'t describe it from memory.')

    @staticmethod
    def _wiki_passages(text: str, words: int = 250, question: str = ""):
        """
        [("Wikipedia — Title", ~words)] for the articles a message names — the
        part of each that answers the question (wiki_lookup.passage_for).
        """
        from core.library.wiki_lookup import find_articles, passage_for
        return [(f"Wikipedia — {title}", passage_for(path, title, question or text, words))
                for title, path in find_articles(text, max_articles=2)]

    @staticmethod
    def _wiki_search_passages(text: str, n: int = 2, words: int = 200):
        """
        [("Wikipedia — Title", opening)] for the best full-text matches of the
        message's subject words ("tell me about magic the gathering" → Magic:
        The Gathering). "May refer to" pages are skipped.
        """
        from core.ai.librarian import subject_words
        from core.library.wiki_lookup import search, passage_for, _is_disambiguation
        q = " ".join(subject_words(text))
        if not q:
            return []
        out = []
        try:
            for r in search(q, limit=n + 3):
                path = r["path"]
                if hasattr(path, "open") and _is_disambiguation(path):
                    continue
                out.append((f"Wikipedia — {r['title']}", passage_for(path, r["title"], text, words)))
                if len(out) >= n:
                    break
        except Exception:
            return []
        return out

    @staticmethod
    def _wikipedia_background(user_input: str, words: int = 110):
        """
        Openings of the Wikipedia articles the message names (by title — a few
        milliseconds, no search). Returns (prompt text, ["Wikipedia — Title"]).
        """
        from core.library.wiki_lookup import find_articles, lead
        found = find_articles(user_input, max_articles=2)
        if not found:
            return "", []
        notes = [f"{title}: {lead(path, words)}" for title, path in found]
        text = ("What Wikipedia says (use it for facts; talk about it in your own words):\n"
                + "\n\n".join(notes) +
                "\nThat is ALL your library has on this. If they ask for more than it says "
                "(lore, plot, names, events), say that's all you've got on it — never fill in.")
        return text, [f"Wikipedia — {title}" for title, _ in found]

    def _my_point(self):
        """(lat, lon) of where they are: set on the Map, else the place they named."""
        u = self.memory.data["user"]
        point = u.get("location_point")
        if point and len(point) == 2:
            return float(point[0]), float(point[1])
        loc = u.get("location_estimate", "")
        if loc and self.map_engine and self.map_engine.is_ready():
            results = self.map_engine.search_locations(loc, limit=1)
            if results:
                return results[0].lat, results[0].lon
        return None

    def _weather_here(self) -> str:
        """The weather lines for where they are (core/app/weather.py), or ''."""
        try:
            here = self._my_point()
            if here:
                from core.app import weather
                return weather.here(here[0], here[1], weather.shared_log()).for_prompt()
        except Exception:
            pass
        return ""

    def _map_context(self, with_weather: bool = False) -> str:
        if not self.map_engine:
            return ""
        try:
            here = self._my_point()
            if here:
                return self.map_engine.context_for_prompt(here[0], here[1], with_weather)
        except Exception:
            pass
        return ""

    @staticmethod
    def boundary_message(mode: str, sufficiency: str, has_sources: bool) -> str:
        """Short status note about mode and sources (empty when all is normal)."""
        source_note = ""
        if not has_sources:
            source_note = " | No verified sources found"
        elif sufficiency == "CONFLICTING":
            source_note = " | Sources conflict — conservative option shown"
        elif sufficiency == "WEAK":
            source_note = " | Limited sources — verify if possible"
        return (BOUNDARY_SIGNALS.get(mode, "") + source_note).strip(" |")
