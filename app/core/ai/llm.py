"""
LLM Engine — any Ollama model (default LFM2.5 1.2B Instruct), token streaming.
Fully offline. Unlimited. No API keys.
"""

import re
import requests
import json
from typing import Generator, List, Dict, Optional, Callable


# Temperature by intent — deterministic for safety-critical,
# warmer for conversation and reflection
INTENT_TEMPERATURE = {
    "emergency":  0.15,   # As deterministic as possible — follow the source
    "procedure":  0.25,   # Consistent steps
    "diagnose":   0.30,   # Some flexibility but grounded
    "identify":   0.25,   # Consistent identification
    "locate":     0.40,
    "explain":    0.55,
    "assess":     0.55,
    "plan":       0.60,
    "discuss":    0.80,   # Conversational, varied
    "reflect":    0.85,   # Warm, personal, never robotic
    "crisis":     0.40,   # Calm and steady — not robotic, not loose
    "code":       0.20,   # A program to write: exact, not inventive (core/ai/reply_format.writes_code)
    # Chat tab, by the tone read from their message (core/ai/tone.py)
    "chat_annoyed": 0.35,  # stick to the point, no flourishes
    "chat_low":     0.50,
    "chat_curious": 0.55,
    "chat_neutral": 0.65,
    "chat_excited": 0.80,
}

DEFAULT_TEMPERATURE = 0.65

# Step-by-step and explaining answers need room: 300 tokens cut instructions
# off mid-step. Chat stays short (and quick).
LONG_INTENTS = {"procedure", "plan", "explain", "diagnose", "assess", "identify", "emergency"}
# A whole program needs room: the owner's snake script stopped half way at 650
CODE_TOKENS, CODE_TOKENS_LOW = 1600, 900
THINK_TOKENS = 1200          # room for the reasoning before the answer
CUT_SHORT_NOTE = "\n\n*(That's where I had to stop — say \"go on\" for the rest.)*"


def _line_key(line: str) -> str:
    """A line without its numbering, case or end punctuation ("4. Use the sun…" = "5. use the sun")."""
    import re
    key = re.sub(r"^[\W\d]*(?:step\s*\d+\W*)?", "", line.lower())
    return " ".join(key.split()).rstrip(" .:;,")


def _same_point(a: str, b: str) -> bool:
    """
    Two long lines saying the same thing with a word or two swapped — the
    bench's loop: "…determine the direction of the meridian", "…of the true
    meridian", "…of the magnetic meridian". Needs 12+ words each, so short
    parallel steps ("Wash it in cold water" / "…warm water") are left alone.
    """
    import difflib
    wa, wb = a.split(), b.split()
    if min(len(wa), len(wb)) < 12 or abs(len(wa) - len(wb)) > max(len(wa), len(wb)) * 0.2:
        return False
    return difflib.SequenceMatcher(None, wa, wb, autojunk=False).ratio() >= 0.85


def sampling_for(model: str, intent: str, temperature: float) -> dict:
    """How the model picks its words (Ollama options), in one place."""
    if "lfm" in (model or "").lower():
        # The librarian: Liquid's own settings for LFM2.5 (its model card) —
        # it extracts facts, so it should stay literal
        return {"temperature": min(temperature, 0.1), "top_k": 50, "repeat_penalty": 1.05}
    return {
        "temperature":    temperature,
        "top_p":          0.9,
        "repeat_penalty": 1.1,   # Reduce repetitive phrasing
        "repeat_last_n":  256,   # …over whole steps, not just the last 64 tokens
    }


def _repeat_point(text: str, seen: list, checked: list, final: bool = False) -> Optional[int]:
    """
    Where a repeated line starts in `text` (None if no line repeats).
    Step 1: take the lines finished since the last check (with final=True,
            the last line too — it has no newline after it)
    Step 2: a line of 30+ characters said before, numbering aside → there
    Step 3: a long line that's the same as an earlier one bar a word or two → there
    "- Wear gloves." twice is fine (too short to count).
    """
    start = checked[0]
    end = len(text) if final else text.rfind("\n")
    pos = start
    for line in text[start:end].split("\n"):
        key = _line_key(line)
        if len(key) >= 30:
            if key in seen or any(_same_point(key, old) for old in seen):
                return pos
            seen.append(key)
        pos += len(line) + 1
    # Step 4: short sentences going round in circles (see _short_loop)
    return _short_loop(text, end) if end > start else None


