"""
Checking a high-risk answer against the books it came from (owner,
2026-12-10: "good for high risk items"). No Qt.

After the reply has been shown (so it never slows the answer), each sentence
that could hurt someone if it were wrong — a number, a dose, a time, "safe to
eat", "do not…" — is looked for in the passages the speaker was given:
  Step 1: its numbers must all be in a passage (½ = 1/2 = 0.5; list numbers
          like "1." don't count)
  Step 2: most of its subject words must be in that passage too
  Step 3: what fails is put to the librarian (the small model) once, all
          together — "does the text say this?" — so a fair rewording isn't
          flagged. Without the librarian, Step 2 decides.
What's left is shown under the answer: "Not in your books — check before
relying on it". An answer with no passages at all on a high-risk question
says so instead.

Only for high-risk answers (`high_risk`): medical and chemistry sections,
emergencies and diagnosis, and questions about doses, poisons, eating wild
things, purifying water, lye, fuel and the like.
"""

import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Callable, List, Optional

RISK_TABS = {"medical", "chemistry", "emergency_medicine", "first_aid"}
RISK_INTENTS = {"emergency", "diagnose"}
RISK_WORDS = re.compile(
    r"\b(dose|dosage|doses|mg|mcg|ml|milligrams?|tablets?|pills?|medicine|medication|antibiotics?|"
    r"painkillers?|ibuprofen|paracetamol|acetaminophen|aspirin|amoxicillin|penicillin|insulin|"
    r"poison(?:ous)?|toxic|venom(?:ous)?|edible|safe to (?:eat|drink)|can i eat|mushrooms?|fungi|berries|"
    r"purify|purification|bleach|chlorine|iodine|boil(?:ing)? water|lye|caustic|acid|ammonia|"
    r"wound|burns?|bleeding|tourniquet|fracture|infection|fever|pregnan\w*|baby|infant|child(?:ren)?|"
    r"allerg\w*|anaphyla\w*|carbon monoxide|gas|fuel|explosive|electric(?:al|ity)? shock|mains)\b", re.I)
# A sentence worth checking: it has a number, or it tells them something is safe / not safe
_RISKY_CLAIM = re.compile(r"\d|½|¼|¾|\b(safe|unsafe|edible|poison\w*|toxic|deadly|lethal|never|do not|don't|"
                          r"must|always|dose|overdose|kill\w*)\b", re.I)
_LIST_MARK = re.compile(r"^\s*(?:[-*•]|\d+[.)]|step \d+[:.])\s*", re.I)
_NUMBER = re.compile(r"(\d+(?:[.,]\d+)?)\s*/\s*(\d+)|(\d+(?:\.\d+)?)|([½¼¾⅓⅔])")
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
          "fifty": 50, "hundred": 100, "half": Fraction(1, 2), "quarter": Fraction(1, 4),
          "once": 1, "twice": 2, "double": 2, "triple": 3}
# A number in words counts only with a unit after it ("two drops", "half an hour" — not "one person")
_UNIT = (r"(?:drops?|minutes?|mins?|hours?|an hour|days?|a day|weeks?|litres?|liters?|ml|mg|grams?|kg|"
         r"tablets?|pills?|capsules?|teaspoons?|tablespoons?|cups?|times|parts?|percent|degrees|doses?)")
_WORD_NUMBER = re.compile(r"\b(" + "|".join(_WORDS) + r")\s+(?:\w+\s+)?" + _UNIT + r"\b", re.I)
_VULGAR = {"½": Fraction(1, 2), "¼": Fraction(1, 4), "¾": Fraction(3, 4), "⅓": Fraction(1, 3), "⅔": Fraction(2, 3)}

CONFIRM_SYSTEM = ("You check statements against a text. For each numbered statement, answer YES if the text "
                  "says the same thing (same meaning, same numbers), NO if it doesn't or says something "
                  "different. Reply with one line per statement, like:\n1 YES\n2 NO\nNothing else.")
MAX_SHOWN = 4


def high_risk(tab_id: str, intent: str, question: str) -> bool:
    return (tab_id in RISK_TABS or (intent or "").lower() in RISK_INTENTS
            or bool(RISK_WORDS.search(question or "")))


