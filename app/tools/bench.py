"""
Bench — ask Prometheus a fixed set of real questions, with the real models,
and write down what happened. Run it after an update and send the report:
it shows in one go what used to take a dozen debug runs.

    python tools/bench.py             all ~100 questions (about an hour on a graphics card)
    python tools/bench.py --quick     the ~20 most telling ones (a few minutes)
    python tools/bench.py --think     with "Think it through" on, to compare
    python tools/bench.py --section medical    one section's questions only

Step 1: start the models the way the app does (its own Ollama if the models
        are in app\\models), and pick full or low power the same way
Step 2: load the library (meaning search + word search)
Step 3: each question goes through exactly what the window does — the same
        pipeline, the same chat history, the same prompt — in a fresh chat
        (your own chats and memory are never changed)
Step 4: check each reply: does it mention what it should, does it avoid what
        it shouldn't (copied instructions, file names, links), did a
        picture come with it, how long until it started speaking
        — and for the high-risk ones (medicine, chemistry, water), whether
        its figures and safety claims are in the passages it was given (the
        same check the window runs, core/answers/verify.py)
Step 5: logs/bench_<date>_<time>.md — every question, every reply, the
        librarian's facts, the sources, the pictures and the timings — and
        logs/bench_<…>.json, which the next run compares itself with: what
        got better, what got worse, faster or slower

The questions come from the owner's own debug logs (the lye from wood ash,
the log shelter, Halo, "who is confuscious" …) plus follow-ups and memory.
"""

import copy
import json
import os
import re
import sys
import time
from pathlib import Path

# Run from anywhere: work in the app folder (one up from tools/)
ROOT_DIR = Path(__file__).resolve().parent.parent
os.chdir(ROOT_DIR)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Phrases a reply should never contain: copied instructions, file names, links
NEVER = ["source status", "library facts", "from the library (answer", "behavioural",
         "retrieved knowledge", "http://", "https://", "example.com", "[1]", "[2]",
         "fm_3-05", "_survival_", ".pdf", "what the library says", "source 1", "source 2",
         "source 3", "clarification needed", "the steps as the books give them",
         "dependency chain", "i don't have a library", "picture:", "picture shown under your reply"]
# A line that starts "Source: …" (a "rainwater source:" step is fine)
SOURCE_LINE = re.compile(r"(?m)^\W*sources?\s*:")

# The questions: tools/bench_cases.py
from tools.bench_cases import CASES  # noqa: E402

def say(msg=""):
    print(msg, flush=True)


# ── Step 1 ──────────────────────────────────────────────────────────────────

def start_models(config):
    from core.ai import ollama_local
    from core.ai.llm import LLMEngine
    from core.app import hardware
    say("Starting the models…")
    ollama_local.start(wait=20)
    llm = LLMEngine(config)
    if not llm.is_available():
        say(f"[X] Ollama isn't answering: {getattr(llm, 'last_error', '')}")
        return None
    missing = llm.missing_models()
    if missing:
        say(f"[X] Not installed: {', '.join(missing)} — run setup, or python -m core.ai.ollama_local --pull NAME")
        return None
    llm.warm_up()
    if config.two_models and config.librarian_model != config.speaker_model:
        llm.warm_up(model=config.librarian_model)      # both loaded, as the app does
    if config.power_mode == "auto":
        hw = hardware.detect()
        choice, why = hardware.recommend(hw, hardware.ollama_on_gpu(llm.base_url))
        config.low_power_active, config.power_reason = choice == "low", why
        config.hardware_summary = hw.summary()
    else:
        config.low_power_active = config.power_mode == "low"
    say(f"  Ollama: {llm.base_url} · speaker {config.speaker_model} · librarian "
        f"{config.librarian_model if config.two_models else '(off)'} · "
        f"{'low power' if config.low_power_active else 'full power'}")
    return llm


# ── Step 2 ──────────────────────────────────────────────────────────────────

