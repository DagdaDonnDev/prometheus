"""
How a reply's text is shown, and code in replies (owner, 2026-12-10, screenshot
"big error here": a snake script came back without ``` marks, was cut off half
way, and on "continue" every "# comment" line was drawn as a giant heading).

- fence_code(text): runs of lines that are plainly code, outside any ``` block,
  get wrapped in one (```python) — so "# comment" stays a comment
- demote_headings(text): "# Title" outside code shows as bold text, not a
  page-sized heading (small models put "#" in front of ordinary sentences)
- for_display(text): both, for the chat bubble (the saved reply is unchanged)
- ends_in_code(text): the reply stopped inside a program (an open ``` block,
  or code lines at its end) — "go on" then continues the program, not the chat
- writes_code(text): the message asks for a program to be written — the reply
  gets the room a program needs (core/ai/llm.py CODE_TOKENS)

No Qt here.
"""

import re

_FENCE = re.compile(r"^\s*```")
# A line that can only be code (Python, C-like, shell)
_CODE_LINE = re.compile(
    r"""^\s*(?:
        (?:import|from)\s+[\w.]+(?:\s+import\b.*)?$ |
        (?:def|class)\s+\w+\s*[\(:] |
        (?:for|while|if|elif|with)\b[^:]*:\s*(?:\#.*)?$ |
        (?:else|try|finally)\s*:\s*$ |
        except\b[^:]*:\s*$ |
        (?:return|break|continue|pass|raise|yield|global|nonlocal)\b(?:\s.*)?$ |
        print\s*\(.*$ |
        [A-Za-z_][\w.]*(?:\[[^\]]*\])*(?:\s*,\s*[A-Za-z_][\w.]*)*\s*(?:[+\-*/%]|//)?=\s*[^=\s].*$ |
        [A-Za-z_][\w.]*\s*\(.*\)\s*;?$ |
        \#include\s*[<"] |
        (?:int|void|char|float|double|long|unsigned|const|static|struct)\s+\**\w+.*[;{(]\s*$ |
        [{}]\s*;?$ |
        @\w+
    )""", re.X)
_KEYWORD = re.compile(r"^\s*(?:if|elif|for|while|def|class|with|return|try|except|else|import|from)\b")
_COMMENT = re.compile(r"^\s*#(?!#)\s*\S")       # "# Move snake" (a Python comment or a markdown heading)
_HEADING = re.compile(r"^(\s{0,3})(#{1,6})\s+(.+?)\s*#*\s*$")
_ASKS_CODE = re.compile(
    r"\b(?:write|make|create|give me|show me|build|code|program|generate|need)\b.{0,60}?"
    r"\b(?:script|program|code|function|class|game|app|snippet|module|tool)\b|"
    r"\b(?:in|using|with)\s+(?:python|c\+\+|c#|c|javascript|js|rust|go|java|bash|lua)\b|"
    r"\bpython (?:script|program|code|function)\b", re.I)


def _is_code(line: str, before_code: bool) -> bool:
    if not line.strip():
        return False
    if _CODE_LINE.match(line):
        return True
    if _COMMENT.match(line) and before_code:
        return True
    # Inside code already: an indented body, or a statement cut off mid-way ("if new_head == FOOD")
    return before_code and (line.startswith(("    ", "\t")) or bool(_KEYWORD.match(line)))


def _blocks(lines):
    """Yields (inside a ``` block?, line) — fences themselves count as inside."""
    inside = False
    for line in lines:
        if _FENCE.match(line):
            yield True, line
            inside = not inside
            continue
        yield inside, line


