"""
Merge the thinking guides from several AIs into one (owner, 2026-12-10: "make a
template … prompt as many ai's as i can and we can make a central style sheet based
on the average of best answers").

    python tools/merge_guides.py            answers/*.md → knowledge_base/reasoning/how_to_think.md
    python tools/merge_guides.py --check    say what it would keep, write nothing
    python tools/merge_guides.py --from FILE    a file with several answers (Name, then { … } each):
                                                each saved as its own answer, then merged

The prompt each AI was given: docs/thinking_guide/TEMPLATE.md. Each reply is a file
in docs/thinking_guide/answers/ (named after the AI).

Step 1: read each answer — its headings (matched to the template's, typos allowed),
        the "In short:" line and the numbered rules under each
Step 2: for each heading, group rules that say the same thing in different words
        (their meaning words overlap — a rule about units matches another about units)
Step 3: keep a group if at least half the answers have a rule in it (all of them
        while there's only one or two answers); the group's wording is the rule that
        agrees most with the others in it (the shortest when tied)
Step 4: the "In short:" line that agrees most with the rest
Step 5: write the guide — headings in the template's order, at most 8 rules each,
        the most agreed first — with how many answers agreed, as a hidden comment
"""

import math
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

ANSWERS = ROOT_DIR / "docs" / "thinking_guide" / "answers"
GUIDE = ROOT_DIR / "knowledge_base" / "reasoning" / "how_to_think.md"
HEADINGS = ["Understanding the question", "Working out a number", "Finding what's wrong", "Making a decision",
            "Planning a job", "Explaining clearly", "Checking an answer", "When unsure", "Weighing sources",
            "Learning something new", "Staying safe", "Writing code"]
MAX_RULES = 8
SAME = 0.34                  # word overlap at which two rules count as saying the same thing

_STOP = set("""a an the and or but if then than so to of in on at by for with from as is are be been was were it its
this that these those there their they them you your yours we our us i me my he she his her not no do does did
done can could should would will may might must each every any some all more most less least very one two first
before after when what which who how why where into out up down over about just only also too own same such
other others before between through while until because rather instead it's don't""".split())


# Words the AIs use for the same thing (each maps to one), so paraphrases match
_SAME_WORD = {}
for group in ("user person people someone reader", "write list note record jot mark",
              "danger hazard risk harm injury unsafe dangerous", "check verify test confirm validate",
              "source claim information info report", "step stage", "tool equipment gear",
              "material supply supplies resource resources part parts", "goal aim purpose need want",
              "guess assumption assume suppose", "unit units", "error mistake fault problem bug",
              "simple plain short clear", "warn warning caution", "answer reply response result",
              "stop abort halt quit", "help expert professional trained doctor", "fire burn flame",
              "poison toxic", "option choice alternative", "cost price expense", "time hours minutes",
              "small tiny little", "safe safety safer", "old outdated dated", "test trial try"):
    words = group.split()
    for w in words:
        _SAME_WORD[w] = words[0]
MIN_RULES = 4                # each heading gets at least this many (the most agreed first)
DUPLICATE = 0.3              # a kept rule this close to an earlier one is the same rule in other words


def _words(text: str) -> set:
    """A rule's meaning words — synonyms made one, cut to 5 letters ("measurement" ≈ "measure")."""
    out = set()
    for w in re.findall(r"[a-z]+", text.lower()):
        w = _SAME_WORD.get(w, w)
        if w not in _STOP and len(w) > 2:
            out.add(w[:5])
    return out


