"""
Making Piper sound less robotic (owner, 2026-12-09: "i just want the voice to
sound less robotic … i like the piper voices, especially the character voices").

The voices stay exactly as they are. What changes is what happens around them:
the robotic feel was mostly how the pieces were cut and joined, not the voices.

    expression()   Piper's two "noise" settings, which vary pitch and timing
                   (the voice's own by default; "livelier" as an option)
    speech_text()  what's read aloud: units, symbols, short forms written out
                   ("5 km" → "5 kilometres", "e.g." → "for example"), brackets
                   → pauses, emoji dropped — Piper stumbles on all of them
    polish_file()  each spoken piece, cleaned up:
                     Step 1: trim the silence Piper leaves at the ends
                     Step 2: soften the harsh top end a little (the "buzz"),
                             and the rumble below 70 Hz
                     Step 3: even loudness from one piece to the next
                     Step 4: short fades (no clicks where pieces meet)
                     Step 5: a natural pause after it — longer after a full
                             stop than after a comma
Measured on real Piper voices: the gaps between sentences were 0.55–0.72 s of
dead air (uneven) → a steady 0.32 s; loudness jumped up to 4.2 dB from one
sentence to the next → 0.2–1.6 dB; energy above 7 kHz halved.

numpy and the standard library only (no Qt, no extra packages).
"""

import re
import wave
from typing import Tuple

import numpy as np

# Piper's noise_scale (how much the voice's pitch and tone vary) and noise_w
# (how much the timing of each sound varies), as multiples of the voice's own
# values. "steady" = the voice's own settings — the default: measured on two
# real voices (24 runs, Whisper listening), "livelier" adds only 3–7 % to the
# pitch range and made one voice's words a little harder to catch (3.8 % → 4.9 %
# misheard). Kept as an option: a character voice may take it better.
EXPRESSION = {
    "steady": (1.0, 1.0),
    "livelier": (1.12, 1.25),
}
PIPER_DEFAULTS = (0.667, 0.8)          # when a voice's .json doesn't say

TARGET_DB = -19.0       # loudness of speech (RMS of the voiced parts, dB full scale)
PEAK = 0.89             # never louder than this (−1 dB)
FADE_MS = 8
PAUSE_AFTER = {"sentence": 0.26, "comma": 0.12, "none": 0.04}   # seconds


# ── Expression ───────────────────────────────────────────────────────────────

def expression(level, voice_inference: dict = None) -> Tuple[float, float]:
    """(noise_scale, noise_w) for Piper: the voice's own values × the chosen level
    (a name in EXPRESSION, or (scale, w) multipliers — a character's own delivery)."""
    inf = voice_inference or {}
    base_scale = float(inf.get("noise_scale", PIPER_DEFAULTS[0]) or PIPER_DEFAULTS[0])
    base_w = float(inf.get("noise_w", PIPER_DEFAULTS[1]) or PIPER_DEFAULTS[1])
    k_scale, k_w = level if isinstance(level, tuple) else EXPRESSION.get(level, EXPRESSION["steady"])
    # Upper limits: past these, words start to blur
    return round(min(base_scale * k_scale, 1.0), 3), round(min(base_w * k_w, 1.3), 3)


# ── What's read aloud ────────────────────────────────────────────────────────

