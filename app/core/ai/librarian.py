"""
Two models, two jobs.

    speaker   (Qwen3 1.7B)  — the only voice you hear. Turns your message into
                              a clear library request, then answers you in its
                              persona using ONLY the facts the librarian found.
    librarian (LFM2.5 1.2B) — never talks to you. Reads the library passages
                              and lists the facts in them that answer the
                              request — or NOT FOUND. It never adds anything
                              from its own memory.

A message goes:
  1. brief()   speaker: message (+ the last exchange) → SEARCH words + QUESTION
  2. the library is searched with those words           (core/library/rag, wiki_lookup)
  3. extract() librarian: QUESTION + passages → facts, or NOT FOUND
  4. the speaker answers from those facts               (core/answers/pipeline)

Small talk skips all of this: the speaker just answers. Emergencies skip the
brief (every second counts) and search with the message as written.

Prompts and outputs are kept short — every extra token is read before the
first word comes out.
"""

import difflib
import functools
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

BRIEF_SYSTEM = (
    "You write requests for a librarian. Reply with exactly two lines and nothing else:\n"
    "SEARCH: 3-8 keywords to look up (names, things, the topic)\n"
    "QUESTION: the person's question, written out in full on one line\n"
    "If the message continues the last exchange (\"tell me more\", \"why\", \"their missions\"), "
    "put the subject from the last exchange into both lines."
)

EXTRACT_SYSTEM = (
    "You are a librarian. You never answer from memory, only from the passages.\n"
    "List the facts from the passages that help answer the question, even if they only "
    "answer part of it.\n"
    "- One fact per line, starting with \"- \" and ending with the passage number, e.g. [2].\n"
    "- Copy numbers, amounts, doses, times and steps exactly as written.\n"
    "- At most 8 facts. No opinions, no advice, nothing the passages don't say.\n"
    "- Only if the passages say nothing at all about it, reply with exactly: NOT FOUND\n"
    "Example of a good answer:\n"
    "- Pour rainwater slowly through hardwood ash and collect what drips out [1]\n"
    "- Run it through the ash 2-3 more times to make it stronger [1]"
)

# The owner's log: "Source: fm_3-05.70_(fm_21-76)_survival_-_may_2002" and a made-up
# https://example.com link in replies. The sources are listed under every answer.
NO_LINKS = "No links, file names or \"Source:\" lines — the sources are shown under your reply"

MAX_PASSAGE_WORDS = 380        # all passages together (keeps the librarian's prompt short)


@dataclass
class Brief:
    search: str
    question: str
    ms: int = 0


@dataclass
class Facts:
    text: str                  # "- fact [1]\n- fact [2]" or ""
    found: bool
    ms: int = 0
    failed: bool = False       # the librarian couldn't be asked → use the passages as before
    raw: str = ""              # what it actually wrote (for the log)
    stats: Dict = field(default_factory=dict)   # Ollama's timing for the call

    def cited(self) -> Set[int]:
        """Passage numbers the facts point to ([2] → 2)."""
        return {int(n) for n in re.findall(r"\[(\d+)\]", self.text)}


