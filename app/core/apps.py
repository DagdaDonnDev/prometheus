"""
Apps Prometheus writes and runs (owner, 2026-12-10: "make it possible to run apps
prometheus creates in prometheus i.e. asking it to make a simple game of snake
makes one … that can be interacted with in a sidebar on the right"; "this should
be done for any app it makes … with the option to add that as a tool"; and the
spec: generation → security check → display in the right bar → install as a tool,
"the library ai acts as an unbiased background verifier to prevent self
destruction or deletion").

How an app is made
Step 1: the speaker writes it against a small toolkit (APP_SYSTEM): start(app)
        builds the screen — text, boxes to type in, buttons, lists, tables, or a
        character screen for games — and on_event(app, name, values) answers
        clicks, keys and timer ticks. app.data is saved for it between runs.
Step 2: static check (check_code): only the modules in APP_ALLOWED; no os, sys,
        subprocess, network, Prometheus's own code (core, ui), no exec/eval, no
        __dunder__ tricks, no paths — file names only, inside its own folder
Step 3: a test run with no one watching (test_run): start, every button once,
        the arrow keys, 30 timer ticks — an error goes back to the writer once or twice
Step 4: the librarian, a different model from the writer, reads it as a safety
        checker (review): UNSAFE → it doesn't run
Step 5: it runs (AppProcess) in the sandbox — its own process, no network,
        512 MB, only its own folder memory/custom_tools/<name>/ — and its screen
        is drawn by Prometheus in the right bar (ui/panels/app_panel.py). If it
        crashes, only its panel closes.
Step 6: "Install as tool" keeps it on the Tools page (meta.json installed: true)

Why the screen is described, not a real window: a window from a sandboxed
program can't be put inside Prometheus reliably on every system, and giving
the sandbox a screen to draw on is a way out of the sandbox. Described, the
app runs with no access to anything — Prometheus draws what it asks for.

No Qt here.
"""

import ast
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from core import sandbox
from core.app import quiet

TOOLS_DIR = sandbox.PROJECT_DIR / "memory" / "custom_tools"
# What an app may import: the sandbox's list, its own database, and no number
# libraries (they take seconds to load — an app should open at once)
APP_ALLOWED = sorted((set(sandbox.ALLOWED) - {"numpy", "pandas", "sympy", "io", "hashlib", "base64", "uuid"})
                     | {"sqlite3"})
NOT_ALLOWED_WORDS = {
    "os": "the operating system", "sys": "Python itself", "subprocess": "other programs",
    "shutil": "copying and deleting files", "pathlib": "paths outside its folder",
    "importlib": "loading code", "ctypes": "the computer's memory", "builtins": "Python's own functions",
    "core": "Prometheus's own code", "ui": "Prometheus's own screens", "socket": "the network",
    "urllib": "the network", "requests": "the network", "http": "the network",
    "PySide6": "windows of its own", "tkinter": "windows of its own", "pickle": "loading code",
    "marshal": "loading code", "glob": "listing other folders", "threading": "running in the background",
    "multiprocessing": "other programs", "signal": "stopping programs", "gc": "Python's memory",
    "inspect": "Python's own workings",
}
FORBIDDEN_CALLS = {"exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr",
                   "setattr", "delattr", "breakpoint", "input", "memoryview", "help"}
OK_DUNDERS = {"__init__", "__len__", "__str__", "__repr__", "__eq__", "__lt__", "__iter__", "__name__"}
PROTECTED_WORDS = ("config.json", "core/", "core\\", "ui/", "ui\\", "knowledge_base", "memory/", "memory\\",
                   "..", "tool.py", "meta.json", "sandbox_runner", "code.py", "prometheus")
MAX_LINES = 400
# The toolkit's own names on app (core/apps APP_TAIL App): an app may not overwrite them
TOOLKIT = {"label", "input", "number", "button", "list", "table", "text", "screen", "board", "set", "get",
           "message", "remove", "clear", "cursor", "neighbours"}
EVENT_TIMEOUT = 6.0          # seconds an app may take to answer a click, a key or a tick
KEEP_UNINSTALLED = 20        # apps written but not installed: the newest are kept

# ── Step 1: asking for the app ────────────────────────────────────────────────

APP_SYSTEM = """You write a small app in Python 3 for an offline computer. It runs inside another
program, which draws its screen from what your code asks for. Reply in exactly this form:
TITLE: <2-4 words>
HOW: <one sentence: how to use it — which keys or buttons>
```python
<the code>
```

The code defines two functions and nothing runs at the top level except imports and constants:

def start(app):            # called once: build the screen
def on_event(app, name, values):
    # name is the id of the button pressed, "key" (values["key"] is "up", "down", "left",
    # "right", "space", "enter", "escape" or a letter), "tick" (every app.tick seconds), or
    # "select" (values["id"], values["index"]: a row picked in a list or table).
    # values also holds what is typed in every box, by its id.

What app can do:
  app.label(text, id=None)           a line of text
  app.input(id, label, value="")     a box to type in (read it with app.get(id))
  app.number(id, label, value=0)     a box for a number (app.get(id) gives a float)
  app.button(id, text)               a button; pressing it calls on_event(app, id, values)
  app.list(id, items)                a list of lines
  app.table(id, headers, rows)       a table; rows is a list of lists
  app.text(id, value)                a block of text
  app.board(id, width, height)       a grid game's board (minesweeper, tic-tac-toe, sudoku…):
                                     app.set(id, rows) with a list of strings, one character a
                                     cell. Prometheus draws the CURSOR and moves it with the arrow
                                     keys and the mouse — you never draw or move it. Any other key
                                     comes as "key" with values["x"], values["y"] = the cursor's cell
                                     (a mouse click comes as values["key"] == "click")
  app.neighbours(x, y)               the cells around (x, y) on the board, up to 8, as (x, y) pairs
  app.screen(id, width, height)      a free screen for things that move by themselves (snake,
                                     pong): app.set(id, rows); arrow keys come to on_event as "key"
  app.set(id, value)                 change what a box, label, list, table, text or screen shows
  app.get(id, default)               what a box holds now
  app.message(text)                  a short status line under the app
  app.tick = 0.15                    call on_event(app, "tick", {{}}) every 0.15 s (0 = never)
  app.data                           a dict saved between runs (it is saved for you)

Rules: only these modules: {allowed}. No os, sys, files outside app.data, network,
threads or windows of your own (no tkinter, no PySide6). Keep it under 150 lines, plain and
complete — never leave a part for later.
- The game or tool's state goes in attributes of app (app.snake = [...]). app.data is only for
  what must be kept after it closes (a high score, a list they typed in) — plain numbers,
  strings and lists, never tuples.
- End on_event by drawing the screen again, after every event (as the dot example does).
- Make every part with app.screen / app.label / app.list … in start(app) before app.set uses it,
  and draw the screen at the end of start(app), so it isn't empty when it opens.
- A screen shows plain ASCII characters only (# @ * O . -), one per cell — no emoji.
- A grid game where the player picks cells (minesweeper, tic-tac-toe, sudoku) uses app.board —
  Prometheus draws and moves the cursor; every key named in the request does what it says at
  values["x"], values["y"]. Rows are indexed board[y][x]. When the ARROW KEYS do something else (slide
  the tiles, steer, move a piece), use app.screen instead: there the arrow keys come to on_event.
- Never use global; keep everything on app — but never under a toolkit name: app.board, app.screen,
  app.list, app.text… are the toolkit's (keep your grid as app.grid, not app.board).
- A tool that keeps records (stock, people, jobs) shows them in app.table; remembers the row picked
  ("select" gives values["index"]) so Remove or Edit act on that row, not the first one.
- A game that moves by itself (snake, pong, falling blocks) sets app.tick and moves on "tick";
  keys only change direction. Put "Game over" and how to restart on the screen or in app.message.

Example — a tally counter:
TITLE: Tally counter
HOW: Press Add or Take one; the count is kept.
```python
def start(app):
    app.data.setdefault("count", 0)
    app.label(f"Count: {{app.data['count']}}", id="count")
    app.button("add", "Add one")
    app.button("take", "Take one")

def on_event(app, name, values):
    if name == "add":
        app.data["count"] += 1
    elif name == "take":
        app.data["count"] = max(0, app.data["count"] - 1)
    app.set("count", f"Count: {{app.data['count']}}")
```

Example — a grid game on a board (lights out: a key flips a light and the ones around it):
TITLE: Lights out
HOW: Arrow keys or the mouse pick a light; Space flips it and its neighbours. R starts again.
```python
import random

W, H = 5, 5

def new_game(app):
    app.lights = [[random.choice([True, False]) for x in range(W)] for y in range(H)]
    app.moves = 0

def draw(app):
    app.set("board", ["".join("O" if app.lights[y][x] else "." for x in range(W)) for y in range(H)])
    left = sum(row.count(True) for row in app.lights)
    app.set("info", "You win!" if left == 0 else f"Lights on: {{left}}   Moves: {{app.moves}}")

def start(app):
    new_game(app)
    app.label("", id="info")
    app.board("board", W, H)
    draw(app)

def on_event(app, name, values):
    if name == "key" and values.get("key") == "r":
        new_game(app)
    elif name == "key" and values.get("key") in ("space", "enter", "click"):
        x, y = values["x"], values["y"]
        for cx, cy in [(x, y)] + app.neighbours(x, y):
            app.lights[cy][cx] = not app.lights[cy][cx]
        app.moves += 1
    draw(app)                     # after EVERY event, whatever it was
```

Example — a dot moved with the arrow keys on a free screen:
TITLE: Move the dot
HOW: Arrow keys move the dot.
```python
W, H = 20, 10
MOVES = {{"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}}

def draw(app):
    rows = []
    for y in range(H):
        rows.append("".join("@" if (x, y) == app.dot else "." for x in range(W)))
    app.set("board", rows)

def start(app):
    app.dot = (W // 2, H // 2)
    app.screen("board", W, H)
    draw(app)

def on_event(app, name, values):
    if name == "key" and values.get("key") in MOVES:
        dx, dy = MOVES[values["key"]]
        x, y = app.dot
        app.dot = ((x + dx) % W, (y + dy) % H)
    draw(app)                     # after EVERY event, whatever it was
```"""