_UNITS = [
    (r"°\s*C\b", " degrees Celsius"), (r"°\s*F\b", " degrees Fahrenheit"), (r"°", " degrees"),
    (r"(?<=\d)\s*km/h\b", " kilometres an hour"), (r"(?<=\d)\s*mph\b", " miles an hour"),
    (r"(?<=\d)\s*km\b", " kilometres"), (r"(?<=\d)\s*cm\b", " centimetres"), (r"(?<=\d)\s*mm\b", " millimetres"),
    (r"(?<=\d)\s*kg\b", " kilograms"), (r"(?<=\d)\s*mg\b", " milligrams"), (r"(?<=\d)\s*g\b", " grams"),
    (r"(?<=\d)\s*ml\b", " millilitres"), (r"(?<=\d)\s*mL\b", " millilitres"), (r"(?<=\d)\s*L\b", " litres"),
    (r"(?<=\d)\s*kWh\b", " kilowatt hours"), (r"(?<=\d)\s*kW\b", " kilowatts"), (r"(?<=\d)\s*W\b", " watts"),
    (r"(?<=\d)\s*mAh\b", " milliamp hours"), (r"(?<=\d)\s*mA\b", " milliamps"), (r"(?<=\d)\s*V\b", " volts"),
    (r"(?<=\d)\s*Hz\b", " hertz"), (r"(?<=\d)\s*hrs?\b", " hours"), (r"(?<=\d)\s*mins?\b", " minutes"),
    (r"(?<=\d)\s*%", " percent"),
]
_SHORT = [
    (r"\be\.g\.", "for example"), (r"\bi\.e\.", "that is"), (r"\betc\.", "and so on"),
    (r"\bapprox\.", "about"), (r"\bvs\.?(?=\s)", "versus"), (r"\bno\.\s*(?=\d)", "number "),
    (r"~\s*(?=\d)", "about "), (r"(?<=\d)\s*[x×]\s*(?=\d)", " by "),
    (r"(?<=\d)\s*[-–]\s*(?=\d)", " to "),                  # 5-10 → 5 to 10
    (r"\s&\s", " and "), (r"\s\+\s", " plus "), (r"\s=\s", " equals "),
    (r"\s/\s", " or "),
]
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]+")


_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty", 6: "sixty", 7: "seventy", 8: "eighty", 9: "ninety"}


def _two(n: int) -> str:
    """0–99 in words: 63 → "sixty-three"."""
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")


def year_words(y: int, decade: bool = False) -> str:
    """
    A year as people say it (owner, 2026-12-10: "years turn into 19 hundred and
    63"): 1963 → "nineteen sixty-three", 1905 → "nineteen oh five", 1900 →
    "nineteen hundred", 2005 → "two thousand and five", 2026 → "twenty twenty-six";
    decade=True → "the 1960s" → "nineteen sixties".
    """
    hi, lo = divmod(y, 100)
    if decade:
        if lo == 0:
            return (_two(hi) + " hundreds") if y < 2000 else "two thousands"
        word = _two(lo)
        word = word[:-1] + "ies" if word.endswith("y") else word + "s"
        return f"{_two(hi)} {word}"
    if 2000 <= y <= 2009:
        return "two thousand" + (f" and {_ONES[lo]}" if lo else "")
    if lo == 0:
        return f"{_two(hi)} hundred"
    if lo < 10:
        return f"{_two(hi)} oh {_ONES[lo]}"
    return f"{_two(hi)} {_two(lo)}"


# A four-digit number is a year when the words around it say so ("in 1963",
# "the 1960s", "1939–1945", "December 2026", "born 1912") — not "1963 people"
_MONTHS = r"January|February|March|April|May|June|July|August|September|October|November|December"


def years(text: str) -> str:
    """Years written out the way they're said (see year_words)."""
    def decade(m):
        return year_words(int(m.group(1)), decade=True)
    t = re.sub(r"\b(1[0-9]\d0|20\d0)s\b", decade, text)                        # the 1960s
    t = re.sub(r"\b(1[0-9]\d\d|20\d\d)\s*[–-]\s*(1[0-9]\d\d|20\d\d)\b",            # 1939–1945
               lambda m: f"{year_words(int(m.group(1)))} to {year_words(int(m.group(2)))}", t)
    t = re.sub(r"\b(" + _MONTHS + r")(\s+\d{1,2},?)?\s+(1[0-9]\d\d|20\d\d)\b",            # December 2026
               lambda m: f"{m.group(1)}{m.group(2) or ''} {year_words(int(m.group(3)))}", t)
    t = re.sub(r"\b((?:in|since|from|until|till|by|year|around|circa|before|after|during|early|late|mid|born|"
               r"died|built|founded|released|published|written|opened|closed)\s+)(1[0-9]\d\d|20\d\d)\b"
               r"(?![.,]\d|\s*(?:%|°|m\b|km|kg|g\b|ml|l\b|mm|cm|metres|meters|people|years))",
               lambda m: m.group(1) + year_words(int(m.group(2))), t, flags=re.I)
    t = re.sub(r"\b(?:AD|CE)\s+(\d{3,4})\b", lambda m: year_words(int(m.group(1))) + " AD", t)
    t = re.sub(r"\b(\d{3,4})\s+(BC|BCE|AD|CE)\b", lambda m: f"{year_words(int(m.group(1)))} {m.group(2)}", t)
    return t