class Librarian:
    def __init__(self, llm):
        self.llm = llm

    @property
    def config(self):
        return self.llm.config

    def enabled(self) -> bool:
        # Off for the rest of the run if the graphics card can't hold both
        # models and they keep swapping (core/ai/llm._note_load)
        return bool(getattr(self.config, "two_models", False)) and \
            not getattr(self.llm, "thrashing", False)

    # ── 1. The speaker's request to the librarian ──────────────────────────

    def brief(self, message: str, last_user: str = "", last_reply: str = "") -> Brief:
        """
        The message as a clear library request. Falls back to the message
        itself if the speaker can't be reached or answers oddly.
        """
        started = time.time()
        context = ""
        if last_user:
            context = (f"Last exchange — they said: {_cut(last_user, 40)}\n"
                       f"You replied: {_cut(last_reply, 40)}\n\n")
        try:
            raw = self.llm.complete(BRIEF_SYSTEM, f"{context}Message: {message}",
                                    model=self.config.speaker_model,
                                    temperature=0.0, max_tokens=60, timeout=30)
        except Exception:
            raw = ""
        search = _field(raw, "SEARCH")
        question = _field(raw, "QUESTION")
        # A small model sometimes copies the instructions back ("SEARCH: 3-8
        # keywords to look up…") — that would be searched for. Use the message.
        if _copied(search) or _copied(question):
            search, question = "", ""
        search = " ".join(search.replace(",", " ").split()[:8])
        return Brief(search=search or message, question=question or message,
                     ms=int((time.time() - started) * 1000))

    # ── 3. The librarian reads the passages ────────────────────────────────

    def extract(self, question: str, passages: List[Tuple[str, str]]) -> Facts:
        """
        passages: [(source label, text)]. Returns the facts that answer the
        question, each tagged with its passage number, or found=False.
        """
        started = time.time()
        if not passages:
            return Facts("", False, 0)
        low = getattr(self.config, "low_power_active", False)
        numbered = _numbered(passages, 220 if low else MAX_PASSAGE_WORDS, question)
        try:
            raw = self.llm.complete(EXTRACT_SYSTEM, f"QUESTION: {question}\n\nPASSAGES:\n{numbered}",
                                    model=self.config.librarian_model,
                                    temperature=0.0, max_tokens=220, timeout=60)
        except Exception:
            raw = ""
        ms = int((time.time() - started) * 1000)
        stats = dict(getattr(self.llm, "last_complete_stats", {}) or {})
        if not raw.strip():
            # No answer at all (Ollama down, model not downloaded): that's not
            # "the library has nothing" — the caller falls back to the passages
            return Facts("", False, ms, failed=True)
        facts = parse_facts(raw)[:5 if low else 8]
        if not facts:
            return Facts("", False, ms, raw=raw, stats=stats)
        return Facts("\n".join(facts), True, ms, raw=raw, stats=stats)


def parse_facts(raw: str) -> List[str]:
    """
    The librarian's fact lines, as "- fact [n]".

    It doesn't always write "- fact [2]": the owner's log had "[1] Pour lye into
    fat, stirring constantly…" followed by "NOT FOUND" — real facts that were
    all thrown away. Accepted:
        - fact [2]      • fact [2]      [2] fact      2. fact (from passage 2)
    Skipped: "NOT FOUND", headings, and lines that only talk about the passages
    without saying anything ("The passage lists several authors…").
    """
    out = []
    lines = []
    for line in (raw or "").splitlines():
        # several "[n] fact" on one line → one per line; drop "PASSAGE REFERENCE: …"
        line = re.sub(r"\s*PASSAGES?\s+REFERENCES?\s*:.*$", "", line, flags=re.I)
        lines += re.split(r"(?<=\S)\s+(?=\[\d+\]\s+\S)", line)
    for line in lines:
        t = line.strip()
        if not t or re.fullmatch(r"\W*NOT FOUND\W*", t, flags=re.I):
            continue
        t = re.sub(r"\s*\bNOT FOUND\b\.?\s*$", "", t, flags=re.I)
        cite = ""
        m = re.match(r"^\[(\d+)\]\s*(.+)$", t)                 # [2] fact
        if m:
            cite, t = m.group(1), m.group(2)
        elif re.match(r"^[-•*]\s+", t):                       # - fact [2]
            t = re.sub(r"^[-•*]\s+", "", t)
        elif re.match(r"^\d+[.)]\s+", t):                     # 2. fact
            t = re.sub(r"^\d+[.)]\s+", "", t)
        else:
            continue                                          # prose, headings
        t = re.sub(r"^(PASSAGE|FACT)S?\s*(REFERENCE)?\s*:\s*", "", t, flags=re.I).strip()
        # Lines about the passages rather than facts from them ("The guide
        # mentions…", "It references…") and OCR noise ("pw2PIEIHGwgéÇ2REIIFIh")
        t = re.sub(r"^\([^)]{0,80}\)\s*", "", t)            # "(FM 21-10 Field Hygiene) …"
        if re.match(r"^(not (explicitly|directly|clearly)?\s*(listed|stated|provided|mentioned|given|"
                    r"described|specified|found)|no (information|mention|details?)|none (given|found))\b",
                    t, flags=re.I):
            continue            # "Not explicitly listed, but …", "Not provided in the passages"
        if re.match(r"^(the (passage|passages|text|source|guide|book|document|author)s?|it|this|they)\s+"
                    r"(describe|describes|mention|mentions|list|lists|discuss|discusses|talk|talks|"
                    r"refer|refers|reference|references|highlight|highlights|note|notes|emphasi[sz]es?|"
                    r"provides?|includes?|explains?|covers?|focus(es)?)\b", t, flags=re.I):
            continue
        tokens = t.split()
        wordlike = [w for w in tokens if re.fullmatch(r"[A-Za-z][a-z'’-]*[.,;:!?)]*|[\d.,%°/-]+[a-zA-Z°%]*", w)]
        if len(wordlike) < 0.6 * len(tokens):
            continue
        if not cite:
            m = re.search(r"\[(\d+)\]\s*\.?$", t)
            cite = m.group(1) if m else ""
            t = re.sub(r"\s*\[\d+\]\s*\.?$", "", t)
        if len(t.split()) < 3:
            continue
        out.append(f"- {t}" + (f" [{cite}]" if cite else ""))
    return out


