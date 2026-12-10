"""
How the code Prometheus writes should look (owner, 2026-12-09: "write code in
certain different style types, well known ones like c style procedural").

Each style is a short set of rules plus a tiny example of the SAME job (the
average of some readings, skipping the missing ones) — small models copy an
example far better than they follow a description, and seeing one job done
eight ways makes the difference between the styles plain.

    STYLES[key]        name, label (Settings), rules, example
    instructions(key)  the lines added to the code writer's prompt
    from_message(text) a style asked for in the message ("do it functional
                       style", "use OOP") — that one answer only; None if none
    check(code, key)   what in a program breaks the style's rules (read from the
                       code itself with Python's ast — no model). The code
                       writer gets one try to fix it (ui/workers.CodeWriter).

The default is C-style procedural (owner: "default to c style procedural").
No Qt here.
"""

import ast
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class Style:
    key: str
    name: str                      # said in the code card and the study notes
    label: str                     # Settings › Model › Code it writes
    rules: List[str] = field(default_factory=list)
    example: str = ""

    def line(self) -> str:
        """One line: the name and its rules (study notes, the code writer)."""
        return f"{self.name}: " + "; ".join(r.rstrip(".") for r in self.rules)


STYLES: Dict[str, Style] = {}


def _add(style: Style):
    STYLES[style.key] = style


_add(Style("procedural", "C-style procedural", "C-style procedural (plain functions and loops)", [
    "plain functions and explicit for/while loops — no classes",
    "variables set at the top of each function, one job per function",
    "early returns for the odd cases",
    "a short step comment before each part",
], '''def average(readings):
    # Step 1: add up the readings that are there
    total = 0.0
    count = 0
    for r in readings:
        if r is None:
            continue
        total += r
        count += 1
    # Step 2: nothing to average
    if count == 0:
        return None
    return total / count'''))

_add(Style("functional", "Functional", "Functional (pure functions, no changing data)", [
    "pure functions: the same input always gives the same output, nothing outside is changed",
    "never change a list or variable once made — build new ones (comprehensions, map, filter, sum)",
    "no while loops, no global, no .append",
    "small functions combined together",
], '''def present(readings):
    return [r for r in readings if r is not None]

def average(readings):
    values = present(readings)
    return sum(values) / len(values) if values else None'''))

_add(Style("object_oriented", "Object-oriented", "Object-oriented (classes that own their data)", [
    "model the things in the problem as classes",
    "each class keeps its own data and has the methods that work on it",
    "the main code makes objects and asks them for answers",
], '''class Readings:
    def __init__(self, values):
        self.values = [v for v in values if v is not None]

    def average(self):
        if not self.values:
            return None
        return sum(self.values) / len(self.values)

print(Readings([3.0, None, 5.0]).average())'''))

_add(Style("data_oriented", "Data-oriented", "Data-oriented (whole arrays at once)", [
    "keep data in plain arrays or tables (numpy / pandas when there's a lot), not one object per item",
    "work on the whole array at once instead of item by item",
    "separate the data from the steps that transform it",
], '''import numpy as np

readings = np.array([3.0, np.nan, 5.0])
valid = ~np.isnan(readings)
average = readings[valid].mean() if valid.any() else None'''))

_add(Style("pythonic", "Idiomatic Python", "Idiomatic Python (built-ins, comprehensions)", [
    "use Python's own tools: comprehensions, sum/min/max/sorted, enumerate, zip, f-strings",
    "never loop with range(len(...)) — loop over the items",
    "short and clear over clever",
], '''from statistics import fmean

def average(readings):
    values = [r for r in readings if r is not None]
    return fmean(values) if values else None'''))

_add(Style("defensive", "Defensive (safety-critical)", "Defensive (NASA-style safety rules)", [
    "check every input before using it (assert or raise with a plain message)",
    "every loop has a fixed upper limit — no while True, no recursion",
    "check every result that could fail; small functions",
    "no clever tricks: simple control flow only",
], '''MAX_READINGS = 10000

def average(readings):
    assert isinstance(readings, list), "readings must be a list"
    assert len(readings) <= MAX_READINGS, "too many readings"
    total, count = 0.0, 0
    for r in readings[:MAX_READINGS]:
        if r is None:
            continue
        assert isinstance(r, (int, float)), f"bad reading: {r!r}"
        total += r
        count += 1
    if count == 0:
        return None
    return total / count'''))

_add(Style("literate", "Teaching (every step explained)", "Teaching (every step explained)", [
    "written to be read and learned from: a comment before every step saying what and WHY",
    "long, plain names (total_rainfall, not tr)",
    "no shortcuts a beginner wouldn't follow",
], '''def average(readings):
    # We skip missing readings (None): a gap isn't a zero, and counting it
    # as zero would pull the average down.
    usable_readings = [reading for reading in readings if reading is not None]

    # With nothing usable there is no average to give — say so with None.
    if len(usable_readings) == 0:
        return None

    # The average is the total divided by how many readings made it.
    return sum(usable_readings) / len(usable_readings)'''))

_add(Style("any", "Whatever suits", "Whatever suits the problem", [
    "whatever suits the problem best, kept short and readable",
], ""))

DEFAULT = "procedural"


def get(key: Optional[str]) -> Style:
    return STYLES.get(key or DEFAULT) or STYLES[DEFAULT]


