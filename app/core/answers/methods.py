"""
How to think a question through — from the thinking guide (owner, 2026-12-10:
"write a study asset yourself for it to use, teach it to be as smart of an ai as
you"; then "a template … prompt as many ai's as i can … a central style sheet
based on the average of best answers").

knowledge_base/reasoning/how_to_think.md is made by tools/merge_guides.py from the
answers in docs/thinking_guide/answers/ (one per AI, the first one Claude's).
A small model can't be made cleverer, but it follows a short method well when it's
given the right one at the right moment:

Step 1: what kind of question this is, from its words (SHAPES) — a number to work
        out, something broken, a decision, a plan, a why, a claim to check,
        something to learn, code to write
Step 2: that heading's "In short" line and its first rules (~80 words) go with the
        question, under "How to answer" — only for those shapes: a chat, a fact
        or the books' own steps don't need one
Never in an emergency or a crisis (the first action comes first there).

No Qt here.
"""

import functools
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

GUIDE = Path(__file__).resolve().parent.parent.parent / "knowledge_base" / "reasoning" / "how_to_think.md"
RULES_GIVEN = 4

# Step 1: question words → the guide's heading (first match wins: the order matters)
SHAPES: List[Tuple[str, re.Pattern]] = [
    ("Finding what's wrong", re.compile(
        r"\b(?:won'?t|doesn'?t|does not|isn'?t|is not|can'?t|cannot|will not)\s+(?:\w+\s+)?(?:work|working|"
        r"start|charge|charging|turn on|light|run|boot|heat|cool|hold|catch|burn|go|move|spin|drain|flow|"
        r"connect|compile|print|open|close|stay|draw|pump|cut|seal|rise|grow)\b|"
        r"\b(?:never (?:stops|ends|works|starts|finishes)|not working|stopped working|broke down|faulty|keeps (?:\w+ing)|troubleshoot|"
        r"(?:an|this|the) error|my code (?:crashes|fails)|leak(?:s|ing))\b", re.I)),
    ("Working out a number", re.compile(
        r"\bhow (?:much|many|long|far|often|big|heavy|deep|high)\b|\b(?:calculate|work out|estimate|enough|"
        r"last(?:s)? us|per (?:day|person|week)|ratio|percent(?:age)?|how fast)\b", re.I)),
    ("Making a decision", re.compile(
        r"\b(?:should (?:i|we)|is it (?:better|worth|wise|a good idea)|which (?:one|is better|should)|"
        r"or should|worth it|good idea|better to|stay or|go or|best option|choose between|decide)\b", re.I)),
    ("Planning a job", re.compile(
        r"\b(?:plan|prepare for|get ready for|organi[sz]e|schedule|before winter|for the winter|set up a|"
        r"what do (?:i|we) need (?:to|for)|where do (?:i|we) start|first steps?)\b", re.I)),
    ("Weighing sources", re.compile(
        r"\b(?:is it true|is that true|is that right|i (?:heard|read)|someone (?:said|told)|they say|"
        r"myth|really work|does .{1,30} actually)\b", re.I)),
    ("Learning something new", re.compile(
        r"\b(?:learn|teach me|get better at|practi[cs]e|master|understand (?:how|the basics))\b", re.I)),
    ("Explaining clearly", re.compile(
        r"\b(?:why (?:is|are|do|does|did|can)|how (?:does|do) .{1,40} work|explain|what makes|what causes|"
        r"what'?s the difference)\b", re.I)),
]


@functools.lru_cache(maxsize=4)
def _parse(path: str, mtime: float) -> Dict[str, Tuple[str, List[str]]]:
    text = Path(path).read_text(encoding="utf-8")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)           # agreement counts are for people
    out, current = {}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1)
            out[current] = ("", [])
            continue
        if current is None:
            continue
        line = line.strip()
        short = re.match(r"(?i)^in short\s*:\s*(.+)", line)
        if short:
            out[current] = (short.group(1).strip(), out[current][1])
            continue
        rule = re.match(r"^\d+[.)]\s+(.+)", line)
        if rule:
            out[current][1].append(rule.group(1).strip())
    return out


def guide(path: Path = None) -> Dict[str, Tuple[str, List[str]]]:
    """{heading: (in short, [rules])} — {} when there's no guide yet."""
    path = Path(path or GUIDE)
    try:
        return _parse(str(path), path.stat().st_mtime)
    except OSError:
        return {}


def shape(question: str, intent: str = "") -> str:
    """Step 1: the guide's heading for this question ('' = none needed)."""
    if intent in ("emergency", "crisis"):
        return ""
    if intent == "code":
        return "Writing code"
    for heading, pattern in SHAPES:
        if pattern.search(question or ""):
            return heading
    return ""


def method_note(question: str, intent: str = "", path: Path = None) -> str:
    """Step 2: the method to follow for this question ('' = none)."""
    heading = shape(question, intent)
    if not heading:
        return ""
    found = guide(path).get(heading)
    if not found or not (found[0] or found[1]):
        return ""
    short, rules = found
    lines = [f"Think it through this way ({heading.lower()}), without naming these steps:"]
    if short:
        lines.append(short)
    lines += [f"- {r}" for r in rules[:RULES_GIVEN]]
    return "\n".join(lines)