def _copied(value: str) -> bool:
    """True if the model just repeated a line of its instructions."""
    v = " ".join((value or "").lower().split())
    return len(v) > 12 and (v in BRIEF_SYSTEM.lower() or "keywords to look up" in v
                            or "written out in full" in v)


# Words that say what kind of answer they want, not what it's about
_GENERIC = {
    "what", "which", "who", "whom", "whose", "when", "where", "why", "how", "does", "did",
    "can", "could", "would", "should", "will", "shall", "are", "is", "was", "were", "the",
    "and", "for", "with", "from", "about", "into", "some", "any", "all", "you", "your",
    "this", "that", "these", "those", "there", "their", "they", "them", "make", "made",
    "making", "tell", "know", "need", "want", "like", "get", "use", "used", "using", "give",
    "show", "find", "have", "has", "had", "been", "being", "more", "most", "much", "many",
    "good", "best", "way", "ways", "thing", "things", "information", "info", "details",
    "image", "images", "picture", "pictures", "photo", "photos", "diagram", "game", "games",
    "videogame", "film", "movie", "show", "book", "song", "band", "album", "series", "kind",
    "type", "types", "list", "examples", "example", "help", "please", "also", "just", "really",
    "then", "than", "not", "but", "out", "our", "its", "it's", "i'm", "can't", "don't",
    "now", "here", "demonstrate", "reference", "references", "look", "looks", "see",
    "something", "anything", "else", "again", "describe", "explain", "tell", "say",
    "seen", "watched", "watch", "heard", "read", "played", "playing", "think", "thought",
    "opinion", "love", "loved", "favourite", "favorite", "ever", "know", "knew", "about",
    "real", "person", "based", "who's", "what's", "happened", "happen",
    "movies", "films", "shows", "books", "songs", "albums", "bands",
    "he's", "she's", "they're", "we're", "you're", "isn't", "aren't", "won't", "doesn't",
    "someone", "somebody", "person", "people", "friend", "help", "happening", "right",
    "okay", "ok", "yeah", "yes", "no", "well", "hey", "hi", "hmm", "thanks", "um", "so",
    "knowledge", "stuff", "instructions", "instruction", "steps", "step", "guide",
    "process", "diagrams", "build", "building", "simple", "easy", "quick", "basic", "list",
    "interesting", "some", "any", "more", "please", "maybe", "really", "actually",
}


# "Remind me what you SAID EARLIER about…": pointing back at the chat, not the subject
_GENERIC |= {"remind", "said", "say", "says", "saying", "told", "tell", "telling", "earlier",
             "before", "again", "previously", "mentioned", "mention", "recall", "remember"}

# "Find north WITHOUT A COMPASS": the thing after these is what they don't
# have — an answer needn't mention it (the bench's navigation guide was left
# out for lacking "compass", and a nautical textbook full of compasses won)
_EXCLUDING = {"without", "except", "besides", "excluding"}
# "Every step … in detail" — how much they want, not what it's about
_AMOUNT = {"every", "detail", "details", "detailed", "whole", "entire", "all", "everything",
           "exactly", "full", "fully", "complete", "thorough", "properly"}