def instructions(key: Optional[str]) -> str:
    """What the code writer is told about the style (rules, then the example)."""
    style = get(key)
    text = f"Write it in this style — {style.name}:\n" + "\n".join(f"- {r}" for r in style.rules)
    if style.example:
        text += f"\nFor example (a different job, same style):\n```python\n{style.example}\n```"
    return text


# ── Asked for in the message ─────────────────────────────────────────────────
# Only clear asks count: "functional" alone could mean "working" ("is my radio
# functional"), so it needs "style", "programming", "way" or "approach" with it.
_ASKS = [
    ("object_oriented", r"\b(oop|object[- ]oriented|with classes|using classes|class[- ]based)\b"),
    ("data_oriented", r"\b(data[- ]oriented|vectori[sz]ed|with numpy arrays)\b"),
    ("functional", r"\b(functional(ly)?\s+(style|programming|way|approach)|in a functional (style|way)|"
                   r"pure functions)\b"),
    ("pythonic", r"\b(pythonic|idiomatic python|idiomatic)\b"),
    ("defensive", r"\b(defensive(ly)?(\s+(style|code|coding|programming))?|safety[- ]critical|nasa|"
                  r"power of (ten|10))\b"),
    ("literate", r"\b(literate|teaching style|explain (each|every) (step|line)|heavily commented|"
                 r"comment (each|every) (step|line))\b"),
    ("procedural", r"\b(procedural|c[- ]style|like (in )?c\b|the c way)"),
]


def from_message(text: str) -> Optional[str]:
    low = (text or "").lower()
    for key, pattern in _ASKS:
        if re.search(pattern, low):
            return key
    return None


# ── Does the program follow it? ───────────────────────────────────────────────

def _functions(tree) -> List[ast.FunctionDef]:
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _classes_with_methods(tree) -> List[ast.ClassDef]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
            and any(isinstance(b, ast.FunctionDef) for b in n.body)]


def _calls_itself(fn: ast.FunctionDef) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == fn.name
               for n in ast.walk(fn))


def check(code: str, key: Optional[str]) -> List[str]:
    """
    What breaks the style's rules, in plain words ([] = it follows them, or
    it can't be read — the sandbox reports syntax errors itself).
    Each style is checked only on what can be told from the code for sure.
    """
    key = key or DEFAULT
    try:
        tree = ast.parse(code or "")
    except SyntaxError:
        return []
    found: List[str] = []
    nodes = list(ast.walk(tree))
    defs = _functions(tree)
    imports = {a.name.split(".")[0] for n in nodes if isinstance(n, ast.Import) for a in n.names} | \
              {(n.module or "").split(".")[0] for n in nodes if isinstance(n, ast.ImportFrom)}
    # Each style must SHOW in the code, not just not be broken: a flat
    # five-line script passed every check before (measured with qwen3:4b —
    # its "functional" and "defensive" sums were the same program)
    if key == "procedural":
        if _classes_with_methods(tree):
            found.append("it defines a class with methods — use plain functions")
        if not defs:
            found.append("there are no functions — put the work in a function and call it")
    elif key == "functional":
        if not defs and not any(isinstance(n, ast.Lambda) for n in nodes):
            found.append("there are no functions — build it from small pure functions")
        if any(isinstance(n, ast.While) for n in nodes):
            found.append("it uses a while loop")
        if any(isinstance(n, (ast.Global, ast.Nonlocal)) for n in nodes):
            found.append("it changes a global variable")
        if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr in ("append", "extend", "insert", "pop", "remove", "clear", "update")
               for n in nodes):
            found.append("it changes a list or dict in place (.append and the like)")
        if any(isinstance(n, ast.AugAssign) for n in nodes):
            found.append("it changes a variable with += and the like")
    elif key == "object_oriented":
        if not _classes_with_methods(tree):
            found.append("there's no class — model the problem as a class with methods")
    elif key == "data_oriented":
        if not imports & {"numpy", "pandas"}:
            found.append("it doesn't use arrays — hold the data in numpy (or pandas) and work on it whole")
        if any(isinstance(n, ast.ClassDef) and any(isinstance(b, ast.FunctionDef) and b.name == "__init__"
                                                     for b in n.body) for n in nodes):
            found.append("it makes one object per item — keep the data in arrays")
    elif key == "pythonic":
        for n in nodes:
            if isinstance(n, ast.For) and isinstance(n.iter, ast.Call) and getattr(n.iter.func, "id", "") == "range" \
                    and n.iter.args and isinstance(n.iter.args[-1], ast.Call) \
                    and getattr(n.iter.args[-1].func, "id", "") == "len":
                found.append("it loops with range(len(...)) — loop over the items")
                break
    elif key == "defensive":
        for n in nodes:
            if isinstance(n, ast.While) and isinstance(n.test, ast.Constant) and n.test.value:
                found.append("it has an endless while True loop")
                break
        if any(_calls_itself(fn) for fn in _functions(tree)):
            found.append("a function calls itself (recursion)")
        if not any(isinstance(n, (ast.Assert, ast.Raise)) for n in nodes):
            found.append("its inputs are never checked (assert or raise)")
        if not defs:
            found.append("there are no functions — small functions, each checking what it's given")
    elif key == "literate":
        lines = [l for l in (code or "").splitlines() if l.strip()]
        comments = sum(1 for l in lines if l.strip().startswith("#"))
        if lines and comments * 4 < len(lines) - comments:
            found.append("too few comments — explain each step and why")
    return found


FIX_NOTE = ("Your program isn't in the {name} style: {problems}. Write it again in that style, "
            "in the same form (REASONING line, then the ```python block).")