_SENTENCE = re.compile(r"[^\n.!?]+[.!?]*")


def _short_loop(text: str, end: int) -> Optional[int]:
    """
    Where short sentences start going round in circles (None if they don't).
    The owner's PDA (2026-12-11) ran on for a whole screen of
    "If no outcome, no future. / If no future, no continuation. / …" and then
    round "If no instance, no example. / If no example, no case. / …" — every
    line too short for the long-line check above.
    Step 1: the finished sentences (or lines), with where each starts
    Step 2: a pair of sentences said again in the same order → where the pair starts again
    Step 3: six or more in a chain — same first two words, the same length,
            each picking up the last one's final word → where the chain starts
    "- Wear gloves." twice is fine (one sentence, not a pair).
    """
    units = []
    for m in _SENTENCE.finditer(text, 0, end):
        key = _line_key(m.group())
        words = key.replace(",", " ").split()
        if words:
            units.append((m.start() + len(m.group()) - len(m.group().lstrip()), key, words))
    cuts = []
    # Step 2: a repeated pair
    pairs = {}
    for i in range(1, len(units)):
        a, b = units[i - 1][1], units[i][1]
        if len(a) >= 8 and len(b) >= 8 and len(units[i][2]) <= 12:
            if (a, b) in pairs and pairs[(a, b)] < i - 1:
                cuts.append(units[i - 1][0])
                break
            pairs.setdefault((a, b), i)
    # Step 3: a chain
    run = 1
    for i in range(1, len(units)):
        prev, cur = units[i - 1][2], units[i][2]
        linked = (len(cur) <= 8 and len(prev) == len(cur) and prev[:2] == cur[:2]
                  and prev[-1] in cur[:-1])
        run = run + 1 if linked else 1
        if run >= 6:
            cuts.append(units[i - 5][0])
            break
    return min(cuts, default=None)


# A model about to use a tool often says so first ("I'll check your journal…")
_ANNOUNCE = re.compile(r"^(?:i'?ll|i will|let me|let's|i'm going to|i am going to|checking|looking|"
                       r"one moment|first,? i|i need to|to answer)", re.I)


def fast_local_url(url: str) -> str:
    """
    "localhost" → "127.0.0.1".

    On Windows, Python tries localhost's IPv6 address (::1) first, but
    Ollama only listens on IPv4 — Windows then waits about 2 seconds
    before falling back. That was added to EVERY request (the ~2.4 s
    wait before each reply, and the slow Settings window).
    """
    return (url or "http://localhost:11434").rstrip("/").replace("://localhost", "://127.0.0.1")


def _thinking_off(model: str) -> dict:
    """
    Qwen3 and other "thinking" models write a hidden <think> essay before
    answering unless told not to — wasted time here. Only those models get
    the switch (Ollama rejects it for models that can't think).
    """
    m = (model or "").lower()
    return {"think": False} if any(k in m for k in ("qwen3", "deepseek-r1", "qwq", "magistral")) else {}


def strip_thinking(text: str) -> str:
    """Remove a <think>…</think> block if a model wrote one anyway — or the
    reasoning before a lone </think> (thinking-only models: their template
    opens the block, so only the closing tag shows up)."""
    import re
    text = re.sub(r"<think>.*?</think>\s*", "", text or "", flags=re.S)
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    return text.lstrip()