def subject_words(text: str) -> List[str]:
    """The words of a message that say what it's about ("poisonous mushrooms ireland")."""
    return list(_subject_words(text or ""))


@functools.lru_cache(maxsize=1024)
def _subject_words(text: str) -> Tuple[str, ...]:
    # (cached: the same question is checked against thousands of passages and pages)
    out = []
    skipping = just_skipped = False
    for w in re.findall(r"[a-z][a-z'-]+", (text or "").lower()):
        w = w.strip("'-")
        if w in _EXCLUDING or (just_skipped and w in ("or", "nor")):
            skipping = True             # "without matches or a lighter": both
            continue
        if len(w) < 3 or w in _GENERIC or w in _AMOUNT:
            continue
        just_skipped = False
        if skipping:                    # the one thing they're doing without
            skipping, just_skipped = False, True
            continue
        if w not in out:
            out.append(w)
    return tuple(out)


def _seen(message: str, passage: str) -> Tuple[List[str], List[bool]]:
    """The message's subject words, and whether each is in the passage
    (a near spelling counts — "posionous" —, so does a stem — "mushrooms")."""
    want = subject_words(message)
    if not want:
        return [], []
    low = (passage or "").lower()
    have = set(re.findall(r"[a-z][a-z'-]+", low))
    stems = {h[:5] for h in have if len(h) >= 5}

    def seen(w):
        if w in have or (len(w) >= 5 and w[:5] in stems) or w.rstrip("s") in have:
            return True
        # A near spelling: only words starting the same and about as long can
        # be 85% alike — comparing against every word of every page was most
        # of the time spent finding a picture (thousands of pages, ~1 s)
        near = [h for h in have if h[:2] == w[:2] and abs(len(h) - len(w)) <= 3]
        return bool(near) and bool(difflib.get_close_matches(w, near, n=1, cutoff=0.85))
    return want, [seen(w) for w in want]


def coverage(message: str, passage: str) -> Tuple[int, int]:
    """(how many of the message's subject words the passage has, how many there are)."""
    want, seen = _seen(message, passage)
    return sum(seen), len(want)


def weighted_share(message: str, passage: str, weights: Optional[Dict[str, float]] = None) -> float:
    """
    Share of the message's subject words in the passage, rare words counting
    more (weights from the library's word index: "soap" outweighs "wood" and
    "ash", so a paper-mill passage about wood and soda ash doesn't pass for
    soap-making). Words found nowhere in the library weigh nothing.
    """
    want, seen = _seen(message, passage)
    if not want:
        return 0.5
    w = [weights.get(x, 1.0) for x in want] if weights else [1.0] * len(want)
    if sum(w) <= 0:                               # none of them are in the books at all
        w = [1.0] * len(want)
    return sum(wi for wi, s in zip(w, seen) if s) / sum(w)


def relevant(message: str, passage: str, weights: Optional[Dict[str, float]] = None) -> bool:
    """
    Does the passage talk about what they asked?
    One or two subject words: all of them ("xyzzy engine" isn't about any
    engine). Three or more: at least half — by weight when the library's word
    weights are given, so the rare, telling words must be there.
    A message with no subject words ("who are you") can't be judged → True.
    """
    want, seen = _seen(message, passage)
    if not want:
        return True
    if len(want) <= 2:
        return all(seen)
    if weights:
        return weighted_share(message, passage, weights) >= 0.5
    return sum(seen) >= (len(want) + 1) // 2


_HEADING_MARK = re.compile(r"(?<!\S)(#{1,6})\s+")


_JOINING = {"and", "of", "from", "the", "for", "to", "in", "with", "on", "a", "an", "or", "without",
            "by", "at", "vs", "into", "under", "over", "after", "before", "per"}