def load_library():
    from core.library.rag import KnowledgeBase
    say("Loading the library…")
    kb = KnowledgeBase()
    kb.initialize_vector_db(status_callback=lambda m: say("  " + m))
    kb.ensure_index(status_callback=lambda m: say("  " + m))
    return kb


# ── Step 3 ──────────────────────────────────────────────────────────────────

def fresh_tab(tab_id: str):
    """A copy of a section with an empty chat — nothing of yours is touched."""
    from core.you.tabs import DEFAULT_TABS, Tab
    if tab_id == "entertainment":
        return Tab(id="custom_entertainment_bench", name="Entertainment", icon="", domains=["general"],
                   system_prompt="You are Prometheus, focused on: films, games, books and music.",
                   custom=True)
    for t in DEFAULT_TABS:
        if t.id == tab_id:
            tab = copy.deepcopy(t)
            tab.history, tab.summary, tab.chats = [], "", []
            return tab
    raise ValueError(tab_id)


def ask(pipeline, context_mgr, llm, tab, question: str) -> dict:
    """One message, exactly as the window sends it. Returns what happened."""
    from core.answers.pipeline import with_turn_context
    from core.answers.tracer import QueryTrace
    tab.add_message("user", question)
    trace = QueryTrace(query_preview=question[:80], tab_id=tab.id, timestamp=time.time())
    started = time.time()
    plan = pipeline.route(question, tab.id, trace, tab=tab)
    prepared = pipeline.prepare_knowledge(tab, question, plan, trace)
    prep_ms = int((time.time() - started) * 1000)
    if prepared.clarify_text:
        reply, first_ms = prepared.clarify_text, prep_ms
    else:
        reserve = len(prepared.system_prompt or "") + len(prepared.turn_context or "")
        room = llm.reply_room(prepared.intent, llm.config.model_for_tab(tab.id))
        history = context_mgr.messages_for(tab, reserve, room)
        recall = context_mgr.recall(tab, prepared.topic or question)
        turn_context = prepared.turn_context
        if recall:                                   # as the window does
            turn_context = (turn_context + "\n\n" + recall).strip()
            history = context_mgr.messages_for(tab, reserve + len(recall), room)
        messages = with_turn_context(history, turn_context)
        out, first = [], []

        def token(t):
            if not first:
                first.append(time.time())
            out.append(t)
        errors = []
        llm.last_stats = {}
        llm.__dict__.pop("_bench_final", None)
        llm.stream(messages, prepared.system_prompt, token,
                   lambda full: llm.__dict__.__setitem__("_bench_final", full), errors.append,
                   tab_id=tab.id, intent=prepared.intent)
        reply = "".join(out) if out else ("(error: " + "; ".join(errors) + ")")
        if out:
            # what the stream finally kept (a repeated step at the end is cut)
            reply = llm.__dict__.get("_bench_final", reply)
        first_ms = int(((first[0] if first else time.time()) - started) * 1000)
    total_ms = int((time.time() - started) * 1000)
    tab.add_message("assistant", reply)
    return {"question": question, "reply": reply, "prep_ms": prep_ms, "first_ms": first_ms,
            "total_ms": total_ms, "mode": getattr(prepared.mode, "value", str(prepared.mode)),
            "intent": prepared.intent, "librarian": trace.librarian_text, "search_ms": getattr(trace, "search_ms", 0),
            "librarian_stats": getattr(trace, "librarian_stats", ""),
            "sources": list(prepared.sources or []),
            "pictures": [Path(p).name for p in (prepared.images or [])],
            "speaker_stats": dict(getattr(llm, "last_stats", {}) or {}),
            "training": bool(getattr(plan, "use_training_path", False)),
            "passages": list(getattr(prepared, "passages", []) or []),
            "gap": getattr(prepared, "gap", ""),
            "high_risk": _high_risk(tab.id, prepared.intent, question)}


def _high_risk(tab_id: str, intent: str, question: str) -> bool:
    from core.answers import verify
    return verify.high_risk(tab_id, intent, question)


# ── Step 4 ──────────────────────────────────────────────────────────────────