def numbers(text: str) -> List[Fraction]:
    """Every number in the text as an exact value: "1/2", "0.5" and "½" are the same."""
    out = []
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text or "")       # 2,000 m is one number
    for m in _NUMBER.finditer(text):
        try:
            if m.group(1) and m.group(2):
                out.append(Fraction(m.group(1).replace(",", ".")) / Fraction(m.group(2)))
            elif m.group(3):
                out.append(Fraction(m.group(3)))
            elif m.group(4):
                out.append(_VULGAR[m.group(4)])
        except (ValueError, ZeroDivisionError):
            continue
    out += [Fraction(_WORDS[m.group(1).lower()]) for m in _WORD_NUMBER.finditer(text)]   # "two drops"
    return out


def sentences(answer: str) -> List[str]:
    """The answer's sentences and list items, list marks taken off."""
    out = []
    for line in (answer or "").splitlines():
        line = _LIST_MARK.sub("", line.strip()).strip("*_ ")
        if not line:
            continue
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", line):
            part = part.strip()
            if len(part.split()) >= 4:
                out.append(part)
    return out


def claims(answer: str) -> List[str]:
    """The sentences that could hurt someone if wrong."""
    return [s for s in sentences(answer) if _RISKY_CLAIM.search(s) or _WORD_NUMBER.search(s)]


def supported(sentence: str, passages: List[str]) -> bool:
    """Step 1 + 2 for one sentence: its numbers and most of its subject words in one passage."""
    from core.ai.librarian import coverage
    nums = set(numbers(sentence))
    for p in passages:
        if nums and not nums <= set(numbers(p)):
            continue
        hits, wanted = coverage(sentence, p)
        if wanted == 0 or hits / wanted >= 0.5:
            return True
    return False


def confirm(statements: List[str], passages: List[str], complete: Callable[[str, str], str],
            words: int = 900) -> List[bool]:
    """Step 3: the librarian's YES/NO for each statement (True = the text says it)."""
    text = "\n\n".join(passages)
    text = " ".join(text.split()[:words])
    prompt = ("TEXT:\n" + text + "\n\nSTATEMENTS:\n"
              + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(statements)))
    reply = complete(CONFIRM_SYSTEM, prompt) or ""
    said = {}
    for line in reply.splitlines():
        m = re.match(r"^\s*(\d+)[.):]?\s*(YES|NO)\b", line.strip(), re.I)
        if m:
            said[int(m.group(1))] = m.group(2).upper() == "YES"
    return [said.get(i + 1, False) for i in range(len(statements))]


@dataclass
class Check:
    checked: int = 0                        # risky sentences looked at
    unsupported: List[str] = field(default_factory=list)
    no_sources: bool = False                # a high-risk answer with no passages at all
    confirmed_by_model: int = 0             # failed Steps 1–2 but the librarian said the text says it

    def note(self) -> str:
        """The words under the answer ("" when there's nothing to say)."""
        if self.no_sources:
            return ("None of your books covered this, so this answer is from the model's own memory. "
                    "Check it before relying on it.")
        if not self.unsupported:
            return ""
        return "Not in your books — check before relying on it:"


def check(answer: str, passages: List[str], complete: Optional[Callable[[str, str], str]] = None) -> Check:
    """
    The whole check (high_risk decided by the caller).
    complete = the librarian (core/ai/llm.complete), or None for the word check alone.
    """
    passages = [p for p in (passages or []) if p and p.strip()]
    risky = claims(answer)
    if not passages:
        return Check(checked=len(risky), no_sources=bool(risky))
    failed = [s for s in risky if not supported(s, passages)]
    result = Check(checked=len(risky))
    if failed and complete is not None:
        try:
            says = confirm(failed[:8], passages, complete)
        except Exception:
            says = [False] * len(failed[:8])
        kept = [s for s, ok in zip(failed[:8], says) if not ok] + failed[8:]
        result.confirmed_by_model = len(failed) - len(kept)
        failed = kept
    result.unsupported = [s if len(s) <= 220 else s[:217] + "…" for s in failed[:MAX_SHOWN]]
    return result