def _heading_words(after: str) -> str:
    """
    A heading's own words, out of a one-line passage: at most 8, ending where
    ordinary sentence words begin (two lowercase words in a row that aren't
    "and", "of", "from"…). "Magnetic Declination A compass points to magnetic
    north…" is a heading about declination, not north.
    """
    w = after.split()[:8]
    for i in range(1, len(w) - 1):
        a, b = w[i], w[i + 1]
        if a[:1].islower() and b[:1].islower() and a.lower() not in _JOINING and b.lower() not in _JOINING:
            return " ".join(w[:i])
    return " ".join(w)


def from_heading(text: str, message: str, words: int) -> str:
    """
    The section a how-to asks for, from its own heading: "How do I make lye
    from wood ash?" → "## Step 1 — Making Lye from Wood Ash" and what follows,
    up to the next heading as big ("## Step 2 — Preparing Fat"). "" if no
    heading names the subject.

    The library's passages have no line breaks (ingest joins every page into
    one line of words), so headings are found by their "#" marks anywhere in
    the text — the first version only looked at line starts and never matched
    a real passage.
    Step 1: every "#" mark; its heading = the words after it, up to the next
            mark, at most 8 (on one line, the sentence after it runs on —
            "Airway and Breathing If person is…" still names "breathing")
    Step 2: the best heading naming the subject — all of 1–2 subject words,
            half of more, by the heading's own subject words ("Soap Without
            Fat" isn't about fat); a guide's "# Title" isn't a section when
            it has smaller headings
    Step 3: from there to the next mark of the same or a bigger heading,
            at most `words` words
    """
    want = subject_words(message)
    if not want or "#" not in (text or ""):
        return ""
    marks = [(m.start(), m.end(), len(m.group(1))) for m in _HEADING_MARK.finditer(text)]
    if not marks:
        return ""
    deeper = any(level > 1 for _, _, level in marks)
    best, best_key = None, None
    for i, (at, body, level) in enumerate(marks):
        if deeper and level == 1:
            continue
        stop = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        named = subject_words(_heading_words(text[body:stop]))
        where = [next((n for n, h in enumerate(named) if w[:5] in h), None) for w in want]
        hits = sum(1 for n in where if n is not None)
        if not (hits == len(want) if len(want) <= 2 else hits * 2 >= len(want)):
            continue
        # more of the subject first; then the heading that names it soonest
        # ("Rendering Fat" over "Types of Fat Best: Rendered…", a run-on line)
        found = [n for n in where if n is not None]
        key = (hits, -max(found), found == sorted(found))    # …in the question's order on a tie
        if best_key is None or key > best_key:
            best, best_key = i, key
    if best is None:
        return ""
    at, _, level = marks[best]
    stop = next((m[0] for m in marks[best + 1:] if m[2] <= level), len(text))
    cut = text[at:stop].split()
    return " ".join(cut[:words]) + (" …" if len(cut) > words else "")


def best_part(text: str, message: str, words: int) -> str:
    """The part of a passage to read: the section whose heading names the
    question (from_heading), else the stretch around the best match."""
    from core.answers.confidence import trim_passage
    return from_heading(text, message, words) or trim_passage(text, message, words)


_STEP_MARKS = re.compile(r"(?:^|\s)(?:\d{1,2}[.)]|[-•*]|step\s+\d+)\s+[A-Za-z]", re.I)
_SEQUENCE = re.compile(r"\b(first|then|next|after that|afterwards|finally|once|until|repeat)\b", re.I)


def gives_steps(text: str) -> bool:
    """Does this stretch actually lay out steps — at least two numbered or
    bulleted items, or "first… then…" prose with three or more of them?"""
    return len(_STEP_MARKS.findall(text or "")) >= 2 or len(_SEQUENCE.findall(text or "")) >= 3


def steps_part(text: str, message: str, words: int) -> Tuple[str, str]:
    """
    The part of a passage a how-to reads, and where it came from:
      "heading"  the section whose heading names the subject (from_heading)
      "lines"    else the stretch from the best-matching line (trim_passage),
                 which does lay out steps
      "mention"  that stretch only mentions the subject — no steps in it
    """
    from core.answers.confidence import trim_passage
    part = from_heading(text, message, words)
    if part:
        return part, "heading"
    part = trim_passage(text, message, words)
    return part, ("lines" if gives_steps(part) else "mention")


