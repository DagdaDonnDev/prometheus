"""
Morse code and signalling (roadmap item 3) — no AI, no Qt.

    encode("SOS")                     → "... --- ..."
    decode("... --- ...")             → "SOS"
    timeline("SOS", unit_ms=240)      → [(True, 240), (False, 240), …] on/off for a light or a beep

International Morse timing: a dot is 1 unit, a dash 3; 1 unit between the
parts of a letter, 3 between letters, 7 between words. Unit = 1200 ms ÷ words
a minute (the PARIS standard): 5 words a minute = 240 ms, easy to read by eye.
"""

from typing import List, Tuple

CODE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....",
    "7": "--...", "8": "---..", "9": "----.",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "'": ".----.", "!": "-.-.--", "/": "-..-.", "(": "-.--.",
    ")": "-.--.-", "&": ".-...", ":": "---...", ";": "-.-.-.", "=": "-...-", "+": ".-.-.", "-": "-....-",
    "\"": ".-..-.", "@": ".--.-.",
}
BACK = {v: k for k, v in CODE.items()}
SOS = "...---..."                 # sent as one run, no gaps between the letters


def unit_ms(wpm: float) -> int:
    return int(round(1200 / max(1.0, wpm)))


def encode(text: str) -> str:
    """Letters → dots and dashes; letters apart by a space, words by " / ".
    Things Morse has no sign for are left out."""
    words = []
    for word in (text or "").upper().split():
        if word == "SOS":
            words.append(SOS)
            continue
        letters = [CODE[ch] for ch in word if ch in CODE]
        if letters:
            words.append(" ".join(letters))
    return " / ".join(words)


def decode(code: str) -> str:
    """Dots and dashes back to letters ("?" for a pattern that isn't a letter).
    Words apart by "/" (or 3+ spaces); letters by spaces. "_" and "·" count too."""
    code = (code or "").replace("_", "-").replace("·", ".").replace("−", "-").replace("–", "-")
    words = [w for w in code.replace("   ", " / ").split("/")]
    out = []
    for w in words:
        letters = [BACK.get(p, "SOS" if p == SOS else "?") for p in w.split()]
        if letters:
            out.append("".join(letters))
    return " ".join(out)


def timeline(text: str, unit: int) -> List[Tuple[bool, int]]:
    """On/off steps (light or tone on?, how long in ms) for a message."""
    steps: List[Tuple[bool, int]] = []
    words = encode(text).split(" / ")
    for wi, word in enumerate(w for w in words if w):
        if wi:
            steps.append((False, 7 * unit))
        for li, letter in enumerate(word.split(" ")):
            if li:
                steps.append((False, 3 * unit))
            for si, sign in enumerate(letter):
                if si:
                    steps.append((False, unit))
                steps.append((True, unit if sign == "." else 3 * unit))
    return steps


def seconds(text: str, wpm: float) -> float:
    return sum(ms for _, ms in timeline(text, unit_ms(wpm))) / 1000


# What to know besides Morse — signals anyone looking for you will read
SIGNALS = [
    ("Three of anything", "Three fires in a triangle, three whistle blasts, three flashes, three shots: "
                          "the international call for help. Repeat after a pause."),
    ("SOS", "··· ––– ··· — with a torch, a mirror, a whistle or knocking. Run it as one, then a long pause."),
    ("Mountain distress", "Six whistle blasts or flashes in a minute, then a minute's pause, and again. "
                          "The answer is three a minute."),
    ("Ground to air", "Marks on open ground, as big as you can (3 m+), standing out from it (stones, logs, "
                      "dug turf, bright cloth): V = need help · X = need medical help · N = no · Y = yes · "
                      "an arrow = going this way."),
    ("Signal mirror", "Hold the mirror under one eye; stretch the other arm out with two fingers in a V. "
                      "Tilt the mirror until its spot of light lands on your fingers, then put the aircraft "
                      "or the people in the V and keep the spot on them. Sweep the horizon even when you "
                      "can't see anyone — the flash carries for miles."),
    ("Whistle", "Carries much further than a voice and takes no strength: three long blasts, wait a minute, "
                "again."),
]