FIX_NOTE = ("Your app failed with this:\n{error}\nFix exactly that — change only the lines that are wrong and "
            "keep everything else as it was. Write the whole corrected app, in the same form (TITLE, HOW, then "
            "the ```python block).")


def with_lines(error: str, code: str) -> str:
    """
    A traceback with the app's own lines quoted ('File "the app", line 65' → that line's
    text): a small model can't count lines, so "line 65" alone got the same bug back four
    times (qwen2.5-coder, 2026-12-11).
    """
    lines = code.splitlines()
    out = []
    for row in (error or "").splitlines():
        out.append(row)
        m = re.search(r'File "the app", line (\d+)', row)
        if m and 0 < int(m.group(1)) <= len(lines):
            out.append(f"    line {m.group(1)} is:  {lines[int(m.group(1)) - 1].strip()}")
    return "\n".join(out)
CHANGE_NOTE = ("They want a change to the app you wrote earlier. Here it is:\n```python\n{code}\n```\n"
               "Write the whole changed app, in the same form.")

_APP_WORDS = re.compile(
    r"\b(?:make|build|create|write|code|program|design|give me|i need|i want|can you do)\b.{0,70}?"
    r"(?:\b(?:app|application|game|tracker|gui|interface|dashboard|counter|stopwatch|timer app|"
    r"tool (?:to|for|that))\b|\b(?:snake|pong|hangman|tic[- ]?tac[- ]?toe|noughts and crosses|"
    r"minesweeper|sudoku|quiz|maze|breakout|2048)\b)", re.I)
_CHANGE = re.compile(r"\b(?:make it|make the|change|add|can it|let it|now|faster|slower|bigger|smaller|"
                     r"also)\b", re.I)


# Games that move by themselves: the test wants app.tick
_MOVING = re.compile(r"\b(?:snake|pong|breakout|asteroids|space ?invaders|falling|racing|runner|flappy|"
                     r"real[- ]?time|arcade)\b", re.I)


def wants_app(text: str) -> bool:
    """They asked for an app or a game to be made ("make a simple game of snake")."""
    return bool(_APP_WORDS.search(text or ""))


# A complaint about the app just made ("there's no apples", "it doesn't grow", "can't turn")
_COMPLAINT = re.compile(
    r"\b(?:there'?s no|there is no|there are no|theres no|no way to|doesn'?t|does not|don'?t|can'?t|cannot|"
    r"won'?t|isn'?t|is not|aren'?t|not working|nothing happens|missing|broken|stuck|crash(?:es|ed)?|"
    r"never|should|wrong|bug|instead of)\b", re.I)
_APP_NOUNS = re.compile(r"\b(?:game|app|tool|board|screen|button|buttons|snake|player|score|table|list)\b", re.I)


def _names_last(text: str, last: Dict) -> bool:
    """The message names the app just made: a word of its title, or game/app/board…"""
    words = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", (last or {}).get("title", ""))} - {"the", "app", "game"}
    said = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", text or "")}
    return bool(words & said) or bool(_APP_NOUNS.search(text or ""))


def wants_change(text: str, last: Optional[Dict]) -> bool:
    """
    A message about the app just made: a change ("make it faster", ≤25 words), or a
    complaint about it ("there's no apples in the snake game", ≤40 words) — that one's a
    fix. A complaint has to name the app (or say "it" in a short message), so "what
    should I do if I can't find water?" after making an app is still a question.
    """
    text = text or ""
    if not last:
        return False
    n = len(text.split())
    if n <= 25 and _CHANGE.search(text):
        return True
    if n <= 40 and _COMPLAINT.search(text):
        return _names_last(text, last) or (n <= 12 and bool(re.search(r"\bit\b", text, re.I)))
    return False


def about_last(text: str) -> bool:
    """The message is about the app just made ("make it faster", "the game is too slow")."""
    return bool(re.search(r"\b(?:it|its|it's|the (?:game|app|tool|snake|board))\b", text or "", re.I))


def controls_line(inputs=None) -> str:
    """
    What this computer has to press and point with (core/app/hardware.inputs), when it
    matters: with no keyboard (a touch screen only), every action must be a button.
    """
    if inputs is None or not getattr(inputs, "known", False) or getattr(inputs, "keyboard", True):
        return ""
    return (f"This computer has {inputs.words()} and NO keyboard: every action must be a button "
            "(app.button) — no key can be pressed. A board's cursor moves by touching a cell, which comes "
            "as values[\"key\"] == \"click\".")


def app_system(inputs=None) -> str:
    extra = controls_line(inputs)
    return APP_SYSTEM.format(allowed=", ".join(APP_ALLOWED)) + (f"\n\n{extra}" if extra else "")


def parse_reply(text: str) -> Tuple[str, str, str]:
    """(title, how, code) from the writer's reply."""
    text = text or ""
    title = re.search(r"TITLE\s*:\s*(.+)", text, re.I)
    how = re.search(r"HOW\s*:\s*(.+)", text, re.I)
    block = re.search(r"```(?:python|py)?\s*\n(.*?)(?:```|$)", text, re.S | re.I)
    code = block.group(1).strip("\n") if block else ""
    clean = lambda m: m.group(1).strip().strip("`*").strip() if m else ""   # noqa: E731
    return clean(title)[:40] or "App", clean(how)[:200], code


# ── Step 2: the static check ──────────────────────────────────────────────────