STEPS_LEAD = ("The steps as the books give them — give them in order in your own words, keep amounts, "
              "times and temperatures exactly. Only the steps for what they asked: stop where the book "
              "moves on to the next job. Use only what is written below: if it doesn't give the steps, "
              "say what it does say and that your library doesn't have the full steps — never fill "
              "gaps from memory. ")
NO_STEPS_LEAD = ("The books mention this but do NOT give the steps for it. Say what they do say, in a "
                 "sentence or two, and that your library doesn't have the steps. Don't give any steps or "
                 "numbered list of your own — a made-up method is worse than none. ")


def steps_block(passages: List[Tuple[str, str]], message: str, words: int = 170,
                report: Optional[list] = None) -> str:
    """
    A how-to question: the books' own text — the section whose heading names
    it, else from the line that matches onward — so the steps stay complete
    and in order. The librarian's summary of them lost steps and mixed books
    (the owner's bench: soap with lemon juice and no lye). The first passage
    gets half as many words again: the bench's lye steps were cut after step 2.

    When no passage actually lays out steps (only mentions the subject), the
    speaker is TOLD so, instead of trusting it to notice: with one sentence
    on a bow drill a 4B speaker made up seven steps ("melt the wood"). Review,
    2026-12-04: "that transition is where a 4B model will hallucinate".
    `report` gets one "heading" / "lines" / "mention" per passage.
    """
    parts, hows = [], []
    for n, (label, text) in enumerate(passages):
        room = words * 3 // 2 if n == 0 else words
        part, how = steps_part(text, message, room)
        parts.append(f"[{label}] {part}")
        hows.append(how)
    if report is not None:
        report.extend(hows)
    lead = NO_STEPS_LEAD if hows and all(h == "mention" for h in hows) else STEPS_LEAD
    return lead + NO_LINKS + ":\n" + "\n\n".join(parts)


def loose_block(passages: List[Tuple[str, str]], message: str, words: int = 110) -> str:
    """
    The librarian found no clear answer, but these passages are on the
    subject — the speaker reads them itself (as it did before two models).
    """
    from core.answers.confidence import trim_passage
    body = "\n\n".join(f"[{label}] {best_part(text, message, words)}" for label, text in passages)
    return ("FROM THE LIBRARY — these may only partly cover it. State facts only from them and "
            "from what was already said in this conversation; for anything neither covers, say "
            "you don't have that. " + NO_LINKS + ":\n" + body)


def _field(raw: str, name: str) -> str:
    m = re.search(rf"^\s*{name}\s*:\s*(.+)$", raw or "", flags=re.M | re.I)
    return " ".join(m.group(1).split())[:200] if m else ""


def _cut(text: str, words: int) -> str:
    w = (text or "").split()
    return " ".join(w[:words]) + (" …" if len(w) > words else "")


def _numbered(passages: List[Tuple[str, str]], budget: int = MAX_PASSAGE_WORDS,
              question: str = "") -> str:
    """
    [1] (source) text … — shared fairly within `budget` words, each passage
    cut to the stretch around the question's words. (It used to be each
    passage's FIRST words: a 400-word passage cut to 126 words often lost
    the part that answered — the soap guide's lye steps among them.)
    """
    from core.answers.confidence import trim_passage
    each = max(50, budget // max(1, len(passages)))
    return "\n\n".join(f"[{i}] ({label}) " + (best_part(text, question, each) if question
                                                else _cut(text, each))
                       for i, (label, text) in enumerate(passages, 1))


def facts_block(facts: Facts, what: str = "this") -> str:
    """The part of the speaker's prompt that carries the librarian's findings."""
    if facts.found:
        # Without the [1] [2] markers — the speaker copied them into replies
        plain = re.sub(r"\s*\[\d+\]", "", facts.text)
        return ("What the library says about " + what + " — state facts only from this and from "
                "what's already been said here, in your own words, without a heading. " + NO_LINKS
                + ":\n" + plain)
    return ("(Nothing new in the library for this. If the conversation above already "
            "answers it, answer from that. Otherwise tell them you don't have it — no guessing.)")
