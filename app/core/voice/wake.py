"""
Hands-free: is someone talking TO the assistant? (owner, 2026-12-10: "hands free
voice but its not just prometheus its whatever its name is currently set to")

    addressed("Data, how do I purify water?", "Data")  → "how do I purify water?"
    addressed("hey data", "Data")                       → ""   (just the name: ask "Yes?")
    addressed("I named it Data because…", "Data")       → None (talking ABOUT it)

The name counts when it comes first (after "hey", "okay", "hi"…), or last in a
question ("what's the time, Data?"). Whisper often spells an unusual name its
own way ("Prometheus" → "Promethius", "Prome theus"), so a close match counts
too — single words, and two words run together.

stop_words(): "stop", "quiet", "shush"… — while it's talking, those are the only
things that act (its own voice saying its name mustn't set it off).
No Qt, no audio here.
"""

import difflib
import re
from typing import List, Optional

_LEAD = {"hey", "hi", "hello", "ok", "okay", "oi", "yo", "right", "so", "um", "uh", "er", "excuse", "me",
         "please", "and", "now"}
_QUESTION = {"what", "whats", "where", "when", "who", "why", "how", "can", "could", "would", "is", "are",
             "do", "does", "did", "should", "will", "tell", "show", "give", "find"}
_STOP = {"stop", "quiet", "shush", "shut", "enough", "hush", "cancel", "silence", "pause"}
CLOSE = 0.75


def _plain(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def _like(word: str, name: str) -> bool:
    """One heard word against one name word: the same, or close (for names of 4+ letters)."""
    if not word or not name:
        return False
    if word == name:
        return True
    if len(name) < 4 or abs(len(word) - len(name)) > 3:
        return False
    return difflib.SequenceMatcher(None, word, name).ratio() >= CLOSE


def _match_at(words: List[str], i: int, name: List[str]) -> int:
    """How many heard words from i make the name (0 = not there). Two heard words
    run together count for one name word ("prome theus")."""
    j = i
    for part in name:
        if j < len(words) and _like(words[j], part):
            j += 1
        elif j + 1 < len(words) and _like(words[j] + words[j + 1], part):
            j += 2
        else:
            return 0
    return j - i


def addressed(text: str, name: str) -> Optional[str]:
    """What they asked the assistant ("" = just its name), or None if they weren't talking to it."""
    tokens = (text or "").split()
    words = [_plain(t) for t in tokens]
    name_words = [_plain(w) for w in (name or "").split() if _plain(w)]
    if not name_words or not any(words):
        return None
    # Step 1: the name first — after a "hey", "okay"… (looked for in the first few words)
    for i in range(min(4, len(words))):
        n = _match_at(words, i, name_words)
        if n and all(w in _LEAD or not w for w in words[:i]):
            rest = " ".join(tokens[i + n:]).lstrip(",.:;!?— -")
            return rest.strip()
        if words[i] and words[i] not in _LEAD:
            break
    # Step 2: the name last, in a question ("what's the time, Data?")
    for n in range(len(name_words), len(name_words) * 2 + 1):
        start = len(words) - n
        if start <= 0:
            continue
        if _match_at(words, start, name_words) == n:
            before = " ".join(tokens[:start]).rstrip(" ,")
            first = _plain(tokens[0]) if tokens else ""
            if (text or "").rstrip().endswith("?") or first in _QUESTION:
                return before.strip()
    return None


def is_stop(command: str) -> bool:
    """"stop", "be quiet", "that's enough" — cut the voice."""
    words = {_plain(w) for w in (command or "").split()}
    return bool(words & _STOP) and len(words) <= 4


def echo_of(heard: str, spoken: str) -> bool:
    """Did the microphone just pick up the assistant's own voice? (most of what was
    heard is in what it was saying)"""
    h = [_plain(w) for w in heard.split() if _plain(w)]
    s = {_plain(w) for w in spoken.split() if _plain(w)}
    return len(h) >= 3 and sum(w in s for w in h) / len(h) >= 0.7