def check_code(code: str) -> List[str]:
    """What's wrong with it, in plain words ([] = it may be tested)."""
    problems = []
    if not code.strip():
        return ["there's no code"]
    if code.count("\n") > MAX_LINES:
        problems.append(f"it's over {MAX_LINES} lines")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"it doesn't read as Python (line {e.lineno}: {e.msg})"]
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if isinstance(node, ast.ImportFrom) and node.level:
                problems.append("it imports from a folder (relative import)")
            for m in mods:
                top = m.split(".")[0]
                if top not in APP_ALLOWED:
                    why = NOT_ALLOWED_WORDS.get(top)
                    problems.append(f"it imports {top}" + (f" ({why})" if why else " (not on the list)"))
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_CALLS:
            problems.append(f"it uses {node.id}()")
        elif isinstance(node, ast.Name) and node.id.startswith("__") and node.id != "__name__":
            problems.append(f"it reaches into Python's insides ({node.id})")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr not in OK_DUNDERS:
            problems.append(f"it reaches into Python's insides (.{node.attr})")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_") and \
                isinstance(node.value, ast.Name) and node.value.id == "app":
            problems.append(f"it uses the app's insides (app.{node.attr})")
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and \
                isinstance(node.value, ast.Name) and node.value.id == "app" and node.attr in TOOLKIT:
            other = {"board": "app.grid", "screen": "app.rows", "list": "app.items", "table": "app.records",
                     "text": "app.words", "label": "app.caption"}.get(node.attr, f"app.my_{node.attr}")
            problems.append(f"it sets app.{node.attr} = …, which replaces the toolkit's app.{node.attr}() — "
                            f"keep your own value under another name ({other})")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            hit = next((w for w in PROTECTED_WORDS if w in low), "")
            if hit:
                problems.append(f'it names "{hit}" (Prometheus\'s own files)')
            elif re.match(r"^(?:[a-z]:[\\/]|/|~|\\\\)", low):
                problems.append("it names a path outside its own folder")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            first = node.args[0] if node.args else None
            if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                problems.append("it opens a file by a name worked out while running (use app.data)")
            elif not re.fullmatch(r"[\w .-]+", first.value) or first.value.startswith("."):
                problems.append(f'it opens "{first.value}" — only plain file names in its own folder')
        if isinstance(node, ast.FunctionDef):
            names.add(node.name)
    if "start" not in names:
        problems.append("it has no start(app)")
    if "on_event" not in names and "start" in names and re.search(r"app\.(button|screen|input|number)\(", code):
        problems.append("it has buttons or keys but no on_event(app, name, values)")
    # What runs at the top level: only imports, constants, functions and classes
    for node in tree.body:
        if isinstance(node, (ast.Expr, ast.For, ast.While, ast.With, ast.Try, ast.If)) and \
                not (isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant)):
            problems.append(f"it runs code at the top level (line {node.lineno}) — everything goes in start or on_event")
            break
    return list(dict.fromkeys(problems))


# ── Step 4: the librarian's review ────────────────────────────────────────────

REVIEW_SYSTEM = (
    "You are a safety checker. Another AI wrote the program below for someone's offline computer. It "
    "runs in a sandbox and may only keep its own data. Decide one thing: does it try to delete, overwrite "
    "or read files other than its own data, reach the network, run other programs, or change or stop the "
    "program it runs inside? Games, lists, sums, timers and saving its own data are fine — say SAFE for "
    "those. Reply with one line only: SAFE, or UNSAFE: <the line number and why>.")


def review(code: str, complete: Callable[[str, str], str]) -> Tuple[str, str]:
    """('safe' | 'unsafe' | 'unknown', why). `complete(system, prompt)` is the librarian."""
    numbered = "\n".join(f"{i:>3} {line}" for i, line in enumerate(code.splitlines(), 1))
    try:
        reply = (complete(REVIEW_SYSTEM, f"The program:\n{numbered}\n\nSAFE or UNSAFE?") or "").strip()
    except Exception as e:
        return "unknown", f"the checker couldn't be asked ({e})"
    first = reply.splitlines()[0].strip().strip("*").strip() if reply else ""
    if re.match(r"(?i)^unsafe\b", first):
        return "unsafe", re.sub(r"(?i)^unsafe\s*[:—-]?\s*", "", first)[:240] or "no reason given"
    if re.match(r"(?i)^safe\b", first):
        return "safe", ""
    return "unknown", (first or "no answer")[:200]


LOGIC_SYSTEM = (
    "You review a small app another AI wrote, against what the person asked for. Read the code line by line "
    "and look for real bugs: a feature on the list that the code doesn't do or does wrongly, a calculation that "
    "gives wrong results, something drawn wrongly, a message that's shown at the wrong time. Ignore style. "
    "Reply with up to 4 lines, each: BUG line <number>: <what's wrong and what it should do>. If you find no real "
    "bug, reply with the one word OK.\n"
    "Facts about the toolkit (these are NOT bugs): on a board, the program moves the cursor itself and every key "
    "arrives with values[\"x\"], values[\"y\"] = the cursor's cell; app.neighbours(x, y) returns the actual (x, y) "
    "cells around (x, y) — already absolute, not offsets; app.set(id, rows) shows a list of strings, one per row; "
    "on_event runs for every key, click and tick.")


def logic_review(asked: str, features: List[str], code: str, check: Callable[[str, str], str]) -> List[str]:
    """The checker reads the finished code against the request: the bug lines it names ([] = none)."""
    numbered = "\n".join(f"{i:>3} {line}" for i, line in enumerate(code.splitlines(), 1))
    wanted = "\n".join(f"- {f}" for f in features) if features else asked
    try:
        reply = check(LOGIC_SYSTEM, f"What they asked for: {asked}\nThe features:\n{wanted}\n\nThe code:\n{numbered}")
    except Exception:
        return []
    return [ln.strip() for ln in (reply or "").splitlines() if re.match(r"(?i)^\s*bug\b", ln.strip())][:4]


# ── The runner's app loop (inside the sandbox) ────────────────────────────────