# Capitals that ARE abbreviations, said letter by letter; any other word in capitals is
# a shouted word and said as a word (owner, 2026-12-11: Piper spelled "IT" and "LAB")
SPELLED = {"AI", "ID", "UK", "USA", "EU", "UN", "USB", "LED", "SOS", "UV", "IV", "ER", "ICU", "DNA", "RNA", "TV",
           "PC", "OK", "AM", "PM", "BC", "AD", "HQ", "IQ", "CEO", "FAQ", "PDA", "ATM", "EMT", "IED", "HIV", "MRI",
           "GPS", "CPR", "SMS", "PDF", "MB", "GB", "KB", "AC", "DC", "ADHD", "PTSD", "OCD", "NHS", "FBI", "CIA"}
_CAPS_WORD = re.compile(r"\b[A-Z]{2,}\b")


# Capitals that are a word OR letters, by what's around them (owner, 2026-12-11: "the movie IT
# or the show IT crowd"): the film is said "it" anyway; information technology is spelled
_SPELL_HERE = [
    (r"\bIT(?=\s+(?i:crowd|department|dept|support|team|guy|guys|person|people|job|jobs|worker|workers|staff|"
     r"desk|helpdesk|help desk|manager|security|systems?|skills?|course|degree|industry|sector|work|"
     r"professional|consultant|technician|admin)\b)", "I T"),
    (r"\b((?:in|into|of|for) )IT(?=\s*(?:[.,;!?]|$|\band\b|\bor\b))", r"\1I T"),
    (r"\b((?:the|The|THE) )US\b", r"\1U S"),
]


def caps_as_words(text: str) -> str:
    """\"THE LAB BOYS SAID IT\" → \"The lab boys said it\" for the voice; GPS, CPR, DNA, the IT
    department and the US stay spelled. A sentence's first word keeps its capital."""
    for pattern, spelled in _SPELL_HERE:
        text = re.sub(pattern, spelled, text)

    def fix(m):
        word = m.group(0)
        if word in SPELLED or not re.search(r"[AEIOUY]", word):
            return word
        before = text[:m.start()].rstrip()
        starts = not before or before.endswith((".", "!", "?", ":", "\n")) or before.endswith(("\"", "“"))
        return word.capitalize() if starts else word.lower()
    return _CAPS_WORD.sub(fix, text)


def shout_level(text: str) -> float:
    """0 (calm) … 1 (shouting): words in capitals and exclamation marks."""
    words = re.findall(r"[A-Za-z]{2,}", text)
    if not words:
        return 0.0
    caps = sum(1 for w in words if w.isupper() and w not in SPELLED) / len(words)
    bangs = min(text.count("!"), 3) / 3
    return round(min(1.0, 0.7 * min(1.0, caps * 1.5) + 0.4 * bangs), 2)


def speech_text(text: str) -> str:
    """Written-out units and short forms, years as they're said, brackets as pauses, no emoji."""
    t = caps_as_words(years(_EMOJI.sub("", text)))
    for pattern, words in _UNITS + _SHORT:
        t = re.sub(pattern, words, t)
    t = re.sub(r"\s*\(([^()]{1,120})\)\s*", r", \1, ", t)    # (an aside) → a pause either side
    t = re.sub(r",\s*([.!?;:])", r"\1", t)                    # no ", ." left behind
    t = re.sub(r"(,\s*){2,}", ", ", t)
    return " ".join(t.split()).strip(" ,")


def end_kind(text: str) -> str:
    """How a piece ends: a full sentence, a pause (comma), or mid-thought."""
    t = text.rstrip(" \"')]")
    if t.endswith((".", "!", "?")):
        return "sentence"
    if t.endswith((",", ";", ":")):
        return "comma"
    return "none"


# ── The sound ────────────────────────────────────────────────────────────────

def read_wav(path: str) -> Tuple[np.ndarray, int]:
    with wave.open(path, "rb") as w:
        rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError("only 16-bit wav")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return x, rate


def write_wav(path: str, x: np.ndarray, rate: int):
    data = (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data)