class LLMEngine:
    def __init__(self, config):
        self.config = config
        self.base_url = config.ollama_url
        self.last_stats: Dict = {}     # Ollama's timing for the last streamed reply
        self.last_complete_stats: Dict = {}   # …and for the last complete() call

    def is_available(self) -> bool:
        """
        Check Ollama is answering.

        On Windows "localhost" can resolve to the IPv6 address first while
        Ollama only listens on 127.0.0.1 — if localhost fails, try 127.0.0.1
        and switch to it when it works.
        """
        self.last_error = ""
        from core.ai import ollama_local
        own = ollama_local.active_url()
        mine = bool(own) and ollama_local.own_running()
        for url in self._candidate_urls():
            # Our own Ollama (models in app\models) is running: wait for it and
            # never fall back to another one — that one hasn't got the models
            # (owner, 2026-12-04: a busy USB PC switched to the installed Ollama
            # on 11434 and said "isn't reading them")
            if mine and url != own:
                break
            try:
                r = requests.get(f"{url}/api/tags", timeout=10 if mine else 3)
                if r.status_code == 200:
                    self.base_url = url
                    return True
                self.last_error = f"HTTP {r.status_code}"
            except requests.exceptions.ConnectionError:
                self.last_error = "nothing is listening there"
            except requests.exceptions.Timeout:
                self.last_error = "no answer within 3 seconds"
            except Exception as e:
                self.last_error = str(e)
        if mine:
            self.last_error = "Prometheus's own Ollama is " + ollama_local.own_problem()
        return False

    @property
    def base_url(self) -> str:
        return self._base_url

    @base_url.setter
    def base_url(self, url: str):
        self._base_url = fast_local_url(url)

    def _candidate_urls(self) -> List[str]:
        """
        Prometheus's own Ollama first (models in prometheus/models), then
        127.0.0.1 (fast on Windows), then the address exactly as typed.
        """
        from core.ai import ollama_local
        own = ollama_local.active_url()
        typed = (self.config.ollama_url or "http://localhost:11434").rstrip("/")
        fast = fast_local_url(typed)
        urls = [fast] if fast == typed else [fast, typed]
        return ([own] if own else []) + [u for u in urls if u != own]

    def list_models(self) -> List[str]:
        """Names of the models pulled into Ollama (empty if unreachable)."""
        try:
            r = requests.get(f"{self.base_url}/api/tags", timeout=3)
            if r.status_code == 200:
                return sorted(m["name"] for m in r.json().get("models", []))
        except Exception:
            pass
        return []

    @staticmethod
    def _has_model(installed: List[str], wanted: str) -> bool:
        """'llama3.2' matches 'llama3.2:latest'; 'llama3.2:3b' must match exactly."""
        if not wanted:
            return False
        wanted = wanted.lower()
        installed = [m.lower() for m in installed]
        if ":" in wanted:
            return wanted in installed
        return any(m.split(":")[0] == wanted for m in installed)

    def missing_models(self) -> List[str]:
        """Models the settings ask for that aren't pulled yet."""
        installed = self.list_models()
        wanted = {self.config.speaker_model}
        if self.config.two_models:
            wanted.add(self.config.librarian_model)
        return sorted(m for m in wanted if m and not self._has_model(installed, m))

    def model_available(self) -> bool:
        """True if every model the settings use is pulled."""
        return not self.missing_models()

    def stream(
        self,
        messages: List[Dict],
        system_prompt: str,
        on_token: Callable[[str], None],
        on_done: Callable[[str], None],
        on_error: Callable[[str], None],
        tab_id: str = "",
        intent: str = "",
        model: str = "",
        on_thinking: Optional[Callable[[], None]] = None,
        tools: Optional[List[Dict]] = None,
        run_tools: Optional[Callable[[List[Dict]], List[Dict]]] = None,
        max_rounds: int = 3,
    ):
        """
        Stream tokens from the speaker (the model that talks to you).
        Temperature varies by intent — lower for safety-critical,
        higher for conversation and reflection.

        tools + run_tools (core/ai/tool_calls): the model may ask for one of
        the app's tools instead of answering. Then run_tools(calls) → the
        "tool" messages, and the model is asked again with them — at most
        max_rounds asks; the last one has no tools, so it must answer.
        A model Ollama says can't use tools is asked again without them
        (and remembered: `_no_tools`).
        """
        model = model or self.config.model_for_tab(tab_id)
        temperature = INTENT_TEMPERATURE.get(intent, DEFAULT_TEMPERATURE)
        # A thinking-only model (the 2507 "qwen3:4b") writes its reasoning
        # into the reply when told not to think — asked to think, Ollama keeps
        # the reasoning apart and only the answer is shown
        think = self.thinks(model, intent) or self.thinks_anyway(model)
        told_thinking = False
        no_tools = self.__dict__.setdefault("_no_tools", set())
        if model in no_tools:
            tools = None
        convo = [{"role": "system", "content": system_prompt}] + list(messages)
        full_response = ""
        rounds = 0

        try:
            while True:
                rounds += 1
                offer = tools if (tools and run_tools and rounds <= max_rounds) else None
                in_think = False      # inside a <think> block a model wrote anyway
                seen_lines: list = []        # finished lines so far (loop guard)
                checked = [len(full_response)]   # how far full_response has been checked
                calls: List[Dict] = []
                done_reason = None
                held, released = "", False
                payload = {
                    "model": model,
                    "messages": convo,
                    "stream": True,
                    "keep_alive": self.keep_alive(),
                    **({"think": True} if think else _thinking_off(model)),
                    **({"tools": offer} if offer else {}),
                    "options": {
                        "num_ctx":     self.context_for(model),
                        # thinking uses up reply tokens too — give it room
                        "num_predict": self.reply_tokens(intent) + (THINK_TOKENS if think else 0),
                        **sampling_for(model, intent, temperature),
                    }
                }
                this_round = ""

                with requests.post(
                    f"{self.base_url}/api/chat",
                    json=payload,
                    stream=True,
                    timeout=120
                ) as response:

                    if response.status_code != 200:
                        body = response.text[:300] if hasattr(response, "text") else ""
                        if offer and response.status_code == 400 and "tool" in body.lower():
                            no_tools.add(model)          # this model can't use tools: answer without
                            tools = None
                            rounds -= 1
                            continue
                        on_error(f"Ollama error: {response.status_code}")
                        return

                    for line in response.iter_lines():
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        msg = data.get("message", {}) or {}
                        if msg.get("tool_calls"):
                            calls += msg["tool_calls"]     # asked for a tool (run after this round)
                        if not told_thinking and msg.get("thinking"):
                            told_thinking = True       # say it's thinking, once
                            if on_thinking:
                                on_thinking()
                        token = msg.get("content", "")
                        # Hide a <think>…</think> block if one comes through anyway
                        if token and (in_think or ("<think>" in token and not this_round.strip())):
                            in_think = "</think>" not in token
                            token = token.split("</think>", 1)[1].lstrip() if "</think>" in token else ""
                        elif token and "</think>" in token:
                            # Reasoning written as the reply, closed by a lone
                            # </think>: keep only what follows; the final reply
                            # replaces what was shown, and next time it's asked
                            # to think (kept apart)
                            full_response = full_response[:len(full_response) - len(this_round)]
                            this_round, token = "", token.split("</think>", 1)[1].lstrip()
                            seen_lines.clear()
                            checked[0] = len(full_response)
                            self.__dict__.setdefault("_thinks_anyway", set()).add(model)
                        # With tools on offer, "I'll check the map…" before a tool
                        # call is held back: dropped if the call comes, said if not
                        if token and offer and not released:
                            held += token
                            h = held.lstrip()
                            if len(h) < 14 or (_ANNOUNCE.match(h) and len(h) < 300
                                               and not re.search(r"[.!?…:]\s+\S", h)):
                                token = ""
                            else:
                                token, held, released = held, "", True
                        if token and not this_round:
                            token = token.lstrip()        # a reply starts with its first word
                            if token and full_response and not full_response.endswith("\n"):
                                token = "\n\n" + token     # (after words said before a tool)
                        if token:
                            full_response += token
                            this_round += token
                            on_token(token)
                            # Stuck in a loop? The bench caught the same step
                            # three times over ("Use the position of the sun…").
                            # A finished line said before → stop there.
                            if "\n" in token:
                                cut = _repeat_point(full_response, seen_lines, checked)
                                checked[0] = full_response.rfind("\n") + 1
                                if cut is not None:
                                    full_response = full_response[:cut].rstrip()
                                    on_done(full_response)
                                    return

                        if data.get("done"):
                            # Ollama reports where the time went (nanoseconds); a
                            # tool round's time adds to the answer's
                            ns = lambda k: int(data.get(k, 0) or 0) // 1_000_000
                            stats = {
                                "load_ms":        ns("load_duration"),
                                "prompt_tokens":  int(data.get("prompt_eval_count", 0) or 0),
                                "prompt_eval_ms": ns("prompt_eval_duration"),
                                "gen_tokens":     int(data.get("eval_count", 0) or 0),
                                "gen_ms":         ns("eval_duration"),
                            }
                            if rounds > 1 and self.last_stats:
                                stats = {k: v + self.last_stats.get(k, 0) for k, v in stats.items()}
                            self.last_stats = stats
                            self._note_load(model, ns("load_duration"))
                            done_reason = data.get("done_reason")
                            break

                # Words held back and no tool asked for after all: say them now
                if held and not calls:
                    token = held.lstrip() if not this_round else held
                    if token and full_response and not this_round and not full_response.endswith("\n"):
                        token = "\n\n" + token
                    full_response += token
                    this_round += token
                    on_token(token)
                    held = ""
                # A tool was asked for: run it, hand back what it said, ask again
                if calls and offer:
                    convo.append({"role": "assistant", "content": this_round, "tool_calls": calls})
                    convo += run_tools(calls)
                    continue

                # The last line has no newline after it: check it too
                cut = _repeat_point(full_response, seen_lines, checked, final=True)
                if cut is not None:
                    full_response = full_response[:cut].rstrip()
                # Hit the length limit mid-reply: say so, so it
                # doesn't just stop mid-step ("go on" continues)
                elif done_reason == "length" and full_response.strip():
                    note = CUT_SHORT_NOTE
                    full_response += note
                    on_token(note)
                on_done(full_response)
                return

        except requests.exceptions.ConnectionError:
            on_error(
                "Cannot connect to Ollama. "
                "Please ensure Ollama is running: 'ollama serve'"
            )
        except Exception as e:
            on_error(f"Error: {str(e)}")

    def warm_up(self, system_prompt: str = "", tab_id: str = "prometheus", model: str = ""):
        """
        Load the model and read the companion prompt once, at startup, so the
        first real message doesn't pay for it. Ollama keeps the prompt it just
        read, so a message that starts with the same text skips re-reading it.
        Blocking — run it on a background thread.
        """
        model = model or self.config.model_for_tab(tab_id)
        try:
            requests.post(f"{self.base_url}/api/chat", json={
                "model": model,
                **_thinking_off(model),
                "messages": ([{"role": "system", "content": system_prompt}] if system_prompt else [])
                            + [{"role": "user", "content": "hi"}],
                "stream": False,
                "keep_alive": self.keep_alive(),
                "options": {"num_ctx": self.context_for(model), "num_predict": 1},
            }, timeout=120)
            self.probe_thinking(model)
            return True
        except Exception:
            return False

    def thinks_anyway(self, model: str) -> bool:
        """This model reasons before every answer, whatever it's told (found by probe_thinking)."""
        return model in self.__dict__.get("_thinks_anyway", set())

    def probe_thinking(self, model: str) -> bool:
        """
        Does this model think before answering even when told not to?
        Owner, with qwen3:4b as the speaker: the reply was its reasoning
        ("We are in a conversation where Ethan asks 'who are you'…"), cut off
        before any answer. The current qwen3:4b (2507) is thinking-only.
        Step 1: only models that can think (qwen3, deepseek-r1…) are asked
        Step 2: "Reply with just the word OK", thinking off: anything longer
                than a few words is reasoning
        Step 3: remember it (thinks_anyway) and say what to use instead
                (self.notice, shown by the window)
        """
        if not _thinking_off(model) or model in self.__dict__.get("_probed", set()):
            return self.thinks_anyway(model)
        self.__dict__.setdefault("_probed", set()).add(model)
        try:
            r = requests.post(f"{self.base_url}/api/chat", json={
                "model": model, **_thinking_off(model),
                "messages": [{"role": "user", "content": "Reply with just the word OK."}],
                "stream": False, "keep_alive": self.keep_alive(),
                "options": {"num_ctx": self.context_for(model), "num_predict": 24, "temperature": 0},
            }, timeout=120)
            text = (r.json().get("message", {}) or {}).get("content", "") or ""
        except Exception:
            return False
        if "</think>" not in text and len(text.split()) <= 3:
            return False
        self.__dict__.setdefault("_thinks_anyway", set()).add(model)
        base = model.split(":")[0]
        size = model.split(":")[1].split("-")[0] if ":" in model else ""
        faster = f"{base}:{size}-instruct" if base == "qwen3" and size else ""
        self.notice = (f"{model} thinks before every answer, so replies start slower (its thinking "
                       f"isn't shown)." + (f" For quick replies use {faster}: python -m "
                                           f"core.ai.ollama_local --pull {faster}, then pick it in "
                                           f"Settings → Model." if faster else ""))
        return True

    def complete(
        self,
        system_prompt: str,
        prompt: str,
        tab_id: str = "",
        temperature: float = 0.2,
        max_tokens: int = 700,
        timeout: int = 90,
        model: str = "",
    ) -> str:
        """
        Blocking, non-streamed completion.
        Used by the Training Path, which needs the whole derivation
        before it can check it. Raises on connection or HTTP errors
        so the caller can fall back to the Knowledge Path.
        """
        model = model or self.config.model_for_tab(tab_id)
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": prompt},
            ],
            "stream": False,
            "keep_alive": self.keep_alive(),
            **({"think": True} if self.thinks_anyway(model) else _thinking_off(model)),
            "options": {
                "num_ctx":        self.context_for(model),
                "num_predict":    max_tokens + (THINK_TOKENS if self.thinks_anyway(model) else 0),
                **sampling_for(model, "", temperature),
            },
        }
        r = requests.post(f"{self.base_url}/api/chat", json=payload, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        # Where the time went, for the log (the librarian's calls are timed this way)
        ns = lambda k: int(data.get(k, 0) or 0) // 1_000_000
        self.last_complete_stats = {
            "load_ms": ns("load_duration"),
            "prompt_tokens": int(data.get("prompt_eval_count", 0) or 0),
            "prompt_eval_ms": ns("prompt_eval_duration"),
            "gen_tokens": int(data.get("eval_count", 0) or 0),
            "gen_ms": ns("eval_duration"),
        }
        self._note_load(model, self.last_complete_stats["load_ms"])
        return strip_thinking(data.get("message", {}).get("content", ""))

    # Swap watch. The owner's card had 1.1 GB free of 8 GB (other programs);
    # the two models need ~2.7 GB together, so Ollama unloaded one to load the
    # other on EVERY step — 1.5–3 s each, most layers on the processor.
    # A model that was already loaded once and needs loading again (>0.7 s)
    # is a swap; two swaps → `thrashing`: one model for the rest of the run.
    SWAP_MS = 700

    def thinks(self, model: str, intent: str) -> bool:
        """Think it through first? Setting on, a hard question, a model that can,
        full power, and the graphics card not already swapping models."""
        return (bool(getattr(self.config, "think_hard", False)) and intent in LONG_INTENTS
                and intent != "emergency" and bool(_thinking_off(model))
                and not getattr(self.config, "low_power_active", False)
                and not getattr(self, "thrashing", False))

    # The speaker's window when our own Ollama runs with the 8-bit conversation
    # cache (core/ai/ollama_local.KV_CACHE_TYPE): twice the chat in the same
    # video memory. Owner: "it has a very hard time remembering things it
    # previously said" — at 4,096 tokens, three long answers and one
    # question's library passages filled it.
    SPEAKER_CONTEXT = 8192

    def keep_alive(self):
        """
        How long Ollama keeps the models loaded after a message. Our own
        server: for as long as the app is open (it's stopped when the app
        closes) — after 30 idle minutes the next message used to wait 1.5–3 s
        for both models to load again. Someone else's Ollama: the setting
        (30 minutes), so the models don't stay in memory after we close.
        """
        from core.ai import ollama_local
        if ollama_local.compact_cache(getattr(self, "_base_url", "") or ""):
            return -1
        return self.config.keep_alive

    def context_for(self, model: str = "") -> int:
        """
        num_ctx for this model. Always the same number for the same model —
        a different one makes Ollama reload it.
        Step 1: the librarian, low power, or someone else's Ollama → the
                usual window (config.context_window, 4,096)
        Step 2: the speaker on our own server at full power → 8,192
        """
        from core.ai import ollama_local
        base = int(getattr(self.config, "context_window", 4096) or 4096)
        speaker = getattr(self.config, "speaker_model", "")
        if (model or speaker) != speaker or getattr(self.config, "low_power_active", False):
            return base
        if not ollama_local.compact_cache(getattr(self, "_base_url", "") or ""):
            return base
        return max(base, self.SPEAKER_CONTEXT)

    def reply_room(self, intent: str = "", model: str = "") -> int:
        """Tokens this reply may use, thinking included — kept free in the model's window."""
        model = model or getattr(self.config, "speaker_model", "")
        return self.reply_tokens(intent) + (THINK_TOKENS if self.thinks(model, intent) else 0)

    def reply_tokens(self, intent: str = "") -> int:
        """How long a reply may be: longer for steps and explanations,
        shorter in low-power mode (each word costs more on a processor)."""
        base = int(getattr(self.config, "max_tokens", 300) or 300)
        low = getattr(self.config, "low_power_active", False)
        if intent == "code":
            return CODE_TOKENS_LOW if low else max(base, CODE_TOKENS)
        if intent in LONG_INTENTS:
            return min(max(base, 650), 450) if low else max(base, 650)
        return min(base, 220) if low else base

    def _note_load(self, model: str, load_ms: int):
        seen = self.__dict__.setdefault("_loaded_once", set())
        if model in seen and load_ms > self.SWAP_MS:
            self.swaps = getattr(self, "swaps", 0) + 1
            if self.swaps >= 2:
                self.thrashing = True
        seen.add(model)

    def summarize(self, conversation_text: str) -> str:
        """
        Generate a summary of conversation history.
        Used for rolling context management.
        Blocking call (not streamed).
        Low temperature — factual compression, not creative.
        """
        try:
            # The librarian, unless the card can't hold both models (then the
            # speaker, already loaded — no swap just for a summary)
            model = (self.config.speaker_model if getattr(self, "thrashing", False)
                     else self.config.librarian_model or self.config.fast_model)
            payload = {
                "model": model,
                **_thinking_off(model),
                "messages": [{
                    "role": "user",
                    "content": (
                        "Summarise this conversation as notes for yourself, so you can carry on "
                        "with it later. Keep every name, number and place; what they said about "
                        "themselves and their situation; what YOU told them — the advice, steps, "
                        "amounts and names you gave, a few words each; what was decided; and what "
                        "they were asking about last. 5-8 short lines of plain facts, no comments:"
                        "\n\n" + conversation_text
                    )
                }],
                "stream": False,
                "keep_alive": self.keep_alive(),
                "options": {
                    "num_ctx":     self.context_for(model),
                    "num_predict": 260,
                    "temperature": 0.2,   # Very low — factual summary
                    "repeat_penalty": 1.1,
                }
            }

            r = requests.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=60
            )

            if r.status_code == 200:
                return strip_thinking(r.json()["message"]["content"])

        except Exception:
            pass

        return ""

    def build_system_prompt(
        self,
        tab_system: str,
        user_context: str,
        knowledge_context: str,
        confidence_note: str = "",
        decision_addendum: str = "",
        llm_bounds: str = "",
    ) -> str:
        """
        Build the full system prompt with all governance layers.

        Order matters for 3B models — most important context goes last,
        closest to where the model actually generates from.
        """
        # Order: the rules, then how to answer, then about them, then the
        # library LAST — right before their message, where a small model
        # pays most attention. Plain headings: ALL-CAPS ones were repeated
        # back in replies.
        parts = [tab_system] if tab_system else []

        if llm_bounds:
            parts.append(llm_bounds.strip())

        if decision_addendum:
            parts.append("How to answer:\n" + decision_addendum.strip())

        if user_context and user_context.strip() not in ("No user context yet.", "Day: 1"):
            parts.append("About them:\n" + user_context.strip())

        if confidence_note:
            parts.append(confidence_note.strip())

        if knowledge_context:
            parts.append("From the library (answer from this):\n" + knowledge_context.strip())

        if not decision_addendum and not llm_bounds:
            parts.append("Be concise. Match length to what's needed. "
                         "Speak naturally. When uncertain, say so.")

        return "\n\n".join(parts)