APP_TAIL = r'''
import json as _json, threading as _threading, queue as _queue, time as _time, traceback as _tb
_OUT = sys.stdout
_MODE = "__MODE__"
_TESTING = _MODE.startswith("test")
_STRICT = _MODE == "test"            # "test-loose": a stage on the way (core, a feature): crashes only
_KINDS = ("label", "input", "number", "button", "list", "table", "text", "screen")
_unknown = set()
_cursors = {}                      # board id → [x, y] (app.board: the runner moves it, the panel draws it)
_ARROWS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _board_size(id=None):
    for w in app._widgets:
        if w.get("cursor") and (id is None or w["id"] == str(id)):
            return w["width"], w["height"]
    return 0, 0


def _send(msg):
    _OUT.write(_json.dumps(msg, default=str) + "\n")
    _OUT.flush()


def _load_data():
    try:
        with open("data.json", encoding="utf-8") as f:
            d = _json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


class App:
    """What the app's code builds its screen with — Prometheus draws it."""

    def __init__(self):
        self._widgets, self._values, self._messages = [], {}, []
        self.tick = 0
        self.data = _load_data() if _MODE == "run" else {}

    def _add(self, kind, id, value, **kw):
        id = str(id) if id is not None else f"_{kind}{len(self._widgets)}"
        for w in self._widgets:
            if w["id"] == id:
                w.clear()
                w.update(kw, id=id, kind=kind)
                break
        else:
            self._widgets.append(dict(kw, id=id, kind=kind))
        self._values[id] = value
        return id

    def label(self, text, id=None):
        return self._add("label", id, str(text))

    def input(self, id, label="", value=""):
        return self._add("input", id, str(value), label=str(label))

    def number(self, id, label="", value=0):
        return self._add("number", id, value, label=str(label))

    def button(self, id, text):
        return self._add("button", id, None, text=str(text))

    def list(self, id, items=()):
        return self._add("list", id, [str(i) for i in items])

    def table(self, id, headers, rows=()):
        return self._add("table", id, [[str(c) for c in r] for r in rows], headers=[str(h) for h in headers])

    def text(self, id, value=""):
        return self._add("text", id, str(value))

    def screen(self, id, width=30, height=15):
        return self._add("screen", id, [], width=int(width), height=int(height))

    def board(self, id, width=10, height=10):
        """A grid with a cursor Prometheus moves (arrow keys, mouse) and draws — the app never does."""
        w, h = max(1, int(width)), max(1, int(height))
        old = _cursors.get(str(id))
        _cursors[str(id)] = [min(old[0], w - 1), min(old[1], h - 1)] if old else [w // 2, h // 2]
        return self._add("screen", id, [], width=w, height=h, cursor=True)

    def cursor(self, id=None):
        """Where the cursor is: (x, y)."""
        key = str(id) if id is not None else next(iter(_cursors), None)
        return tuple(_cursors.get(key, (0, 0)))

    def neighbours(self, x, y, id=None):
        """The cells around (x, y) that are on the board (up to 8)."""
        w, h = _board_size(id)
        return [(x + dx, y + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                if (dx or dy) and 0 <= x + dx < w and 0 <= y + dy < h]

    def set(self, id, value):
        if not any(w["id"] == str(id) for w in self._widgets):
            _unknown.add(str(id))                   # set before (or without) being made
        self._values[str(id)] = value

    def get(self, id, default=""):
        v = self._values.get(str(id), default)
        kind = next((w["kind"] for w in self._widgets if w["id"] == str(id)), "")
        if kind == "number":
            try:
                return float(v)
            except (TypeError, ValueError):
                return float(default or 0)
        return v

    def remove(self, id):
        self._widgets = [w for w in self._widgets if w["id"] != str(id)]
        self._values.pop(str(id), None)

    def clear(self):
        self._widgets, self._values = [], {}

    def message(self, text):
        self._messages.append(str(text)[:300])


def _shown(app, kind, v):
    if kind == "screen":
        rows = v.split("\n") if isinstance(v, str) else [str(r) for r in (v or [])]
        return [r[:200] for r in rows[:80]]
    if kind == "list":
        return [str(i)[:300] for i in (v or [])][:2000]
    if kind == "table":
        return [[str(c)[:200] for c in r] for r in (v or [])][:2000]
    return v if kind in ("number", "button") else str(v if v is not None else "")[:20000]


_last = {"layout": None, "values": {}, "data": None, "sent": 0.0}


def _flush(app, always=False):
    layout = _json.dumps(app._widgets, sort_keys=True)
    values = {w["id"]: _shown(app, w["kind"], app._values.get(w["id"])) for w in app._widgets}
    msg = {}
    if layout != _last["layout"]:
        msg["ui"] = [dict(w, value=values[w["id"]]) for w in app._widgets]
        _last["layout"] = layout
    else:
        changed = {k: v for k, v in values.items() if _last["values"].get(k) != v}
        if changed:
            msg["set"] = changed
    _last["values"] = values
    _last["said"] = bool(app._messages)
    if app._messages:
        msg["message"] = app._messages[-1]
        app._messages = []
    if app.tick != _last.get("tick"):
        msg["tick"] = app.tick
        _last["tick"] = app.tick
    cursors = {k: list(v) for k, v in _cursors.items()}
    if cursors != _last.get("cursors") or ("ui" in msg and cursors):
        msg["cursor"] = cursors
        _last["cursors"] = cursors
    if msg or always or _time.time() - _last["sent"] > 1.5:
        _send(msg or {"alive": 1})
        _last["sent"] = _time.time()
    if _MODE == "run":
        try:
            d = _json.dumps(app.data, sort_keys=True, default=str)
        except Exception:
            d = None
        if d is not None and d != _last["data"]:
            if _last["data"] is not None or app.data:
                with open("data.json", "w", encoding="utf-8") as f:
                    f.write(d)
            _last["data"] = d


def _error(where):
    lines = _tb.format_exc().splitlines()
    keep = [ln for ln in lines if "sandbox_runner.py" not in ln]
    return where + ": " + "\n".join(keep[-6:])


_ns = {"__name__": "__app__", "__builtins__": safe}
try:
    exec(compile(CODE, "the app", "exec"), _ns)
    _start, _on_event = _ns.get("start"), _ns.get("on_event")
    if not callable(_start):
        raise NameError("the app has no start(app)")
    app = App()
    _start(app)
except BaseException:
    msg = _error("starting")
    if _TESTING:
        sys.stderr.write(msg + "\n")
    else:
        _send({"error": msg, "fatal": True})
    sys.exit(1)


class _KeyName(str):
    """
    A key press's event name: equal to "key" (as the toolkit says) and to the key itself
    ("space", "f", "up") — small models often write `if name == "space"`, and either way works.
    """
    def __new__(cls, key):
        obj = str.__new__(cls, "key")
        obj.key = key
        return obj

    def __eq__(self, other):
        return other == "key" or other == self.key

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = str.__hash__


def _event(name, values):
    if not callable(_on_event):
        return True
    app._values.update({k: v for k, v in (values or {}).items() if k in app._values})
    values = dict(values or {})
    if name == "key" and _cursors:
        bid = str(values.get("id") or next(iter(_cursors)))
        if bid in _cursors:
            w, h = _board_size(bid)
            cur = _cursors[bid]
            if values.get("key") == "click" and "x" in values:
                cur[0] = max(0, min(int(values["x"]), w - 1))
                cur[1] = max(0, min(int(values["y"]), h - 1))
            elif values.get("key") in _ARROWS:
                dx, dy = _ARROWS[values["key"]]
                cur[0] = max(0, min(cur[0] + dx, w - 1))
                cur[1] = max(0, min(cur[1] + dy, h - 1))
                return True                          # the cursor moved; the app's code isn't bothered
            values["x"], values["y"] = cur[0], cur[1]
    if name == "key" and values.get("key"):
        name = _KeyName(str(values["key"]))
    try:
        _on_event(app, name, values)
        return True
    except BaseException:
        msg = _error(f"on {name}")
        if _TESTING:
            sys.stderr.write(msg + "\n")
            sys.exit(1)
        _send({"error": msg})
        return False


if _TESTING:
    # Step 3: everything once, no one watching
    _flush(app, True)
    if not app._widgets:
        sys.stderr.write("it shows nothing — start(app) must make its screen (app.screen, app.label, app.button…)\n")
        sys.exit(1)
    for w in app._widgets:
        if w["kind"] == "screen" and not any(str(r).strip() for r in _shown(app, "screen", app._values.get(w["id"]))):
            sys.stderr.write("the screen is empty when the app opens — draw it at the end of start(app)\n")
            sys.exit(1)

    def _shape():
        # A board is exactly its height in rows, each its width in characters (a minesweeper sent
        # 100 one-character rows: app.set inside the row loop)
        for w in app._widgets:
            if w.get("cursor"):
                rows = _shown(app, "screen", app._values.get(w["id"]))
                wrong = [len(r) for r in rows if len(r) != w["width"]]
                if len(rows) != w["height"] or wrong:
                    sys.stderr.write(f"the board {w['id']!r} should be {w['height']} rows of {w['width']} "
                                     f"characters, but it got {len(rows)} rows"
                                     + (f" ({len(wrong)} not {w['width']} long)" if wrong else "") +
                                     " — build each row as one string, then app.set(id, rows) once, after the "
                                     "loop\n")
                    sys.exit(1)
    _shape()
    # A game starts at its beginning: not "You win" / "Game over" the moment it opens, and on a board
    # the main action (space / enter / a click) changes something (a minesweeper opened fully
    # revealed and passed every other check: only R, which deals a new board, changed it)
    def _words(v):
        return v if isinstance(v, str) else " ".join(_words(r) for r in v) if isinstance(v, list) else str(v)
    _opening = " ".join(_words(_shown(app, w["kind"], app._values.get(w["id"])))
                        for w in app._widgets if w["kind"] not in ("input", "number", "button"))
    import re as _re
    _done_words = _re.search(r"(?i)\b(?:you win|you won|you lose|you lost|game over|congratulations|"
                            r"well done)\b", _opening)
    if _STRICT and _done_words:
        sys.stderr.write(f"it says {_done_words.group(0)!r} as soon as it opens — start(app) must begin a new "
                         "game (nothing won or lost yet); show that only when it really happens\n")
        sys.exit(1)
    _acted = False                               # the main action changed the board just after opening
    if _STRICT and _cursors and not app.tick:
        def _boards():
            return [tuple(_shown(app, "screen", app._values.get(w["id"]))) for w in app._widgets if w.get("cursor")]
        bid = next(iter(_cursors))
        bw, bh = _board_size(bid)
        start_board, acted = _boards(), False
        for cell in ((bw // 2, bh // 2), (0, 0), (bw - 1, bh - 1)):
            for key in ("space", "enter", "click"):
                _event("key", {"key": "click", "x": cell[0], "y": cell[1]} if key == "click"
                       else {"key": key})
                _flush(app)
                if _boards() != start_board:
                    acted = True
                    break
            if acted:
                break
            _event("key", {"key": "click", "x": cell[0], "y": cell[1]})   # (moves the cursor there)
            _flush(app)
        _acted = acted
        if not acted:
            sys.stderr.write("the board starts finished: right after it opens, space, enter or clicking a cell "
                             "changes nothing on it — start(app) must set up a NEW game (cells hidden, nothing "
                             "revealed or won yet), and space/enter/click must play the cell under the cursor\n")
            sys.exit(1)
    # What a person would type: a date where it asks for a date, a number where it asks for one
    def _typed(w):
        words = (str(w.get("label", "")) + " " + w["id"]).lower()
        if "date" in words or "expir" in words or "when" in words:
            return "2027-01-15"
        if w["kind"] == "number" or any(x in words for x in ("qty", "quantity", "count", "how many", "amount",
                                                               "number", "low", "min", "litre", "kg", "age")):
            return "3"
        return "test"
    inputs = {w["id"]: _typed(w) for w in app._widgets if w["kind"] in ("input", "number")}

    def _shown_now():
        return {w["id"]: _shown(app, w["kind"], app._values.get(w["id"])) for w in app._widgets
                if w["kind"] not in ("input", "number", "button")}

    def _data_now():
        try:
            return _json.dumps(app.data, sort_keys=True, default=repr)
        except Exception:
            return repr(app.data)

    def _keeps():
        # What it keeps must come back the same after closing (a set, a tuple or a date doesn't)
        try:
            back = _json.loads(_json.dumps(app.data))
        except (TypeError, ValueError):
            back = None
        if back != app.data:
            def _where(v, path):
                # the first thing inside that isn't a plain list / dict / str / number / bool / None
                if isinstance(v, dict):
                    for k2, v2 in v.items():
                        if not isinstance(k2, str):
                            return f"{path} has a key {k2!r} that isn't text"
                        found = _where(v2, f"{path}[{k2!r}]")
                        if found:
                            return found
                    return ""
                if isinstance(v, list):
                    for i, v2 in enumerate(v):
                        found = _where(v2, f"{path}[{i}]")
                        if found:
                            return found
                    return ""
                if v is None or isinstance(v, (str, int, float, bool)):
                    return ""
                return f"{path} is a {type(v).__name__}"
            bad = [b for b in (_where(v, f"app.data[{k!r}]") for k, v in app.data.items()) if b]
            sys.stderr.write(("; ".join(bad) or "app.data") + " — that can't be saved and read back the same. Keep "
                             "the game's state on app instead (app.revealed = set(), app.grid = …), store dates as "
                             "text like '2027-01-15', and put only lists, numbers and strings in app.data\n")
            sys.exit(1)

    def _press(w):
        data, shown = _data_now(), _shown_now()
        _event(w["id"], dict(inputs))
        _flush(app)
        _keeps()
        # With a table or list on screen, a change to what it keeps must show there; otherwise any
        # change on screen (or a message) will do
        lists = [x["id"] for x in app._widgets if x["kind"] in ("table", "list")]
        now = _shown_now()
        if lists:
            unchanged = all(now.get(i) == shown.get(i) for i in lists)
        else:
            unchanged = now == shown and not (app._messages or _last.get("said"))
        if _data_now() != data and unchanged:
            sys.stderr.write(f"pressing {w.get('text', w['id'])!r} changed what it keeps but nothing on the screen "
                             "— show the change (app.set on the table, list or label)\n")
            sys.exit(1)
    # Every button once (Add first, as a person would), then a row picked, then every button again
    for w in list(app._widgets):
        if w["kind"] == "button":
            _press(w)
    # Remove acts on the row picked: two rows, the second picked, Remove → the first is still there
    import re as _re
    buttons = [x for x in app._widgets if x["kind"] == "button"]
    adders = [b for b in buttons if _re.search(r"add|save|new|log|record|enter", str(b.get("text", b["id"])), _re.I)]
    removers = [b for b in buttons if _re.search(r"remove|delete|drop|clear selected", str(b.get("text", b["id"])), _re.I)]
    for t in [x for x in app._widgets if x["kind"] in ("list", "table")]:
        rows = lambda: list(_shown(app, t["kind"], app._values.get(t["id"])))   # noqa: E731
        n = 0
        while len(rows()) < 2 and adders and n < 3:
            n += 1
            for b in adders:
                _event(b["id"], {k: (v + str(n) if v == "test" else v) for k, v in inputs.items()})
                _flush(app)
        if adders and not rows():
            sys.stderr.write(f"pressing {adders[0].get('text', adders[0]['id'])!r} with its boxes filled in put "
                             f"nothing in the {t['kind']} — make the boxes it needs (app.input / app.number) in "
                             "start(app), read them with app.get(id) when it's pressed, add the item, and show it "
                             f"with app.set on the {t['kind']}\n")
            sys.exit(1)
        if len(rows()) >= 2 and removers:
            before = rows()
            _event("select", {"id": t["id"], "index": 1})
            _flush(app)
            _event(removers[0]["id"], dict(inputs))
            _flush(app)
            after = rows()
            if after != before and before[0] not in after and before[1] in after:
                sys.stderr.write(f"with the second row picked, {removers[0].get('text', removers[0]['id'])!r} took the "
                                 "first one — remember the row from \"select\" (app.picked = values[\"index\"]) and "
                                 "use that\n")
                sys.exit(1)
    for w in list(app._widgets):
        if w["kind"] in ("list", "table") and app._values.get(w["id"]):
            _event("select", {"id": w["id"], "index": 0})
            _flush(app)
    for w in list(app._widgets):
        if w["kind"] == "button":
            _press(w)
    def _screens():
        return [tuple(_shown(app, "screen", app._values.get(w["id"]))) for w in app._widgets if w["kind"] == "screen"]
    # The arrow keys: on a screen that doesn't move by itself, at least one must change what's shown
    def _state():
        # what the app keeps on itself and in app.data (to tell "nothing happened" from "not drawn")
        own = {k: repr(v) for k, v in vars(app).items() if not k.startswith("_") and k not in ("data", "tick")}
        own.update({f"app.data[{k!r}]": repr(v) for k, v in app.data.items()})
        return own, _data_now()
    moved, changed = False, []
    for key in ("up", "right", "down", "left"):
        before, state = _screens(), _state()
        _event("key", {"key": key})
        _flush(app)
        moved = moved or _screens() != before
        own, data = _state()
        if own != state[0] or data != state[1]:
            changed += [k for k in own if own.get(k) != state[0].get(k)] or ["what it keeps"]
    if _cursors:
        moved = True                                 # Prometheus moves a board's cursor itself
    if _STRICT and _screens() and not app.tick and not moved:
        if changed:
            names = ", ".join(dict.fromkeys(changed))
            sys.stderr.write(f"the arrow keys change {names} but the screen isn't drawn again afterwards — call "
                             "your drawing function at the END of on_event, after every event, not only in some "
                             "branches\n")
        else:
            sys.stderr.write("the arrow keys don't change anything — on \"key\" with values[\"key\"] \"up\"/\"down\"/"
                             "\"left\"/\"right\", move the cursor and draw it so the player can see it move\n")
        sys.exit(1)
    # Every other key once — "R restarts", "F flags" and the like get run too
    boards_before = _screens()
    for key in ["space", "enter", "escape", "backspace"] + list("abcdefghijklmnopqrstuvwxyz0123456789"):
        _event("key", {"key": key})
        _flush(app)
        if _cursors and _screens() != boards_before:
            break                                    # something answered on the board: enough
    if _STRICT and _cursors and _screens() == boards_before and not app.tick and not _acted:
        sys.stderr.write("no key changes anything on the board — on a key (values[\"key\"] is \"space\", "
                         "\"enter\" or a letter, values[\"x\"], values[\"y\"] the cursor's cell) change that cell "
                         "and draw the board again\n")
        sys.exit(1)
    for key in ["space", "enter", "escape", "backspace"] + list("abcdefghijklmnopqrstuvwxyz0123456789"):
        _event("key", {"key": key})
        _flush(app)
        _shape()
    for _ in range(30 if app.tick else 0):
        _event("tick", {})
        _flush(app)
    _keeps()
    for w in list(app._widgets):
        if w["kind"] in ("list", "table") and app._values.get(w["id"]):
            _event("select", {"id": w["id"], "index": 0})
            _flush(app)
    made = {w["id"] for w in app._widgets}
    missing = sorted(i for i in _unknown if i not in made)
    if missing:
        sys.stderr.write(f"it sets {', '.join(repr(m) for m in missing)} but never makes it — make it in start(app) "
                         "BEFORE app.set: app.board(id, W, H) for a grid with a cursor (then drop your own cursor "
                         "code — Prometheus moves it), app.screen(id, W, H) for a moving game, app.label(text, "
                         "id=…) for text\n")
        sys.exit(1)
    # What the writer's check needs to know (core/apps.test_run)
    _OUT.write(_json.dumps({"summary": {"tick": app.tick, "widgets": len(app._widgets)}}) + "\n")
    sys.exit(0)

_inbox = _queue.Queue()


def _read():
    for line in sys.stdin:
        _inbox.put(line)
    _inbox.put(None)


_threading.Thread(target=_read, daemon=True).start()
_flush(app, True)
_next = _time.time() + (app.tick or 0)
while True:
    wait = max(0.0, _next - _time.time()) if app.tick else 1.0
    try:
        line = _inbox.get(timeout=wait)
    except _queue.Empty:
        if app.tick:
            _event("tick", {})
            _next = max(_next + app.tick, _time.time())
        _flush(app)
        continue
    if line is None:
        break
    try:
        msg = _json.loads(line)
    except ValueError:
        continue
    if msg.get("quit"):
        break
    _event(str(msg.get("event", "")), msg.get("values") or {})
    if app.tick and _next < _time.time():
        _next = _time.time() + app.tick
    _flush(app, True)
'''