def _frame_db(x: np.ndarray, rate: int, ms: int = 10) -> np.ndarray:
    n = max(1, int(rate * ms / 1000))
    frames = len(x) // n
    if frames == 0:
        return np.array([-120.0])
    rms = np.sqrt(np.mean(x[:frames * n].reshape(frames, n) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(rms)


def trim_silence(x: np.ndarray, rate: int, below_db: float = -45.0, keep_ms: int = 25) -> np.ndarray:
    """Step 1: the quiet before the first sound and after the last."""
    db = _frame_db(x, rate)
    loud = np.nonzero(db > below_db)[0]
    if len(loud) == 0:
        return x
    n = int(rate * 0.010)
    keep = int(rate * keep_ms / 1000)
    start = max(0, loud[0] * n - keep)
    end = min(len(x), (loud[-1] + 1) * n + keep)
    return x[start:end]


def _fast_len(n: int) -> int:
    """The next length ≥ n made only of 2s, 3s and 5s: an FFT of a length with a
    big prime factor is many times slower (8 s of speech: 27 ms → ~3 ms each)."""
    best = 1 << (n - 1).bit_length()
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            p = p35
            while p < n:
                p *= 2
            best = min(best, p)
            p35 *= 3
        p5 *= 5
    return best


def soften(x: np.ndarray, rate: int, top_db: float = -4.0, from_hz: float = 5000.0,
           to_hz: float = 8500.0, rumble_hz: float = 70.0) -> np.ndarray:
    """
    Step 2: a gentle shelf — full level up to from_hz, easing down to top_db by
    to_hz (the hiss and buzz small voice models add up there), and nothing below
    rumble_hz. Done on the spectrum (no phase shift), padded so the ends don't wrap.
    """
    if len(x) < 64:
        return x
    pad = _fast_len(len(x) + 2048) - len(x)
    padded = np.concatenate([x, np.zeros(pad, dtype=x.dtype)])
    spec = np.fft.rfft(padded)
    f = np.fft.rfftfreq(len(padded), 1.0 / rate)
    gain_db = np.zeros_like(f)
    ramp = (f > from_hz) & (f < to_hz)
    gain_db[ramp] = top_db * (0.5 - 0.5 * np.cos(np.pi * (f[ramp] - from_hz) / (to_hz - from_hz)))
    gain_db[f >= to_hz] = top_db
    gain = 10 ** (gain_db / 20)
    gain[f < rumble_hz] *= np.clip(f[f < rumble_hz] / rumble_hz, 0, 1) ** 2
    return np.fft.irfft(spec * gain, n=len(padded))[:len(x)].astype(np.float32)


def level(x: np.ndarray, rate: int, target_db: float = TARGET_DB, peak: float = PEAK) -> np.ndarray:
    """Step 3: the voiced parts at target_db, never past the peak."""
    db = _frame_db(x, rate)
    voiced = db[db > -40]
    if len(voiced) == 0:
        return x
    now = 10 * np.log10(np.mean(10 ** (voiced / 10)))
    gain = 10 ** ((target_db - now) / 20)
    top = float(np.max(np.abs(x))) * gain
    if top > peak:
        gain *= peak / top
    return (x * gain).astype(np.float32)


def fade(x: np.ndarray, rate: int, ms: int = FADE_MS) -> np.ndarray:
    """Step 4: rounded edges, so pieces join without a click."""
    n = min(len(x) // 2, int(rate * ms / 1000))
    if n < 2:
        return x
    ramp = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n))).astype(np.float32)
    x = x.copy()
    x[:n] *= ramp
    x[-n:] *= ramp[::-1]
    return x


# ── The vocal chain (owner, 2026-12-09: "sound engineering techniques to improve
# vocal quality") — what a studio does to a recorded voice ─────────────────────

def eq(x: np.ndarray, rate: int, bands) -> np.ndarray:
    """
    Bell-shaped boosts/cuts: bands = [(centre Hz, gain dB, width in octaves)].
    On the spectrum (no phase shift), padded so the ends don't wrap.
    """
    if len(x) < 64 or not bands:
        return x
    pad = _fast_len(len(x) + 2048) - len(x)
    padded = np.concatenate([x, np.zeros(pad, dtype=x.dtype)])
    spec = np.fft.rfft(padded)
    f = np.maximum(np.fft.rfftfreq(len(padded), 1.0 / rate), 1.0)
    gain_db = np.zeros_like(f)
    for centre, gain, width in bands:
        sigma = width / 2.355                         # width = the bell's width at half its height
        gain_db += gain * np.exp(-(np.log2(f / centre) ** 2) / (2 * sigma ** 2))
    return np.fft.irfft(spec * 10 ** (gain_db / 20), n=len(padded))[:len(x)].astype(np.float32)