def similar(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    # Half overlap of all the words, half of the shorter rule's words — a rule
    # said in more words ("…something you know, like a bucket") still matches
    both = len(wa & wb)
    return (both / len(wa | wb) + both / min(len(wa), len(wb))) / 2


def _heading_of(line: str) -> str:
    """
    'Working out numbers' / '## 2. Working out a number' / a heading run together with its
    "In short:" (one AI did that) → 'Working out a number' ('' if it isn't one of ours).
    """
    text = re.sub(r"[*_`#]", "", line).strip()
    text = re.split(r"(?i)in short\s*[:—-]", text)[0]
    text = re.sub(r"^\s*\d+[.)]\s*", "", text).strip().rstrip(":").lower()
    if not text or len(text.split()) > 6:
        return ""
    best, score = "", 0.0
    for h in HEADINGS:
        s = SequenceMatcher(None, text, h.lower()).ratio()
        if s > score:
            best, score = h, s
    return best if score >= 0.75 else ""


def read_answer(text: str) -> dict:
    """
    Step 1: {heading: {"short": str, "rules": [str]}}. Takes the template's format and the
    ways AIs actually answer: plain headings, rules with or without numbers or bullets, a
    heading and its "In short:" on one line.
    """
    out, current = {}, None
    for line in text.splitlines():
        h = _heading_of(line)
        if h:
            current = out.setdefault(h, {"short": "", "rules": []})
            glued = re.search(r"(?i)in short\s*[:—-]\s*(.+)", line)
            if glued:
                current["short"] = re.sub(r"[*_`]", "", glued.group(1)).strip()
            continue
        if current is None:
            continue
        clean = re.sub(r"[*_`]", "", line).strip()
        if not clean or clean in ("{", "}"):
            continue
        m = re.match(r"(?i)^in short\s*[:—-]\s*(.+)", clean)
        if m:
            current["short"] = m.group(1).strip()
            continue
        rule = re.sub(r"^(?:\d+[.)]|[-•*])\s+", "", clean)
        if len(rule.split()) >= 3:
            current["rules"].append(rule)
    return out


def split_answers(text: str) -> dict:
    """
    One file with several AIs' answers, each as  Name  then  { … }  → {name: text}
    (the owner's AI_GUIDANCE.txt). Names are made file-safe ("Chat GPT" → "chatgpt").
    """
    out = {}
    for m in re.finditer(r"(?m)^\s*([^\n{}]{1,40}?)\s*\n\s*\{\s*\n(.*?)\n\s*\}", text, re.S):
        name = re.sub(r"[^a-z0-9]+", "", m.group(1).lower()) or f"ai{len(out) + 1}"
        out[name] = m.group(2)
    return out


def read_all(folder: Path = ANSWERS) -> dict:
    """{ai name: answer} for every .md in the folder."""
    return {p.stem: read_answer(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.md"))}


def _central(texts: list) -> str:
    """The text that agrees most with the others (the shortest if tied)."""
    if len(texts) == 1:
        return texts[0]
    return max(texts, key=lambda t: (sum(similar(t, o) for o in texts if o is not t), -len(t)))


def merge(answers: dict) -> dict:
    """Steps 2-4: {heading: {"short", "rules": [(rule, agreed, of)]}}"""
    n = len(answers)
    need = max(1, math.ceil(n / 2)) if n > 2 else 1
    out = {}
    for h in HEADINGS:
        rules = [(who, i, r) for who, a in answers.items() for i, r in enumerate(a.get(h, {}).get("rules", []))]
        if not rules:
            continue
        # Step 2: greedy groups — each rule joins the group it overlaps most (from another answer)
        groups = []
        order = sorted(rules, key=lambda x: -sum(similar(x[2], o[2]) for o in rules if o[0] != x[0]))
        for who, i, r in order:
            best, score = None, 0.0
            for g in groups:
                if any(w == who for w, _, _ in g):
                    continue                              # one rule per answer in a group
                s = max(similar(r, x[2]) for x in g)
                if s > score:
                    best, score = g, s
            if best is not None and score >= SAME:
                best.append((who, i, r))
            else:
                groups.append([(who, i, r)])
        # Step 3: every group scored — how many answers agree, then how central its wording is
        scored = []
        for g in groups:
            agreed = len({w for w, _, _ in g})
            place = sum(i for _, i, _ in g) / len(g)
            text = _central([r for _, _, r in g])
            centre = sum(similar(text, o[2]) for o in rules if o[0] not in {w for w, _, _ in g})
            scored.append((agreed, centre, place, text))
        scored.sort(key=lambda k: (-k[0], -k[1]))
        # the agreed ones; then, while a heading has fewer than MIN_RULES, the next best
        kept = []
        for agreed, centre, place, text in scored:
            if agreed < need and len(kept) >= MIN_RULES:
                continue
            if any(similar(text, k[3]) >= DUPLICATE for k in kept):
                continue                                  # the same rule in other words
            kept.append((agreed, centre, place, text))
            if len(kept) >= MAX_RULES:
                break
        kept = [(a, p, t) for a, c, p, t in kept]
        kept = sorted(kept, key=lambda k: (k[1] if n <= 2 else -k[0], k[1]))
        shorts = [a[h]["short"] for a in answers.values() if a.get(h, {}).get("short")]
        out[h] = {"short": _central(shorts) if shorts else "", "rules": [(r, a, n) for a, _, r in kept]}
    return out


def write(merged: dict, names: list, path: Path = GUIDE) -> str:
    """Step 5"""
    lines = ["# How to think",
             "",
             "The habits a strong assistant uses on hard questions, one heading for each kind of question.",
             f"<!-- Made by tools/merge_guides.py from {len(names)} answer(s): {', '.join(names)}. "
             "Rules at least half the answers agree on come first; each heading is filled to 4 with the next most agreed. The count is how many answers had it. Edit the answers, not this file. -->",
             ""]
    for h in HEADINGS:
        if h not in merged:
            continue
        m = merged[h]
        lines.append(f"## {h}")
        if m["short"]:
            lines.append(f"In short: {m['short']}")
        for i, (rule, agreed, of) in enumerate(m["rules"], 1):
            lines.append(f"{i}. {rule}" + (f" <!-- {agreed}/{of} -->" if of > 1 else ""))
        lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


def main(argv) -> int:
    if "--from" in argv[:-1]:
        # A file with several answers in it: each saved as its own answer file first
        src = Path(argv[argv.index("--from") + 1])
        parts = split_answers(src.read_text(encoding="utf-8", errors="replace"))
        if not parts:
            print(f"No answers found in {src} (each one: a name line, then {{ … }})")
            return 1
        ANSWERS.mkdir(parents=True, exist_ok=True)
        for name, body in parts.items():
            (ANSWERS / f"{name}.md").write_text(body.strip() + "\n", encoding="utf-8")
            print(f"  saved {name}.md")
    answers = read_all()
    if not answers:
        print(f"No answers yet — save each AI's reply in {ANSWERS} (see TEMPLATE.md there)")
        return 1
    for name, a in answers.items():
        missing = [h for h in HEADINGS if h not in a]
        rules = sum(len(x["rules"]) for x in a.values())
        print(f"  {name}: {len(a)} of {len(HEADINGS)} headings, {rules} rules"
              + (f" — missing: {', '.join(missing)}" if missing else ""))
    merged = merge(answers)
    kept = sum(len(m["rules"]) for m in merged.values())
    print(f"Kept {kept} rules under {len(merged)} headings from {len(answers)} answer(s)")
    if "--check" in argv:
        return 0
    write(merged, list(answers))
    print(f"Written: {GUIDE}")
    print("Then add it to the library: python tools/ingest.py --source reasoning")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