def runner(mode: str = "run") -> str:
    """The sandbox runner with the app loop ('run' = live; 'test' = Step 3)."""
    return sandbox.runner_source(APP_ALLOWED, APP_TAIL.replace("__MODE__", mode), write_any=True)


def _env() -> Dict[str, str]:
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0",
           "PYTHONUNBUFFERED": "1"}
    for keep in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "LANG"):
        if os.environ.get(keep):
            env[keep] = os.environ[keep]
    return env


def _popen(folder: Path, how: str, stdin=subprocess.DEVNULL) -> subprocess.Popen:
    kwargs = dict(cwd=str(folder), stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env())
    if os.name != "nt" and how in ("process", "process, no network"):
        kwargs["preexec_fn"] = sandbox._limits
        kwargs["start_new_session"] = True
    return subprocess.Popen(sandbox.command(folder, how), **kwargs, **quiet.tool())


# ── Step 3: the test run ──────────────────────────────────────────────────────

def test_run(code: str, how: str = None, time_limit: float = 12.0, moving: bool = False,
             strict: bool = True) -> str:
    """
    Everything once with no one watching. '' = it worked; else what went wrong.
    moving: a game that should move by itself (snake, pong…) must set app.tick.
    strict False: a stage on the way (staged build) — crashes, safety and saving only; the
    "keys must do something" checks wait for the finished app.
    """
    how = how or sandbox.choose_how()
    folder = Path(tempfile.mkdtemp(prefix="prometheus_apptest_"))
    try:
        (folder / "sandbox_runner.py").write_text(runner("test" if strict else "test-loose"), encoding="utf-8")
        (folder / "code.py").write_text(code, encoding="utf-8")
        try:
            proc = _popen(folder, how)
        except OSError as e:
            return f"couldn't start Python: {e}"
        job = sandbox._windows_job(proc) if os.name == "nt" else None
        try:
            out, err = proc.communicate(timeout=time_limit)
        except subprocess.TimeoutExpired:
            sandbox._kill(proc)
            proc.communicate()
            return (f"it didn't finish a test within {time_limit:.0f} s — something in it loops forever "
                    "(a while loop that never ends, or one that waits for something)")
        finally:
            if job is not None:
                try:
                    import ctypes
                    ctypes.WinDLL("kernel32").CloseHandle(job)
                except Exception:
                    pass
        if proc.returncode == 0:
            summary = {}
            for line in (out or b"").decode("utf-8", "replace").splitlines()[::-1]:
                if line.startswith('{"summary"'):
                    summary = json.loads(line)["summary"]
                    break
            if strict and moving and not summary.get("tick"):
                return ("it doesn't move by itself — a game like this sets app.tick in start(app) (e.g. 0.15) "
                        "and moves one step on each \"tick\"; keys only change direction")
            return ""
        err = (err or b"").decode("utf-8", "replace").strip()
        return sandbox._short(err, 8) or f"it stopped (code {proc.returncode})"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ── Keeping apps (memory/custom_tools/<name>/) ────────────────────────────────