def de_ess(x: np.ndarray, rate: int, lo: float = 4500.0, hi: float = 10000.0,
           above_db: float = -8.0, most_db: float = 8.0) -> np.ndarray:
    """
    Softens harsh "s" and "sh" sounds only where they happen: in each 23 ms
    slice, if the 4.5–10 kHz band is louder than above_db compared with the
    whole slice, just that band is turned down by the excess (at most most_db).
    Short-time spectrum with overlapping windows, put back together exactly.
    """
    n, hop = 512, 128
    if len(x) < n:
        return x
    window = np.hanning(n).astype(np.float32)
    padded = np.concatenate([np.zeros(n, np.float32), x, np.zeros(n, np.float32)])
    frames = 1 + (len(padded) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    spec = np.fft.rfft(padded[idx] * window, axis=1)
    f = np.fft.rfftfreq(n, 1.0 / rate)
    band = (f >= lo) & (f <= hi)
    power = np.abs(spec) ** 2
    ratio_db = 10 * np.log10((power[:, band].sum(axis=1) + 1e-12) / (power.sum(axis=1) + 1e-12))
    cut_db = np.clip(ratio_db - above_db, 0, most_db)
    spec[:, band] *= (10 ** (-cut_db / 20))[:, None]
    out = np.zeros(len(padded), np.float64)
    norm = np.zeros(len(padded), np.float64)
    frames_back = np.fft.irfft(spec, n=n, axis=1) * window
    # overlap-add, one hop-sized column of slices at a time (np.add.at was most of the time)
    w2 = window ** 2
    for k in range(n // hop):
        part = slice(k * hop, k * hop + frames * hop)
        out[part] += frames_back[:, k * hop:(k + 1) * hop].reshape(-1)
        norm[part] += np.tile(w2[k * hop:(k + 1) * hop], frames)
    out = out / np.maximum(norm, 1e-6)
    return out[n:n + len(x)].astype(np.float32)


def compress(x: np.ndarray, rate: int, threshold_db: float = -26.0, ratio: float = 2.5,
             attack_ms: float = 15.0, release_ms: float = 120.0) -> np.ndarray:
    """
    Evens out the level WITHIN a sentence (loud syllables down a little): above
    threshold_db, every 2.5 dB louder comes out as 1 dB (ratio 2.5). The gain
    follows when it gets louder (attack 15 ms — slow enough that the start of
    each word keeps its bite) and eases back (release 120 ms).
    """
    step = max(1, int(rate * 0.0025))
    frames = len(x) // step
    if frames < 4:
        return x
    rms = np.sqrt(np.mean(x[:frames * step].reshape(frames, step) ** 2, axis=1) + 1e-12)
    level_db = 20 * np.log10(rms)
    want = np.minimum(0.0, (threshold_db - level_db) * (1 - 1 / ratio))      # gain in dB (≤ 0)
    a = np.exp(-step / (rate * attack_ms / 1000))
    r = np.exp(-step / (rate * release_ms / 1000))
    gain = np.empty(frames)
    g = 0.0
    for i in range(frames):                      # ~400 frames a second: quick in a loop
        k = a if want[i] < g else r
        g = k * g + (1 - k) * want[i]
        gain[i] = g
    per_sample = np.interp(np.arange(len(x)), np.arange(frames) * step + step / 2, gain)
    return (x * 10 ** (per_sample / 20)).astype(np.float32)


def warmth(x: np.ndarray, amount: float = 0.15) -> np.ndarray:
    """A touch of soft saturation (as tape or a valve would add): fuller, less thin."""
    if amount <= 0:
        return x
    peak = float(np.max(np.abs(x))) or 1.0
    y = np.tanh(2.0 * x / peak) / np.tanh(2.0) * peak
    return ((1 - amount) * x + amount * y).astype(np.float32)


# ── Cleanup and loudness (the owner's checklist, 2026-12-09: high-pass first,
# noise gate before compression, compress then de-ess, limit at −1 dB,
# normalise loudness to a standard — podcasts use −16 LUFS) ──────────────────

def high_pass(x: np.ndarray, rate: int, hz: float = 80.0) -> np.ndarray:
    """Nothing useful in a voice below 80 Hz: cut it (steep, 24 dB an octave), so
    rumble can't push the compressor."""
    if len(x) < 64:
        return x
    pad = _fast_len(len(x) + 2048) - len(x)
    padded = np.concatenate([x, np.zeros(pad, dtype=x.dtype)])
    spec = np.fft.rfft(padded)
    f = np.maximum(np.fft.rfftfreq(len(padded), 1.0 / rate), 1e-3)
    spec *= 1.0 / np.sqrt(1.0 + (hz / f) ** 8)
    return np.fft.irfft(spec, n=len(padded))[:len(x)].astype(np.float32)


def gate(x: np.ndarray, rate: int, below_db: float = -50.0, range_db: float = 15.0) -> np.ndarray:
    """
    Noise gate (gentle — a downward expander): the faint hiss between words
    (frames quieter than below_db) is turned down by up to range_db, smoothly,
    so the compressor after it can't lift it. Speech itself is untouched.
    """
    step = max(1, int(rate * 0.005))
    frames = len(x) // step
    if frames < 4:
        return x
    db = 20 * np.log10(np.sqrt(np.mean(x[:frames * step].reshape(frames, step) ** 2, axis=1)) + 1e-9)
    want = -np.clip((below_db - db) * 1.5, 0, range_db)                  # 1.5 dB down per dB under
    smooth = np.convolve(want, np.ones(5) / 5, mode="same")              # 25 ms: no chatter
    gain = np.interp(np.arange(len(x)), np.arange(frames) * step + step / 2, smooth)
    return (x * 10 ** (gain / 20)).astype(np.float32)


def loudness(x: np.ndarray, rate: int) -> float:
    """
    Integrated loudness in LUFS (ITU-R BS.1770): K-weighting (low cut at ~40 Hz,
    +4 dB above ~1.5 kHz, as the ear hears), 400 ms blocks overlapping by 75 %,
    gated at −70 LUFS and then 10 LU under the average. Short pieces: one block.
    """
    if len(x) == 0:
        return -70.0
    size = _fast_len(len(x) + 1024)
    spec = np.fft.rfft(np.concatenate([x, np.zeros(size - len(x), x.dtype)]))
    f = np.maximum(np.fft.rfftfreq(size, 1.0 / rate), 1e-3)
    k_db = 4.0 / (1.0 + (1500.0 / f) ** 2) - 10 * np.log10(1.0 + (38.0 / f) ** 4)
    y = np.fft.irfft(spec * 10 ** (k_db / 20), n=size)[:len(x)]
    block, hop = int(rate * 0.4), int(rate * 0.1)
    if len(y) <= block:
        blocks = np.array([np.mean(y ** 2)])
    else:
        idx = np.arange(block)[None, :] + hop * np.arange(1 + (len(y) - block) // hop)[:, None]
        blocks = np.mean(y[idx] ** 2, axis=1)
    lufs = -0.691 + 10 * np.log10(blocks + 1e-12)
    kept = blocks[lufs > -70]
    if len(kept) == 0:
        return -70.0
    relative = -0.691 + 10 * np.log10(np.mean(kept)) - 10
    kept = blocks[(lufs > -70) & (lufs > relative)]
    return float(-0.691 + 10 * np.log10(np.mean(kept) + 1e-12)) if len(kept) else -70.0


TARGET_LUFS = -16.0


def normalise(x: np.ndarray, rate: int, target: float = TARGET_LUFS) -> np.ndarray:
    """Every piece at the same loudness (−16 LUFS, the podcast standard)."""
    now = loudness(x, rate)
    if now <= -69:
        return x
    return (x * 10 ** ((target - now) / 20)).astype(np.float32)


def limit(x: np.ndarray, rate: int, ceiling: float = PEAK, release_ms: float = 50.0) -> np.ndarray:
    """
    The last safety step: peaks never past −1 dB. Only the peaks are turned
    down (gain reaches its lowest 1.5 ms ahead of a peak, then recovers over
    release_ms) — the rest of the sound keeps its level.
    """
    over = np.abs(x) > ceiling
    if not over.any():
        return x
    need = np.minimum(1.0, ceiling / np.maximum(np.abs(x), 1e-9))
    look = max(1, int(rate * 0.0015))
    # Step 1: the lowest gain needed anywhere in the next/previous 1.5 ms
    padded = np.concatenate([np.ones(look), need, np.ones(look)])
    windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * look + 1)
    g = windows.min(axis=1)
    # Step 2: recover slowly after each peak
    r = np.exp(-1.0 / (rate * release_ms / 1000))
    out = np.empty_like(g)
    cur = 1.0
    for i in range(0, len(g), 64):                   # in blocks: quick enough, smooth enough
        target = float(g[i:i + 64].min())
        cur = target if target < cur else cur * r ** 64 + target * (1 - r ** 64)
        out[i:i + 64] = np.minimum(g[i:i + 64], cur)
    y = x * out
    return np.clip(y, -ceiling, ceiling).astype(np.float32)


# What each "Voice sound" choice runs (Settings › Voice)
SOUNDS = {
    "plain": "As Piper makes it (still trimmed, levelled and evenly spaced)",
    "clean": "Clean (softer harsh edges)",
    "studio": "Studio (EQ, compression, de-esser)",
}
# (A small-room reverb was tried and taken out — owner, 2026-12-09: "not a fan of that
# reverb and room effect". A saved "room" plays as studio.)
STUDIO_EQ = [(300, -2.5, 1.2),       # less "boxy" / muddy (200–400 Hz)
             (3500, 2.0, 1.4),       # presence: words come forward (not so much it's tiring)
             (10800, -1.0, 1.0)]     # a little less hiss at the very top (Piper stops at 11 kHz:
                                     # there's no "air" band above it to lift)


SHOUT_DB = 5.0          # a shouted piece this much louder than calm speech…
SHOUT_PITCH = 0.05      # …and this much higher and quicker (5 %, about a semitone)


def shout(x: np.ndarray, level: float) -> np.ndarray:
    """Higher and quicker for a shout: played back a little faster (resampled)."""
    if level <= 0 or len(x) < 64:
        return x
    k = 1.0 + SHOUT_PITCH * level
    pos = np.arange(0, len(x) - 1, k)
    return np.interp(pos, np.arange(len(x)), x).astype(np.float32)


def polish(x: np.ndarray, rate: int, smooth: bool = True, ends: str = "sentence",
           sound: str = None, pauses: dict = None, lead: float = 0.0, loud: float = 0.0) -> np.ndarray:
    """
    sound: "plain" | "clean" | "studio" (None: "clean" if smooth else "plain").
    A studio's order:
      trim → high-pass 80 Hz → noise gate → (soften) → EQ → compress → de-ess
      → warmth → loudness −16 LUFS → limiter −1 dB → fades → the pause
    """
    sound = sound or ("clean" if smooth else "plain")
    if sound not in SOUNDS:
        sound = "studio"
    studio = sound == "studio"
    x = trim_silence(x, rate)
    x = high_pass(x, rate)
    if studio:
        x = gate(x, rate)
    if sound == "clean":
        x = soften(x, rate)
    elif studio:
        x = soften(x, rate, top_db=-2.0)          # the de-esser does the rest
        x = eq(x, rate, STUDIO_EQ)
        x = compress(x, rate)
        x = de_ess(x, rate)
        x = warmth(x)
    pause_n = int(rate * (pauses or PAUSE_AFTER).get(ends, 0.1))     # a character's own pauses, if given
    # a shouted piece (loud 0…1, shout_level): louder, a little higher and quicker
    x = shout(x, loud)
    x = limit(normalise(x, rate, TARGET_LUFS + SHOUT_DB * loud), rate)
    x = fade(x, rate)
    return np.concatenate([np.zeros(int(rate * lead), dtype=np.float32), x, np.zeros(pause_n, dtype=np.float32)])


def polish_file(path: str, smooth: bool = True, ends: str = "sentence", sound: str = None,
                pauses: dict = None, lead: float = 0.0, loud: float = 0.0) -> bool:
    """The wav Piper wrote, polished in place. False (file untouched) if it can't be read."""
    try:
        x, rate = read_wav(path)
    except Exception:
        return False
    if len(x) == 0:
        return False
    write_wav(path, polish(x, rate, smooth, ends, sound, pauses, lead, loud), rate)
    return True