def fence_code(text: str) -> str:
    """Wrap unfenced runs of code (2+ code lines, blank lines inside allowed) in ```python."""
    lines = (text or "").split("\n")
    out, run = [], []

    def flush():
        # A run: trim blank lines at its ends, fence it if it has 2+ code lines
        while run and not run[-1].strip():
            out_tail.append(run.pop())
        codeish = sum(1 for ln in run if ln.strip())
        if codeish >= 2:
            out.append("```python")
            out.extend(run)
            out.append("```")
        else:
            out.extend(run)
        out.extend(reversed(out_tail))
        run.clear()
        out_tail.clear()
    out_tail = []
    inside = False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            flush()
            out.append(line)
            inside = not inside
            continue
        if inside:
            out.append(line)
            continue
        in_run = bool(run)
        if _is_code(line, in_run) or (in_run and not line.strip()):
            if not in_run and _COMMENT.match(line) and not _CODE_LINE.match(line):
                # "# Set up the grid" starts a run only if code follows it
                nxt = next((ln for ln in lines[i + 1:] if ln.strip()), "")
                if not _CODE_LINE.match(nxt):
                    out.append(line)
                    continue
            run.append(line)
            continue
        flush()
        out.append(line)
    flush()
    return "\n".join(out)


def demote_headings(text: str) -> str:
    """'# Title' / '## Title' outside code → '**Title**' (a heading's size was too big for a chat)."""
    out = []
    for inside, line in _blocks((text or "").split("\n")):
        m = None if inside else _HEADING.match(line)
        out.append(f"{m.group(1)}**{m.group(3)}**" if m else line)
    return "\n".join(out)


def for_display(text: str) -> str:
    """A reply as the chat bubble draws it."""
    return demote_headings(fence_code(text))


def ends_in_code(text: str) -> bool:
    """The reply stopped inside a program: an open ``` block, or code on its last lines."""
    lines = (text or "").rstrip().split("\n")
    if sum(1 for ln in lines if _FENCE.match(ln)) % 2:
        return True
    tail = [ln for ln in lines if ln.strip()][-3:]
    if not tail or _FENCE.match(tail[-1]):
        return False
    return sum(1 for ln in tail if _is_code(ln, True)) >= 2


def last_code_lines(text: str, n: int = 4) -> str:
    """The program's last few lines (for "go on": where to pick up)."""
    lines = [ln for ln in (text or "").rstrip().split("\n") if ln.strip() and not _FENCE.match(ln)]
    return "\n".join(lines[-n:])


def writes_code(text: str) -> bool:
    return bool(_ASKS_CODE.search(text or ""))


# ── A reply shouted from start to finish ─────────────────────────────────────
#
# Owner, 2026-12-11 (a screenshot of Cave Johnson writing everything in capitals):
# a small model told "CAPITALS on the big words" capitalises whole replies. Short
# shouts keep them ("SCIENCE!", "GET MAD!", "ALRIGHT, LISTEN UP!"); everything else
# goes back to normal sentence case. Abbreviations (GPS, CPR) stay as they are.

SHOUT_WORDS = 3          # a sentence this short ending in "!" stays in capitals


def _mostly_caps(text: str, min_words: int = 6) -> bool:
    words = re.findall(r"[A-Za-z]{2,}", text)
    return len(words) >= min_words and sum(1 for w in words if w.isupper()) / len(words) > 0.5


def tame_caps(text: str, min_words: int = 6) -> str:
    """Normal case for a reply mostly in capitals, short shouts kept (see above).
    min_words: how long it must be to count (the voice passes 1 — it gets a sentence at a time)."""
    if not text or not _mostly_caps(text, min_words):
        return text
    from core.voice.polish import SPELLED
    out = []
    # sentences with what ends them, line breaks kept
    for part in re.split(r"((?<=[.!?])\s+|\n)", text):
        if not part or part.isspace() or part == "\n":
            out.append(part)
            continue
        words = re.findall(r"[A-Za-z']+", part)
        if part.rstrip().endswith("!") and len(words) <= SHOUT_WORDS:
            out.append(part)                       # a short shout: keep it
            continue
        lowered = re.sub(r"[A-Za-z']+", lambda m: m.group(0) if m.group(0).upper() in SPELLED
                         else m.group(0).lower(), part)
        # a capital again at the start, and for "I"
        lowered = re.sub(r"^(\W*)([a-z])", lambda m: m.group(1) + m.group(2).upper(), lowered)
        lowered = re.sub(r"\bi\b", "I", lowered)
        out.append(lowered)
    return "".join(out)