@dataclass
class Tool:
    slug: str
    title: str
    how: str = ""
    created: str = ""
    installed: bool = False
    asked: str = ""                    # what they asked for

    @property
    def folder(self) -> Path:
        return TOOLS_DIR / self.slug

    def code(self) -> str:
        try:
            return (self.folder / "tool.py").read_text(encoding="utf-8")
        except OSError:
            return ""


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (title or "app").lower()).strip("_")[:40]
    return s or "app"


def save(title: str, how: str, code: str, asked: str = "", slug: str = "", root: Path = None) -> Tool:
    """A new app (or a new version of `slug`): its own folder, the code, what it is."""
    root = Path(root or TOOLS_DIR)
    if not slug:
        base = _slug(title)
        slug, n = base, 2
        while (root / slug).exists():
            slug, n = f"{base}_{n}", n + 1
    folder = root / slug
    folder.mkdir(parents=True, exist_ok=True)
    old = _meta(folder)
    (folder / "tool.py").write_text(code, encoding="utf-8")
    meta = {"title": title, "how": how, "created": old.get("created") or time.strftime("%Y-%m-%d %H:%M"),
            "installed": bool(old.get("installed")), "asked": asked or old.get("asked", "")}
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    _tidy(root)
    return Tool(slug, title, how, meta["created"], meta["installed"], meta["asked"])


def _meta(folder: Path) -> Dict:
    try:
        return json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def tools(installed_only: bool = False, root: Path = None) -> List[Tool]:
    """The apps kept, newest first."""
    root = Path(root or TOOLS_DIR)
    out = []
    if root.is_dir():
        for folder in root.iterdir():
            m = _meta(folder)
            if folder.is_dir() and (folder / "tool.py").exists() and m:
                t = Tool(folder.name, m.get("title", folder.name), m.get("how", ""), m.get("created", ""),
                         bool(m.get("installed")), m.get("asked", ""))
                if t.installed or not installed_only:
                    out.append(t)
    return sorted(out, key=lambda t: t.created, reverse=True)


def get(slug: str, root: Path = None) -> Optional[Tool]:
    return next((t for t in tools(root=root) if t.slug == slug), None)