def check(result: dict, expect, avoid, wants_picture, name: str, origin: str, confirm=None) -> list:
    """
    What went wrong with one reply ([] = fine). `confirm(system, prompt)` is
    the librarian, for the claims the word check can't place (None = words only).
    """
    text = result["reply"].lower()
    problems = []
    words = [w.replace("{name}", name.lower()).replace("{origin}", (origin or name).lower()) for w in expect]
    if words and not any(w in text for w in words):
        problems.append("mentions none of: " + ", ".join(words))
    for bad in list(avoid) + NEVER:
        if bad.lower() in text:
            problems.append(f'contains "{bad}"')
    if SOURCE_LINE.search(text):
        problems.append('has a "Source:" line')
    if wants_picture and not result["pictures"]:
        problems.append("no picture (fine if your library has none of this — "
                        "or run python tools/ingest.py --figures)")
    if result["reply"].startswith("(error"):
        problems.append("the model didn't answer")
    # Same check as the stream's loop guard (exact or near-copy lines)
    from core.ai.llm import _repeat_point
    if _repeat_point(result["reply"], [], [0], final=True) is not None:
        problems.append("repeats itself")
    # High-risk: its figures and safety claims must be in what it was given
    if result.get("high_risk") and not result["reply"].startswith("(error"):
        from core.answers import verify
        try:
            c = verify.check(result["reply"], result.get("passages") or [], confirm)
            result["unchecked"] = list(c.unsupported)
            if c.unsupported:
                shown = "; ".join(f"“{u[:70]}”" for u in c.unsupported[:2])
                problems.append(f"not in its sources: {shown}" + (f" (+{len(c.unsupported) - 2})"
                                                                  if len(c.unsupported) > 2 else ""))
        except Exception:
            pass
    return problems


def repeats_last(reply: str, previous: str) -> bool:
    """Two or more long lines of this reply are (near-)copies of lines of the previous one."""
    from core.ai.llm import _line_key, _same_point
    before = [_line_key(l) for l in previous.splitlines()]
    before = [k for k in before if len(k) >= 30]
    hits = 0
    for line in reply.splitlines():
        key = _line_key(line)
        if len(key) >= 30 and any(key == b or _same_point(key, b) for b in before):
            hits += 1
    return hits >= 2


# ── Step 5 ──────────────────────────────────────────────────────────────────

def _key(r: dict) -> str:
    return f"{r['case']} | {r['question']}"


