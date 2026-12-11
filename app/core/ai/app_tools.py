"""
The AI using the app (roadmap item 6) — the plain commands, caught by fixed
patterns before any model is asked. Exact, instant, and they work on low power,
on the smallest models and with no AI at all. No Qt.

Reading (just does it):
  sums                "what's 12 x 7", "15% of 200", "(3+4)*2"
  units               "convert 5 miles to km", "how many cups in a litre"
  sky                 "when's sunset?", "how much daylight is left?", "moon phase"
  map                 "how far is Errigal?", "which way is the old mill?",
                      "nearest water", "how high am I?"
Writing (when asked plainly; every one can be undone):
  skills bank         "who knows first aid?", "does anyone speak Spanish?", "what is Mary's
                      emergency contact?" (from the people cards)
  people cards        "take note that John's carrying capacity is 80 kg",
                      "note that Mary is allergic to nuts" (no card → offers to make one)
  journal             "log that we found a spring by the old mill"
  waypoints           "save this spot as camp"

handle(text, AppContext) → ToolResult or None (None = not a command: the normal
answer). Each tool is a plain function using the same code the pages use.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple


@dataclass
class AppContext:
    where: Callable[[], Optional[Tuple[float, float]]] = lambda: None
    map_engine: object = None
    people: object = None                  # core.you.people.People
    journal: object = None                 # core.you.journal.Journal
    waypoints: object = None               # core.app.waypoints.Waypoints
    day: Callable[[], int] = lambda: 0
    place: Callable[[], str] = lambda: ""
    weather: Callable[[], str] = lambda: ""
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)


@dataclass
class ToolResult:
    kind: str                              # say | calc | units | sky | map | person | journal | waypoint
    reply: str                             # what's said in the chat
    undo: Optional[Callable[[], str]] = None            # → what to say after undoing
    offer: Optional[Tuple[str, Callable[[], "ToolResult"]]] = None   # (button words, do it)
    wrote: bool = False                    # it changed something (Undo shown)


NO_PLACE = ("I don't know where you are yet — on the Map, tap your spot and choose "
            "\"This is where I am\".")


# ── Reading: sums ────────────────────────────────────────────────────────────

_SUM = re.compile(r"^\s*(?:what(?:'s| is)|calculate|work out|how much is|whats)?\s*"
                  r"(?P<expr>[-+*/^×÷x().,%\d\s]*\d[-+*/^×÷x().,%\d\s]*(?:of\s*[\d.,]+)?)\s*[?=!.]*\s*$", re.I)


# ── Saying a line exactly ──────────────────────────────────────────────────
#
# Owner, 2026-12-11: asked the PDA voice to say "Emergency, starvation imminent.
# Seek calorie intake immediately." — the model added its own lines and then
# looped for a screen. A line in quotes after "say" is said exactly, in the
# current voice, without the model.

_SAY = re.compile(r"^\s*(?:(?:can|could|would) you\s+|please\s+)?(?:say|repeat(?: after me)?|read out|"
                  r"read this(?: out)?)\b\s*(?:this|these|the line|the lines)?\s*[:,]?\s*(?P<rest>[\"“”‘’'].*)$",
                  re.I | re.S)
_QUOTED = re.compile(r"[\"“”]+([^\"“”]+?)[\"“”]+|(?<![A-Za-z])'([^']+?)'(?![A-Za-z])")


def say_this(text: str) -> Optional[ToolResult]:
    m = _SAY.match(text or "")
    if not m:
        return None
    lines = [" ".join((a or b).split()) for a, b in _QUOTED.findall(m.group("rest"))]
    lines = [line for line in lines if re.search(r"\w", line)]
    if not lines:
        return None
    return ToolResult("say", "\n".join(lines))


def calculate(text: str) -> Optional[ToolResult]:
    m = _SUM.match(text or "")
    if not m:
        return None
    raw = m.group("expr").strip()
    if not re.search(r"[-+*/^×÷x%]|\bof\b", raw) or re.fullmatch(r"[\d.,\s]+", raw):
        return None                                       # just a number, not a sum
    expr = raw.replace("×", "*").replace("÷", "/")
    expr = re.sub(r"(?<=\d),(?=\d{3}\b)", "", expr)      # 1,200 → 1200
    expr = re.sub(r"(?<=[\d)])\s*x\s*(?=[\d(])", "*", expr, flags=re.I)
    expr = re.sub(r"([\d.]+)\s*%\s*of\s*([\d.]+)", r"(\1/100*\2)", expr, flags=re.I)
    from core.app import calc
    try:
        value = calc.evaluate(expr)
    except Exception:
        return None
    shown = raw.replace("*", "×").strip()
    return ToolResult("calc", f"{shown} = {calc.fmt(value)}")


# ── Reading: units ───────────────────────────────────────────────────────────

_UNIT_NAMES = {
    "length": {"mm": ["mm", "millimetre", "millimeter"], "cm": ["cm", "centimetre", "centimeter"],
               "m": ["m", "metre", "meter"], "km": ["km", "kilometre", "kilometer", "k"],
               "in": ["in", "inch", "inches"], "ft": ["ft", "foot", "feet"], "yd": ["yd", "yard"],
               "mile": ["mile", "mi"], "nautical mile": ["nautical mile", "nm"]},
    "weight": {"g": ["g", "gram", "gramme"], "kg": ["kg", "kilo", "kilogram", "kilogramme"],
               "tonne": ["tonne", "ton"], "oz": ["oz", "ounce"], "lb": ["lb", "lbs", "pound"],
               "stone": ["stone", "st"]},
    "volume": {"ml": ["ml", "millilitre", "milliliter"], "l": ["l", "litre", "liter"],
               "tsp": ["tsp", "teaspoon"], "tbsp": ["tbsp", "tablespoon"], "cup": ["cup"],
               "fl oz": ["fl oz", "fluid ounce"], "pint (UK)": ["pint", "pint uk", "uk pint"],
               "pint (US)": ["us pint", "pint us"], "gallon (UK)": ["gallon", "gallon uk", "uk gallon"],
               "gallon (US)": ["us gallon", "gallon us"]},
    "area": {"m²": ["square metre", "square meter", "m2", "sq m"], "hectare": ["hectare", "ha"],
             "acre": ["acre"], "km²": ["square kilometre", "km2", "sq km"], "ft²": ["square foot", "sq ft"]},
    "speed": {"km/h": ["km/h", "kph", "kmh"], "m/s": ["m/s"], "mph": ["mph"], "knot": ["knot", "kt"]},
    "temperature": {"°C": ["c", "°c", "celsius", "centigrade", "degrees c"],
                    "°F": ["f", "°f", "fahrenheit", "degrees f"], "K": ["kelvin"]},
}


def _unit(word: str):
    w = (word or "").strip().lower().rstrip(".")
    for kind, units in _UNIT_NAMES.items():
        for unit, names in units.items():
            for n in names:
                if w == n or w == n + "s" or w == n + "es" or (n.endswith("ch") and w == n + "es"):
                    return kind, unit
    if w in ("metres", "meters", "feet", "inches", "litres", "liters"):
        return _unit(w[:-1] if not w.endswith("es") else w[:-2])
    return None


_CONVERT = re.compile(r"^\s*(?:convert\s+|what(?:'s| is)\s+)?(?P<n>-?[\d.,]+)\s*(?P<a>[a-z°/²\s]+?)\s+"
                      r"(?:to|in|into|as)\s+(?P<b>[a-z°/²\s]+?)\s*\??\s*$", re.I)
_HOW_MANY = re.compile(r"^\s*how many\s+(?P<b>[a-z°/²\s]+?)\s+(?:in|are in|is in)\s+(?:a|an|one|1)?\s*"
                       r"(?P<a>[a-z°/²\s]+?)\s*\??\s*$", re.I)


def convert_units(text: str) -> Optional[ToolResult]:
    from core.app import calc
    m = _CONVERT.match(text or "")
    n = None
    if m:
        try:
            n = float(m.group("n").replace(",", ""))
        except ValueError:
            return None
    else:
        m = _HOW_MANY.match(text or "")
        if not m:
            return None
        n = 1.0
    a, b = _unit(m.group("a")), _unit(m.group("b"))
    if not a or not b or a[0] != b[0]:
        return None
    value = calc.convert(n, a[0], a[1], b[1])
    return ToolResult("units", f"{calc.fmt(n)} {a[1]} = {calc.fmt(round(value, 4))} {b[1]}")


# ── Reading: the sky ─────────────────────────────────────────────────────────

_SKY = re.compile(r"\b(sunset|sunrise|sun (?:go(?:es)? down|set|rise|come up)|get(?:s|ting)? (?:dark|light)|"
                  r"daylight|first light|last light|dusk|dawn|moon(?: phase)?|full moon|new moon)\b", re.I)
_QUESTIONISH = re.compile(r"\?|\b(when|what time|how much|how long|is it|what's|what is|tonight|today)\b", re.I)


_STARS = re.compile(r"\b(?:what(?:'s| is| are)? (?:up )?in the (?:night )?sky|which planets|what planets|"
                    r"planets? (?:are |is )?(?:up|visible|out)|what stars|which stars|find north (?:at night|by the "
                    r"stars)|north star|pole star|southern cross)\b", re.I)


def stars_now(text: str, ctx: AppContext) -> Optional[ToolResult]:
    """'What planets are up?', 'how do I find north by the stars?' (core/app/stars)."""
    if not _STARS.search(text or "") or len(text.split()) > 16:
        return None
    here = ctx.where()
    if not here:
        return ToolResult("sky", NO_PLACE)
    from core.app import stars
    now = ctx.now()
    up = stars.whats_up(now, here[0], here[1])
    if re.search(r"north|south|pole star|southern cross", text, re.I):
        return ToolResult("sky", stars.find_south_pole_or_north(now, here[0], here[1]))
    if re.search(r"planet", text, re.I):
        up = [b for b in up if b.kind in ("planet", "moon")]
        if not up:
            return ToolResult("sky", "No planets are above the horizon right now.")
    lead = {"day": "The sun is up, so only the moon or Venus may show. ",
            "twilight": "It's twilight; the brightest show first. ", "dark": ""}[stars.darkness(now, *here)]
    if not up:
        return ToolResult("sky", lead + "Nothing bright is above the horizon right now.")
    return ToolResult("sky", lead + "Up now: " + "; ".join(b.words() for b in up[:6]) +
                      ". Tools › Night sky has the chart.")


def sky_now(text: str, ctx: AppContext) -> Optional[ToolResult]:
    if not (_SKY.search(text or "") and _QUESTIONISH.search(text or "")) or len(text.split()) > 14:
        return None
    from core.app import sky
    now = ctx.now()
    if re.search(r"\bmoon\b", text, re.I):
        mo = sky.moon(now)
        return ToolResult("sky", f"{mo.name}, {mo.lit * 100:.0f}% lit.")
    here = ctx.where()
    if not here:
        return ToolResult("sky", NO_PLACE)
    left, times = sky.daylight_words(here[0], here[1], now)
    return ToolResult("sky", f"{left}. {times}.")


# ── Reading: the map ─────────────────────────────────────────────────────────

_FAR = re.compile(r"^\s*(?:how far(?: away)? is(?: it to)?|how far to|how far away is|distance to|"
                  r"which way is|what direction is|which direction is|how do i get to|"
                  r"how long (?:to walk|would it take(?: me)?(?: to walk)?) to)\s+(?:the\s+)?(?P<p>.+?)"
                  r"(?:\s+from here)?\s*\??\s*$", re.I)
_WATER = re.compile(r"\b(?:nearest|closest|where(?:'s| is) the (?:nearest|closest))\s+"
                    r"(?:fresh\s+)?(?:water|spring|stream|river|well|lake)\b", re.I)
_HEIGHT = re.compile(r"\b(?:how high am i|how high are we|height here|elevation here|"
                     r"what(?:'s| is) (?:the|my) (?:height|elevation|altitude))\b", re.I)


def map_lookup(text: str, ctx: AppContext) -> Optional[ToolResult]:
    from core.app import waypoints as wp
    m = _FAR.match(text or "")
    if m and ctx.map_engine is not None:
        here = ctx.where()
        if not here:
            return ToolResult("map", NO_PLACE)
        name = m.group("p").strip(" .?!")
        try:
            found = ctx.map_engine.search_locations(name, limit=1, near=here)
        except Exception:
            found = []
        if not found:
            return ToolResult("map", f"I can't find \"{name}\" on the map.")
        loc = found[0]
        r = wp.route(here[0], here[1], loc.lat, loc.lon)
        return ToolResult("map", f"{loc.name}: {wp.describe(r)}.")
    if _WATER.search(text or "") and ctx.map_engine is not None:
        here = ctx.where()
        if not here:
            return ToolResult("map", NO_PLACE)
        marks = [x for x in ctx.map_engine.nearby_landmarks(here[0], here[1], 15, 12) if x["kind"] == "water"]
        if not marks:
            return ToolResult("map", "There's no water marked on the map within 30 km of you.")
        w = marks[0]
        dist = f"{w['km'] * 1000:.0f} m" if w["km"] < 1 else f"{w['km']:.1f} km"
        return ToolResult("map", f"The nearest water on the map: {w['name']} ({w['what']}), {dist} {w['toward']}.")
    if _HEIGHT.search(text or ""):
        here = ctx.where()
        if not here:
            return ToolResult("map", NO_PLACE)
        from core.app.map_heights import height_at
        h = height_at(here[0], here[1])
        if h is None:
            return ToolResult("map", "There's no height data for where you are (Settings › Updates › This copy › Map).")
        return ToolResult("map", f"About {h:,} m above sea level where you are (from the map's height data).")
    return None


# ── Writing: people cards ────────────────────────────────────────────────────

_ASK_TO_NOTE = re.compile(r"^\s*(?:please\s+)?(?:take (?:a )?note(?: of this)?|make a note|note|remember|"
                          r"write down|record|put down|add)(?:\s+(?:that|this))?[:,]?\s+", re.I)
_FIELD_WORDS = {
    "carrying capacity": ["carrying capacity", "carry capacity", "carrying limit", "max carry", "load"],
    "blood type": ["blood type", "blood group"],
    "allergies": ["allergy", "allergies"],
    "conditions": ["condition", "conditions", "illness", "illnesses"],
    "medications": ["medication", "medications", "meds", "medicine", "medicines"],
    "skills": ["skill", "skills", "trade", "job"],
    "relation": ["relation", "relationship"],
    "certifications": ["certification", "certifications", "cert", "certs", "certificate", "certificates",
                       "qualification", "qualifications", "licence", "licences", "license", "licenses"],
    "languages": ["language", "languages", "lingo"],
    "tools": ["tool", "tools", "software", "equipment", "machine", "machines"],
    "clearance": ["clearance", "access level", "security level"],
    "emergency contact": ["emergency contact", "contact", "next of kin", "phone", "phone number", "number"],
    "availability": ["availability", "hours", "shift", "schedule"],
}
_NOT_NAMES = {"i", "we", "my", "our", "you", "it", "this", "that", "the", "he", "she", "they", "there"}


def _field(words: str) -> str:
    w = words.strip().lower()
    for key, names in _FIELD_WORDS.items():
        if w in names:
            return key
    return ""


def _person_note(rest: str):
    """(name, field, value) from what follows "take note that …", or None."""
    rest = rest.strip().rstrip(".!")
    pats = [
        (r"(?P<name>[A-Za-z][\w-]*)(?:'s|’s|s')\s+(?P<field>[a-z ]{2,30}?)\s+(?:is|are|=|:)\s+(?P<value>.+)", None),
        (r"(?P<name>[A-Za-z][\w-]*) is allergic to (?P<value>.+)", "allergies"),
        (r"(?P<name>[A-Za-z][\w-]*) (?:takes|is on|needs) (?P<value>.+)", "medications"),
        (r"(?P<name>[A-Za-z][\w-]*) can carry (?:up to )?(?P<value>.+)", "carrying capacity"),
        (r"(?P<name>[A-Za-z][\w-]*) (?:speaks|can speak) (?P<value>.+)", "languages"),
        (r"(?P<name>[A-Za-z][\w-]*) (?:is certified in|has a certificate in|is qualified in|has (?:a|an|the) "
         r"(?P<kind>licence|license|certificate|qualification) (?:in|for)) (?P<value>.+)", "certifications"),
        (r"(?P<name>[A-Za-z][\w-]*) (?:can use|uses|can operate|can run) (?P<value>.+)", "tools"),
        (r"(?P<name>[A-Za-z][\w-]*) (?:knows|can do|is good at|is skilled at|knows how to) (?P<value>.+)", "skills"),
        (r"(?P<name>[A-Za-z][\w-]*) has (?P<value>.+)", "notes"),
    ]
    for pat, fixed in pats:
        m = re.fullmatch(pat, rest, re.I)
        if not m or m.group("name").lower() in _NOT_NAMES:
            continue
        if fixed:
            key, value = fixed, m.group("value")
            if fixed == "notes":
                value = "has " + value
            elif fixed in ("tools", "skills", "certifications", "languages"):
                value = re.sub(r"^(?:a|an|the)\s+", "", value.strip(), flags=re.I)   # "a table saw" → table saw
        else:
            key = _field(m.group("field"))
            value = m.group("value") if key else f"{m.group('field').strip()}: {m.group('value')}"
            key = key or "notes"
        return m.group("name"), key, value.strip()
    return None


def note_on_person(text: str, ctx: AppContext) -> Optional[ToolResult]:
    if ctx.people is None:
        return None
    m = _ASK_TO_NOTE.match(text or "")
    if not m:
        return None
    got = _person_note(text[m.end():])
    if not got:
        return None
    name, key, value = got
    person = ctx.people.get(name)
    if person is None:
        def make() -> ToolResult:
            ctx.people.add(name.strip().title() if name.islower() else name.strip())
            done = _set_on_card(ctx, ctx.people.get(name).name, key, value, made=True)
            return done
        return ToolResult("person", f"There's no card for {name} yet.",
                          offer=(f"Make {name}'s card and save it", make))
    return _set_on_card(ctx, person.name, key, value)


def _set_on_card(ctx: AppContext, name: str, key: str, value: str, made: bool = False) -> ToolResult:
    """Step 1: keep the card as it was (for Undo). Step 2: set the field. Step 3: say what was saved."""
    path = ctx.people.path_for(name)
    before = path.read_text(encoding="utf-8") if path.exists() and not made else None
    ctx.people.set_field(name, key, value)

    def undo() -> str:
        if before is None:
            ctx.people.delete(name)
            return f"Undone — {name}'s card is gone again."
        path.write_text(before, encoding="utf-8")
        return f"Undone — {name}'s card is as it was."
    what = "notes" if key == "notes" else key
    lead = f"Made {name}'s card. Saved" if made else f"Saved to {name}'s card"
    return ToolResult("person", f"{lead}: {what} — {value}.", undo=undo, wrote=True)


# ── Reading: the skills bank (owner's spec, 2026-12-11) ──────────────────────

def who_knows(text: str, ctx: AppContext) -> Optional[ToolResult]:
    """"Who knows first aid?", "does anyone speak Spanish?", "who can use a table saw?" — from the cards."""
    if ctx.people is None:
        return None
    from core.you.people import skill_asked, wants_skills
    if not wants_skills(text) or ctx.people.count() == 0:
        return None
    what = skill_asked(text)
    if not what:
        return None
    found = [(p, ctx.people.skill_matches(p, what)) for p in ctx.people.all()]
    found = [(p, m) for p, m in found if m]
    if not found:
        return ToolResult("person", f"Nobody's people card lists {what}. (Add it to a card on You › People, or "
                                    f"say \"note that Mary can {what}\".)")
    listed = ", ".join(f"{p.name} ({', '.join(m)})" for p, m in found)
    return ToolResult("person", f"From the people cards: {listed}.")


_CARD_ASK = re.compile(r"^\s*(?:what(?:'s| is| are)|whats|tell me|show me|list)\s+(?P<name>[A-Za-z][\w-]*)(?:'s|’s|s')\s+"
                       r"(?P<field>[a-z ]{2,30}?)\s*\??\s*$", re.I)


def card_lookup(text: str, ctx: AppContext) -> Optional[ToolResult]:
    """"What is Mary's emergency contact?", "what are John's languages?" — straight from the card."""
    if ctx.people is None:
        return None
    m = _CARD_ASK.match(text or "")
    if not m or m.group("name").lower() in _NOT_NAMES:
        return None
    key = _field(m.group("field"))
    person = ctx.people.get(m.group("name"))
    if not key or person is None:
        return None
    value = person.get(key)
    shown = ", ".join(value) if isinstance(value, list) else value
    label = key if key != "emergency contact" else "emergency contact"
    if not shown:
        return ToolResult("person", f"{person.name}'s card has no {label} yet.")
    return ToolResult("person", f"{person.name}'s {label}: {shown}.")


# ── Writing: the journal ─────────────────────────────────────────────────────

_LOG = re.compile(r"^\s*(?:please\s+)?(?:log|journal|write in (?:my|the) journal|add to (?:my|the) journal|"
                  r"note in (?:my|the) journal|put in (?:my|the) journal|make a journal entry)"
                  r"(?:\s+(?:that|this))?[:,]?\s+(?P<text>.{3,})$", re.I | re.S)


def log_entry(text: str, ctx: AppContext) -> Optional[ToolResult]:
    if ctx.journal is None:
        return None
    m = _LOG.match(text or "")
    if not m:
        return None
    words = m.group("text").strip()
    words = words[0].upper() + words[1:]
    if not re.search(r"[.!?]$", words):
        words += "."
    e = ctx.journal.add(words, day=ctx.day() or 0, place=ctx.place() or "", weather=ctx.weather() or "",
                        where=ctx.where())

    def undo() -> str:
        ctx.journal.delete(e.id)
        return "Undone — that journal entry is gone."
    return ToolResult("journal", f"Logged in your journal ({e.meta()}): {words}", undo=undo, wrote=True)


# ── Writing: waypoints ───────────────────────────────────────────────────────

_SPOT = re.compile(r"^\s*(?:please\s+)?(?:save|mark|remember|store)\s+(?:this|my|our|the current|here|where i am|"
                   r"where we are)(?:\s+(?:spot|place|location|position|point))?\s+(?:as|called)\s+"
                   r"(?:a |the )?[\"']?(?P<name>[^\"']{1,40}?)[\"']?\s*[.!]?\s*$", re.I)


def save_spot(text: str, ctx: AppContext) -> Optional[ToolResult]:
    m = _SPOT.match(text or "")
    if not m:
        return None
    here = ctx.where()
    if not here:
        return ToolResult("waypoint", NO_PLACE)
    from core.app import waypoints as wp
    store = ctx.waypoints or wp.Waypoints()
    name = m.group("name").strip()
    wid = store.add(name[0].upper() + name[1:], here[0], here[1])

    def undo() -> str:
        store.delete(wid)
        return f"Undone — the waypoint \"{name}\" is gone."
    return ToolResult("waypoint", f"Saved a waypoint here: {name} ({here[0]:.5f}, {here[1]:.5f}).",
                      undo=undo, wrote=True)


# ── All of them ──────────────────────────────────────────────────────────────

ORDER: List[Callable] = [
    lambda t, c: say_this(t),
    lambda t, c: note_on_person(t, c), lambda t, c: log_entry(t, c), lambda t, c: save_spot(t, c),
    lambda t, c: who_knows(t, c), lambda t, c: card_lookup(t, c),
    lambda t, c: calculate(t), lambda t, c: convert_units(t), lambda t, c: stars_now(t, c),
    lambda t, c: sky_now(t, c),
    lambda t, c: map_lookup(t, c),
]


def handle(text: str, ctx: AppContext) -> Optional[ToolResult]:
    """The first tool that recognises the message, or None (answer it the normal way)."""
    if not text or len(text) > 400:
        return None
    for tool in ORDER:
        try:
            got = tool(text, ctx)
        except Exception:
            got = None
        if got is not None:
            return got
    return None