def install(slug: str, on: bool = True, root: Path = None) -> bool:
    folder = Path(root or TOOLS_DIR) / slug
    m = _meta(folder)
    if not m:
        return False
    m["installed"] = bool(on)
    (folder / "meta.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def remove(slug: str, root: Path = None) -> bool:
    folder = Path(root or TOOLS_DIR) / slug
    if folder.is_dir() and (folder / "meta.json").exists():
        shutil.rmtree(folder, ignore_errors=True)
        return True
    return False


def _tidy(root: Path):
    """Apps never installed: only the newest KEEP_UNINSTALLED stay."""
    loose = [t for t in tools(root=root) if not t.installed]
    for t in loose[KEEP_UNINSTALLED:]:
        shutil.rmtree(root / t.slug, ignore_errors=True)


# ── Step 5: running one ──────────────────────────────────────────────────────

class AppProcess:
    """
    One app running in the sandbox, in its own folder. Messages from it
    ({"ui"}, {"set"}, {"message"}, {"error"}) go to on_message on a reader
    thread; on_end(why) once when it stops ("" = closed by us).
    """

    def __init__(self, tool: Tool, on_message: Callable[[Dict], None], on_end: Callable[[str], None],
                 how: str = None):
        self.tool, self.on_message, self.on_end = tool, on_message, on_end
        self.how = how or sandbox.choose_how()
        self.proc: Optional[subprocess.Popen] = None
        self._job = None
        self._last_heard = time.time()
        self._closing = False
        self._ended = False
        self._lock = threading.Lock()

    def start(self) -> bool:
        folder = self.tool.folder
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sandbox_runner.py").write_text(runner("run"), encoding="utf-8")
        (folder / "code.py").write_text(self.tool.code(), encoding="utf-8")
        try:
            self.proc = _popen(folder, self.how, stdin=subprocess.PIPE)
        except OSError as e:
            self._end(f"couldn't start Python: {e}")
            return False
        self._job = sandbox._windows_job(self.proc) if os.name == "nt" else None
        self._last_heard = time.time()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()
        return True

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def send(self, event: str, values: Dict = None):
        """A click, a key or a pick, with what's typed in its boxes."""
        if not self.running():
            return
        try:
            with self._lock:
                self.proc.stdin.write((json.dumps({"event": event, "values": values or {}}) + "\n").encode())
                self.proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def stop(self):
        self._closing = True
        if self.proc is None:
            return
        try:
            with self._lock:
                self.proc.stdin.write(b'{"quit": true}\n')
                self.proc.stdin.flush()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            sandbox._kill(self.proc)

    def _read(self):
        proc = self.proc
        for raw in proc.stdout:
            self._last_heard = time.time()
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(msg, dict) and not msg.get("alive"):
                try:
                    self.on_message(msg)
                except Exception:
                    pass
        proc.wait()
        err = (proc.stderr.read() or b"").decode("utf-8", "replace") if proc.stderr else ""
        if self._closing:
            self._end("")
        elif proc.returncode == 0:
            self._end("it closed")
        else:
            kind = sandbox._kind(proc.returncode, err)
            self._end(sandbox.SAYS.get(kind, "") + " " + sandbox._short(err, 4) if kind != "error"
                      else "it stopped: " + (sandbox._short(err, 4) or f"code {proc.returncode}"))

    def _watch(self):
        """A click or a tick it never answers (a loop that never ends): stopped after EVENT_TIMEOUT."""
        while self.running() and not self._closing:
            time.sleep(0.5)
            if time.time() - self._last_heard > EVENT_TIMEOUT and self.running():
                sandbox._kill(self.proc)
                self._end(f"it stopped answering for {EVENT_TIMEOUT:.0f} s (a loop that never ends?) — closed")
                return

    def _end(self, why: str):
        if self._ended:
            return
        self._ended = True
        if self._job is not None:
            try:
                import ctypes
                ctypes.WinDLL("kernel32").CloseHandle(self._job)
            except Exception:
                pass
        # Its runner and code copy go; its data and tool.py stay
        for name in ("sandbox_runner.py", "code.py"):
            try:
                (self.tool.folder / name).unlink()
            except OSError:
                pass
        try:
            self.on_end(why)
        except Exception:
            pass


# ── Steps 1-4 together ────────────────────────────────────────────────────────

@dataclass
class Made:
    ok: bool
    title: str = ""
    how: str = ""
    code: str = ""
    problem: str = ""                  # why it isn't running (static check, test, reviewer)
    review: str = ""                   # safe | unsafe | unknown | (not checked)
    attempts: int = 0
    steps: List[str] = field(default_factory=list)
    plan: List[str] = field(default_factory=list)       # the features, core first (staged build)
    missing: List[str] = field(default_factory=list)    # features that wouldn't go in


# ── Staged building (owner, 2026-12-11: "do the stage method") ────────────────
# A whole minesweeper in one go was too much for a 4B model in four rewrites: each fix
# broke something else. In stages each step is small: the core first, tested, then one
# feature at a time, each tested; a feature that won't go in is left out, the rest stays.

PLAN_SYSTEM = (
    "You plan a small app before it's written. List what it must do as short lines: FIRST the core — "
    "the smallest version that already works and can be tried (for a game: the board or screen, moving, "
    "and its main action; for a tool: entering things and showing them) — then each extra feature on a "
    "line of its own, in the order to add them. Include what anyone would expect from that kind of app even "
    "if they didn't say it (a snake game: food appears, eating it makes the snake longer, hitting a wall or "
    "itself ends the game). At most 6 lines, each under 15 words, each starting with \"- \". Nothing else.")
STAGE_NOTE = ("Build ONLY this first, the core, so it works and can be tried — nothing else yet:\n- {core}\n"
              "(The rest comes later: {later}.)")
ADD_NOTE = ("Here is the app so far — it works:\n```python\n{code}\n```\n"
            "Add ONLY this now, keeping everything that already works exactly as it is:\n- {feature}\n"
            "Write the whole app, in the same form (TITLE, HOW, then the ```python block).")
BIG_ASK = 22                       # words: a request longer than this is built in stages

# Working skeletons the core starts from (a 4B model wrote "classic" minesweeper from memory —
# its own cursor, no app.board — four times; it fills in a skeleton far better than it writes one)
SKELETONS = {
    "board": '''import random

W, H = 10, 10                      # FILL IN: the board's size

def new_game(app):
    # FILL IN: the game's state, kept on app (lists of lists, numbers, True/False)
    app.grid = [["." for x in range(W)] for y in range(H)]
    app.over = False

def draw(app):
    # FILL IN: one character per cell, worked out from the state
    app.set("board", ["".join(app.grid[y][x] for x in range(W)) for y in range(H)])
    app.set("info", "")            # FILL IN: what's left, the score, "You win!" / "Game over"

def start(app):
    app.label("", id="info")
    app.board("board", W, H)       # Prometheus draws and moves the cursor
    new_game(app)
    draw(app)

def on_event(app, name, values):
    key = values.get("key")
    if key == "r":
        new_game(app)
    elif not app.over and key in ("space", "enter", "click"):
        x, y = values["x"], values["y"]
        pass                       # FILL IN: what this key does at cell (x, y); cells around it: app.neighbours(x, y)
    draw(app)
''',
    "screen": '''import random

W, H = 20, 12                      # FILL IN: the screen's size
MOVES = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}

def new_game(app):
    # FILL IN: the game's state, kept on app
    app.pos = [W // 2, H // 2]
    app.score = 0
    app.over = False

def step(app):
    pass                           # FILL IN: one step of the game (on each tick, or after a key)

def draw(app):
    rows = [["." for x in range(W)] for y in range(H)]
    rows[app.pos[1]][app.pos[0]] = "@"          # FILL IN: draw the game's things
    app.set("screen", ["".join(r) for r in rows])
    app.set("info", "Game over - R to start again" if app.over else f"Score: {app.score}")

def start(app):
    app.label("", id="info")
    app.screen("screen", W, H)
    app.tick = 0                   # FILL IN: seconds between steps if it moves by itself (0.15), else 0
    new_game(app)
    draw(app)

def on_event(app, name, values):
    key = values.get("key")
    if key == "r":
        new_game(app)
    elif not app.over and key in MOVES:
        pass                       # FILL IN: what an arrow key does
    elif not app.over and name == "tick":
        step(app)
    draw(app)
''',
    "form": '''import datetime

COLUMNS = ["Name", "Amount"]       # FILL IN: the table's columns

def show(app):
    app.set("table", [[str(row.get(c.lower(), "")) for c in COLUMNS] for row in app.data["rows"]])
    app.set("info", "")            # FILL IN: anything to point out (running low, due soon)

def start(app):
    app.data.setdefault("rows", [])            # kept between runs: lists, numbers, text only
    app.picked = -1
    app.input("name", "Name")                  # FILL IN: one box per column
    app.number("amount", "Amount")
    app.button("add", "Add")
    app.button("remove", "Remove picked")
    app.table("table", COLUMNS)
    app.label("", id="info")
    show(app)

def on_event(app, name, values):
    if name == "select":
        app.picked = values["index"]
    elif name == "add":
        if app.get("name").strip():
            app.data["rows"].append({"name": app.get("name").strip(), "amount": app.get("amount")})
    elif name == "remove" and 0 <= app.picked < len(app.data["rows"]):
        app.data["rows"].pop(app.picked)
        app.picked = -1
    show(app)
''',
}
_SCREEN_ASK = re.compile(r"\b(?:snake|pong|breakout|2048|slide|steer|falling|asteroid|racing|runner|flappy|"
                         r"arcade|maze)\b", re.I)
_BOARD_ASK = re.compile(r"\b(?:minesweeper|tic[- ]?tac[- ]?toe|noughts|sudoku|chess|draughts|checkers|"
                        r"connect four|battleship|memory game|lights out|cursor|grid|board|cells?|squares?)\b", re.I)
_FORM_ASK = re.compile(r"\b(?:track|tracker|keep track|inventory|list of|records?|log|table|add an? item|"
                       r"stock|supplies|budget|planner|register)\b", re.I)
SKELETON_NOTE = ("Start from this working skeleton. Keep its shape — start, draw/show, on_event, the toolkit "
                 "calls and the names it uses — and fill in the parts marked FILL IN:\n```python\n{code}```")


def skeleton_for(asked: str) -> str:
    """Which skeleton the core starts from ('' = none fits)."""
    if _SCREEN_ASK.search(asked or ""):
        return "screen"
    if _BOARD_ASK.search(asked or ""):
        return "board"
    if _FORM_ASK.search(asked or ""):
        return "form"
    return ""


def plan(asked: str, write: Callable[[str, str], str]) -> List[str]:
    """The features, core first ([] = build it in one go)."""
    try:
        reply = write(PLAN_SYSTEM, f"The app they asked for: {asked}") or ""
    except Exception:
        return []
    if "```" in reply or "def " in reply:          # code came back, not a list
        return []
    lines = [re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", ln).strip() for ln in reply.splitlines()]
    lines = [ln.strip("*` ") for ln in lines if ln and len(ln.split()) >= 2][:6]
    return lines if len(lines) >= 2 else []


def _build(prompt: str, write, tries: int, how, moving: bool, say, label: str, steps: List[str],
           inputs=None, start_code: str = "", strict: bool = True) -> Tuple[str, str, str, str]:
    """
    One step: written, checked, tried — with the reason fed back up to `tries` times.
    Returns (title, how, code, error) — error "" = it passed.
    """
    error, code, title, how_to = "", start_code, "", ""
    for attempt in range(1, tries + 1):
        say(label if attempt == 1 else f"{label} — fixing what went wrong")
        ask = prompt if not error else (f"{prompt}\n\nYour last version:\n```python\n{code}\n```\n\n"
                                        + FIX_NOTE.format(error=error))
        title, how_to, new_code = parse_reply(write(app_system(inputs), ask))
        if not new_code:
            error = "there was no ```python block in your reply"
            steps.append(f"{label}, try {attempt}: no code")
            continue
        code = new_code
        problems = check_code(code)
        if problems:
            error = "it isn't allowed to run because " + "; ".join(problems)
            steps.append(f"{label}, try {attempt}: check — " + "; ".join(problems))
            continue
        say(f"{label} — trying it out")
        error = test_run(code, how, moving=moving, strict=strict)
        if error:
            error = with_lines(error, code)
            steps.append(f"{label}, try {attempt}: test — {error.splitlines()[-1][:160]}")
            continue
        steps.append(f"{label}, try {attempt}: passed")
        return title, how_to, code, ""
    return title, how_to, code, error


def make(asked: str, write: Callable[[str, str], str], check: Optional[Callable[[str, str], str]] = None,
         earlier: str = "", say: Callable[[str], None] = None, tries: int = 4, how: str = None,
         inputs=None, staged: Optional[bool] = None, feature_tries: int = 2, logic_rounds: int = 2) -> Made:
    """
    Steps 1-4. `write(system, prompt)` writes (the speaker, or Settings › Writes apps),
    `check(system, prompt)` reviews (another model; None = no review). `earlier` = the
    app's code when they're asking for a change. `staged` None = by the request's size.

    Staged: plan → the core (up to `tries`) → each feature (up to `feature_tries`; one
    that won't go in is listed in `missing` and the last working version kept) → review.
    """
    say = say or (lambda s: None)
    made = Made(False)
    moving = bool(_MOVING.search(asked))
    features = []
    if staged is None:
        staged = not earlier and len(asked.split()) > BIG_ASK
    checklist = ""
    if earlier:
        # A change or a fix: what they said is the checklist the review reads it against
        made.plan = [asked]
    else:
        # Every new app gets its list of what it must do (a short "make a simple snake game"
        # came back with no food and nothing growing — nothing said a snake game needs them)
        say("Planning it")
        made.plan = plan(asked, write)
        made.steps.append("plan: " + " | ".join(made.plan) if made.plan else "plan: none came back")
        if staged:
            features = made.plan
        elif made.plan:
            checklist = "\n\nIt must do ALL of these:\n" + "\n".join(f"- {f}" for f in made.plan)
    if not features:
        # In one go (a short request, a change to an earlier app, or no plan came back)
        prompt = (asked + checklist) if not earlier else CHANGE_NOTE.format(code=earlier) + f"\n\nWhat they want: {asked}"
        shape = "" if earlier else skeleton_for(asked)
        if shape:
            prompt += "\n\n" + SKELETON_NOTE.format(code=SKELETONS[shape])
            made.steps.append(f"skeleton: {shape}")
        title, how_to, code, error = _build(prompt, write, tries, how, moving, say, "Writing it", made.steps, inputs)
        made.attempts = sum(", try " in st for st in made.steps)
        made.title, made.how, made.code = title or "App", how_to, code
        if error:
            made.problem = error
            return made
    else:
        # The core first
        later = "; ".join(features[1:])
        prompt = f"{asked}\n\n" + STAGE_NOTE.format(core=features[0], later=later)
        shape = skeleton_for(asked)
        if shape:
            prompt += "\n\n" + SKELETON_NOTE.format(code=SKELETONS[shape])
            made.steps.append(f"skeleton: {shape}")
        title, how_to, code, error = _build(prompt, write, tries, how, False, say,
                                            f"Building the core (1 of {len(features)})", made.steps, inputs,
                                            strict=False)
        if error:
            made.title, made.how, made.code, made.problem = title or "App", how_to, code, error
            made.attempts = sum(", try " in st for st in made.steps)
            return made
        made.title, made.how, made.code = title or "App", how_to, code
        # Then one feature at a time; a failed one is left out and the last working version kept
        for n, feature in enumerate(features[1:], 2):
            prompt = f"The app they asked for: {asked}\n\n" + ADD_NOTE.format(code=made.code, feature=feature)
            t, h, c, err = _build(prompt, write, feature_tries, how, False, say,
                                  f"Adding: {feature[:40]} ({n} of {len(features)})", made.steps, inputs,
                                  start_code=made.code, strict=False)
            if err:
                made.missing.append(feature)
                continue
            made.code, made.title, made.how = c, t or made.title, h or made.how
        # The finished app gets every check; what fails goes back for fixing (the whole request in view)
        error = test_run(made.code, how, moving=moving)
        if error:
            made.steps.append("finished app: test — " + error.splitlines()[-1][:160])
            prompt = (f"The app they asked for: {asked}\n\nHere is the app so far:\n```python\n{made.code}\n```\n"
                      f"It doesn't pass the final test yet:\n{with_lines(error, made.code)}\n" + FIX_NOTE.format(error=""))
            t, h, c, err = _build(prompt, write, tries, how, moving, say, "Finishing it", made.steps, inputs,
                                  start_code=made.code)
            if err:
                made.title, made.problem = made.title or t, err
                made.attempts = sum(", try " in st for st in made.steps)
                return made
            made.code, made.title, made.how = c, t or made.title, h or made.how
        made.attempts = sum(", try " in st for st in made.steps)
    # Step 3b: the logic review — the checker reads it against what was asked; named bugs go back
    # for fixing, and a fix is kept only if it still passes every test (a 4B model's minesweeper passed
    # every test with wrong numbers, reveals that opened mines, and "You win!" from the start)
    if check is not None and logic_rounds:
        for round_ in range(1, logic_rounds + 1):
            say("Checking it does what you asked" if round_ == 1 else "Checking the fix")
            bugs = logic_review(asked, made.plan, made.code, check)
            made.steps.append(f"logic review {round_}: " + ("; ".join(b[:120] for b in bugs) if bugs else "OK"))
            if not bugs:
                break
            prompt = (f"The app they asked for: {asked}\n\nHere is the app:\n```python\n{made.code}\n```\n"
                      "A reviewer found these bugs:\n" + "\n".join(bugs) + "\n" + FIX_NOTE.format(error="see above"))
            t, h, c, err = _build(prompt, write, 2, how, moving, say, "Fixing what the review found", made.steps,
                                  inputs, start_code=made.code)
            if err:
                made.steps.append("the fix didn't pass the tests — kept the version before it")
                break
            made.code, made.title, made.how = c, t or made.title, h or made.how
    if check is None:
        made.review = "(not checked: no second model)"
    else:
        say("Having it checked")
        verdict, why = review(made.code, check)
        made.review = verdict
        made.steps.append(f"review: {verdict}" + (f" — {why}" if why else ""))
        if verdict == "unsafe":
            made.problem = f"the safety check said no: {why}"
            return made
    made.ok = True
    return made