def save_results(rows, config, path: Path, think: bool):
    """The run as data, beside the report — what the next run compares with."""
    keep = ("case", "tab", "question", "problems", "first_ms", "total_ms", "unchecked")
    data = {"speaker": config.speaker_model,
            "librarian": config.librarian_model if config.two_models else "",
            "low_power": bool(getattr(config, "low_power_active", False)), "think": think,
            "rows": [{k: r.get(k) for k in keep} for r in rows]}
    path.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def last_results(before: Path):
    """The newest earlier run's data (logs/bench_*.json), or None."""
    runs = sorted(p for p in Path("logs").glob("bench_*.json") if p.stem < before.stem)
    for p in reversed(runs):
        try:
            return p, json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def compare(rows, earlier: dict) -> dict:
    """
    This run against an earlier one, question by question (only the questions
    both asked): which now pass, which now fail, and the speed.
    """
    before = {_key(r): r for r in earlier.get("rows", [])}
    both = [r for r in rows if _key(r) in before]
    better = [r for r in both if not r["problems"] and before[_key(r)]["problems"]]
    worse = [r for r in both if r["problems"] and not before[_key(r)]["problems"]]

    def median(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else 0
    return {"both": len(both), "better": better, "worse": worse,
            "passed_now": sum(1 for r in both if not r["problems"]),
            "passed_then": sum(1 for r in both if not before[_key(r)]["problems"]),
            "speaks_now": median([r["first_ms"] for r in both]),
            "speaks_then": median([before[_key(r)]["first_ms"] for r in both]),
            "before": before}


def comparison_lines(c: dict, when: str, same_setup: str) -> list:
    if not c["both"]:
        return []
    d = c["passed_now"] - c["passed_then"]
    lines = [f"## Compared with the last run ({when})", "",
             f"- Same {c['both']} questions: **{c['passed_now']} passed now, {c['passed_then']} then**"
             + (f" ({'+' if d > 0 else ''}{d})" if d else " (no change)"),
             f"- Started speaking after {c['speaks_now']} ms (median), {c['speaks_then']} ms then"]
    if same_setup:
        lines.append(f"- Not the same setup: {same_setup}")
    if c["better"]:
        lines += ["", "**Pass now:**"] + [f"- {r['tab']}: {r['question']}" for r in c["better"]]
    if c["worse"]:
        lines += ["", "**Fail now:**"] + [f"- {r['tab']}: {r['question']} — {'; '.join(r['problems'])}"
                                          for r in c["worse"]]
    return lines + [""]


def report(rows, config, started, think: bool) -> Path:
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(started))
    path = Path("logs") / f"bench_{stamp}.md"
    path.parent.mkdir(exist_ok=True)
    passed = sum(1 for r in rows if not r["problems"])
    firsts = sorted(r["first_ms"] for r in rows)
    median = firsts[len(firsts) // 2] if firsts else 0
    # Per section: how many passed
    sections = {}
    for r in rows:
        sections.setdefault(r["tab"], [0, 0])
        sections[r["tab"]][0] += not r["problems"]
        sections[r["tab"]][1] += 1
    checked = [r for r in rows if r.get("high_risk")]
    earlier = last_results(path)
    compared = []
    if earlier:
        e_path, e = earlier
        setup = []
        if e.get("speaker") != config.speaker_model:
            setup.append(f"speaker {e.get('speaker')} then")
        if bool(e.get("low_power")) != bool(getattr(config, "low_power_active", False)):
            setup.append("low power " + ("on" if e.get("low_power") else "off") + " then")
        if bool(e.get("think")) != think:
            setup.append("think it through " + ("on" if e.get("think") else "off") + " then")
        compared = comparison_lines(compare(rows, e), e_path.stem.replace("bench_", "").replace("_", " "),
                                    ", ".join(setup))
    lines = [f"# Prometheus bench — {stamp}", "",
             f"- Speaker: {config.speaker_model} · librarian: "
             f"{config.librarian_model if config.two_models else 'off'} · "
             f"{'low' if getattr(config, 'low_power_active', False) else 'full'} power"
             + (" · think it through: on" if think else ""),
             f"- This computer: {getattr(config, 'hardware_summary', '') or 'not checked'}",
             f"- **{passed} of {len(rows)} replies passed** · started speaking after "
             f"{median} ms (median), slowest {max(firsts) if firsts else 0} ms",
             "- By section: " + " · ".join(f"{t} {a}/{b}" for t, (a, b) in sections.items()),
             (f"- High-risk answers checked against their sources: {len(checked)}, "
              f"{sum(1 for r in checked if r.get('unchecked'))} with figures that weren't in them"
              if checked else "- No high-risk answers in this run"), ""] + compared + [
             "| | Section | Question | Speaks after | Problems |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {'✓' if not r['problems'] else '✗'} | {r['tab']} | {r['question']} | "
                     f"{r['first_ms']} ms | {'; '.join(r['problems']) or '—'} |")
    lines.append("")
    for r in rows:
        lines += [f"## {'✓' if not r['problems'] else '✗'} {r['case']} — “{r['question']}”", "",
                  f"*{r['tab']} · {r['intent']} · {r['mode']} · prep {r['prep_ms']} ms (library search {r.get('search_ms', 0)} ms) · "
                  f"speaks after {r['first_ms']} ms · done {r['total_ms']} ms*"
                  + (" · *(this question goes to the Training Path in the app)*" if r["training"] else ""), ""]
        if r["problems"]:
            lines += ["**Problems:** " + "; ".join(r["problems"]), ""]
        lines += ["**Reply:**", "", "> " + r["reply"].replace("\n", "\n> "), ""]
        st = r.get("speaker_stats") or {}
        if st:
            lines += [f"*Speaker: load {st.get('load_ms', 0)} ms · read {st.get('prompt_tokens', 0)} tokens "
                      f"{st.get('prompt_eval_ms', 0)} ms · wrote {st.get('gen_tokens', 0)} tokens "
                      f"{st.get('gen_ms', 0)} ms*", ""]
        if r["librarian"]:
            lines += [f"**Librarian:** {r['librarian']}" +
                      (f" ({r['librarian_stats']})" if r["librarian_stats"] else ""), ""]
        if r["sources"]:
            lines += ["**From:** " + "; ".join(r["sources"]), ""]
        if r["pictures"]:
            lines += ["**Pictures:** " + ", ".join(r["pictures"]), ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    save_results(rows, config, path, think)
    return path


def main(argv) -> int:
    from core.app.config import Config
    from core.ai.context_manager import ContextManager
    from core.answers.pipeline import QueryPipeline
    from core.you.memory import Memory
    from core.library.wiki_lookup import closest_article

    quick, think = "--quick" in argv, "--think" in argv
    section = argv[argv.index("--section") + 1] if "--section" in argv[:-1] else ""
    started = time.time()
    config = Config.load()
    config.think_hard = think
    llm = start_models(config)
    if llm is None:
        return 1
    kb = load_library()
    pipeline = QueryPipeline(Memory(), kb, llm)
    context_mgr = ContextManager(llm)
    name = pipeline.assistant_name()
    origin_hit = closest_article(name)
    origin = origin_hit[0] if origin_hit else ""

    cases = [c for c in CASES if (c[2] or not quick) and (not section or c[1] == section)]
    # The librarian double-checks claims the word check can't place (as the window does)
    model = config.librarian_model if config.two_models and not getattr(llm, "thrashing", False) \
        else config.speaker_model
    confirm = None if getattr(config, "low_power_active", False) else \
        (lambda system, prompt: llm.complete(system, prompt, model=model, temperature=0.0, max_tokens=80, timeout=90))
    say(f"\nAsking {sum(len(c[3]) for c in cases)} questions…")
    rows = []
    for case, tab_id, _, turns in cases:
        tab = fresh_tab(tab_id)
        for question, expect, avoid, picture in turns:
            try:
                result = ask(pipeline, context_mgr, llm, tab, question)
            except Exception as e:                      # keep going; note it
                result = {"question": question, "reply": f"(error: {e})", "prep_ms": 0, "first_ms": 0,
                          "total_ms": 0, "mode": "", "intent": "", "librarian": "", "librarian_stats": "",
                          "sources": [], "pictures": [], "training": False}
            result.update(case=case, tab=tab_id,
                          problems=check(result, expect, avoid, picture, name, origin, confirm))
            # "go on" that goes over the last answer again under new numbers
            last = next((r for r in reversed(rows) if r.get("case") == case), None)
            if last and repeats_last(result["reply"], last["reply"]):
                result["problems"].append("repeats the last answer")
            rows.append(result)
            say(f"  {'✓' if not result['problems'] else '✗'} {tab_id:<13} {result['first_ms']:>6} ms  "
                f"{question[:60]}" + (f"   — {result['problems'][0]}" if result["problems"] else ""))
    from core.ai import ollama_local
    ollama_local.stop()
    path = report(rows, config, started, think)
    passed = sum(1 for r in rows if not r["problems"])
    say(f"\n{passed} of {len(rows)} passed. Report: {path.resolve()}")
    earlier = last_results(path)
    if earlier:
        c = compare(rows, earlier[1])
        if c["both"]:
            d = c["passed_now"] - c["passed_then"]
            say(f"Last run: {c['passed_then']} of the same {c['both']} passed, now {c['passed_now']}"
                + (f" ({'+' if d > 0 else ''}{d})" if d else " (no change)")
                + f"; {len(c['better'])} pass now that didn't, {len(c['worse'])} fail now that didn't")
    say("Send that file — it has every reply in full.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
