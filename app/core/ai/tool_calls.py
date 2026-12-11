"""
The AI using the app by itself (roadmap item 6, part 2; owner 2026-12-10:
"finish item 1"). No Qt.

The fixed patterns (core/ai/app_tools.py) still answer the plain commands
first — instantly, with no model. Everything else goes to the speaker WITH a
list of the app's tools (Ollama's tool calling): when a question needs one
("roughly how long to walk to the lake from here, and will it be dark by
then?"), the model asks for it, the app runs it, and the model answers from
what came back.

Reading tools (just run): calculate, convert_units, distance_to, nearest_water,
height_here, find_place, sun_and_daylight, moon, night_sky, weather_here,
what_to_plant, search_journal, person_card, study_notes, run_python (only
with the sandbox on in Settings).
Writing tools (each can be undone from the chat): note_on_person,
add_journal_entry, save_waypoint.

specs(allow_write, allow_python) → the "tools" list for /api/chat
run(name, args, ctx)             → Outcome(text for the model, write, label)
Outcome.write is an app_tools.ToolResult when something was saved (Undo).
"""

import json
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from core.ai import app_tools
from core.ai.app_tools import AppContext, NO_PLACE, ToolResult

MAX_ROUNDS = 3                 # tool → answer → tool…: at most this many asks per reply
MAX_RESULT_CHARS = 1500        # what goes back to the model from one tool


def _fn(name: str, description: str, props: Dict = None, required: List[str] = ()) -> Dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props or {}, "required": list(required)}}}


def _s(description: str) -> Dict:
    return {"type": "string", "description": description}


READ = [
    _fn("calculate", "Work out a sum exactly (never do arithmetic in your head).",
        {"expression": _s("e.g. (12*7)+3, 15% of 200, sqrt(2)")}, ["expression"]),
    _fn("convert_units", "Convert an amount between units (length, weight, volume, temperature…).",
        {"amount": {"type": "number"}, "from_unit": _s("e.g. miles"), "to_unit": _s("e.g. km")},
        ["amount", "from_unit", "to_unit"]),
    _fn("distance_to", "Distance, direction, climb and walking time from where they are to a place on the map.",
        {"place": _s("a place name, peak, lake, spring or saved waypoint")}, ["place"]),
    _fn("nearest_water", "The nearest water marked on the map (springs, wells, streams, lakes) from where they are."),
    _fn("height_here", "Height above sea level where they are."),
    _fn("find_place", "Look a place up on the map: what and where it is.",
        {"name": _s("the place name")}, ["name"]),
    _fn("sun_and_daylight", "Sunrise, sunset and how much daylight is left today where they are."),
    _fn("moon", "Tonight's moon phase and how much of it is lit."),
    _fn("night_sky", "Which bright stars and planets are up now, and how to find north (or south) by the stars."),
    _fn("weather_here", "The usual weather for this time of year where they are, frost risk, and any weather "
                        "they reported (not a forecast)."),
    _fn("what_to_plant", "What can be sown or planted outside (or started indoors) this month where they are."),
    _fn("search_journal", "Search their journal: what happened, when and where.",
        {"query": _s("what to look for, e.g. water, the old mill")}, ["query"]),
    _fn("person_card", "Read a person's card in their group: relation, skills, certifications, languages, tools, "
                       "allergies, conditions, medications, blood type, carrying capacity, availability, clearance, "
                       "emergency contact, notes.",
        {"name": _s("the person's name")}, ["name"]),
    _fn("who_knows", "Who in their group has a skill, certification, language or tool (from the people cards).",
        {"skill": _s("what to look for, e.g. first aid, Spanish, welding, chainsaw")}, ["skill"]),
    _fn("study_notes", "The notes you wrote while studying a subject (theory, formulas, examples, pitfalls).",
        {"question": _s("what you need from them")}, ["question"]),
]
PYTHON = _fn("run_python", "Run a short Python program in the sandbox and get what it printed "
                           "(for calculations too long for calculate). No network, no files outside its folder.",
             {"code": _s("the whole program; print the answer")}, ["code"])
WRITE = [
    _fn("note_on_person", "Save something to a person's card. ONLY when they ask you to note, save or remember it.",
        {"name": _s("the person's name"),
         "field": {"type": "string", "enum": ["relation", "skills", "allergies", "conditions", "medications",
                                              "blood type", "carrying capacity", "notes"]},
         "value": _s("what to save")}, ["name", "field", "value"]),
    _fn("add_journal_entry", "Write an entry in their journal. ONLY when they ask you to log or journal something.",
        {"text": _s("the entry, in their words")}, ["text"]),
    _fn("save_waypoint", "Save where they are now as a named waypoint. ONLY when they ask you to save or mark it.",
        {"name": _s("the waypoint's name")}, ["name"]),
]

# Told to the model once, with the tools (in the system prompt, so it's cached)
GUIDE = ("You can use the app's tools. Use one when the answer depends on their location, the map, the sky, "
         "the weather, their journal, their group's cards, your study notes, or exact arithmetic — not for "
         "things you can answer from the conversation or the library text you were given. Never state a "
         "time (sunset, daylight), distance, direction, height, temperature or anything about their "
         "surroundings or people unless a tool told you; if a question has several parts, use a tool for "
         "each part that needs one before answering. Never invent a tool's result. Only use a tool that "
         "saves something when they asked for it to be saved. After a tool, answer in your own words, "
         "without saying which tool you used.")


def specs(allow_write: bool = True, allow_python: bool = False) -> List[Dict]:
    out = list(READ)
    if allow_python:
        out.append(PYTHON)
    if allow_write:
        out += WRITE
    return out


def tools_note(record: Optional[List[Dict]], chars: int = 300) -> str:
    """The tools an earlier answer used, as the model sees that answer later
    ("and how long back?" starts from what the map said)."""
    if not record:
        return ""
    lines = [f"{r.get('name')}({', '.join(f'{k}={v}' for k, v in (r.get('args') or {}).items())}) → "
             f"{str(r.get('result', ''))[:chars]}" for r in record[:4]]
    return "\n\n[Tools used for this answer:\n" + "\n".join(lines) + "]"


def tool_names(tools: List[Dict]) -> List[str]:
    return [t["function"]["name"] for t in tools]


@dataclass
class Outcome:
    text: str                                  # what goes back to the model
    write: Optional[ToolResult] = None         # something was saved (the chat shows Undo)
    label: str = ""                            # "Looked at the map", for the chat
    name: str = ""                             # the tool (filled in by whoever ran it)
    args: Optional[Dict] = None


LABELS = {
    "calculate": "Worked it out", "convert_units": "Converted the units", "distance_to": "Looked at the map",
    "nearest_water": "Looked at the map", "height_here": "Looked at the map", "find_place": "Looked at the map",
    "sun_and_daylight": "Checked the sun", "moon": "Checked the moon", "night_sky": "Checked the night sky",
    "weather_here": "Checked the weather", "what_to_plant": "Checked the planting calendar",
    "search_journal": "Read your journal", "person_card": "Read a card", "who_knows": "Checked the people cards", "study_notes": "Read its study notes",
    "run_python": "Ran a program", "note_on_person": "Saved to a card", "add_journal_entry": "Wrote in your journal",
    "save_waypoint": "Saved a waypoint",
}


def _args(raw) -> Dict:
    """Ollama gives a dict; some models send a JSON string."""
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}


def run(name: str, raw_args, ctx: AppContext, allow_write: bool = True, allow_python: bool = False) -> Outcome:
    """
    Step 1: the arguments (a dict, or JSON text)
    Step 2: the same code the pages and the fixed patterns use
    Step 3: plain text back for the model (cut to MAX_RESULT_CHARS); a write
            also carries its ToolResult, so the chat can offer Undo
    Anything that goes wrong comes back as words, never an exception.
    """
    args = _args(raw_args)
    label = LABELS.get(name, name)
    try:
        if name in ("note_on_person", "add_journal_entry", "save_waypoint") and not allow_write:
            return Outcome("Not allowed here: saving needs them to ask for it.", label=label)
        if name == "run_python" and not allow_python:
            return Outcome("The sandbox is switched off (Settings › Model).", label=label)
        fn = _TOOLS.get(name)
        if fn is None:
            return Outcome(f"There's no tool called {name}.", label=label)
        got = fn(args, ctx)
    except Exception as e:                               # a tool never breaks the reply
        return Outcome(f"That didn't work: {e}", label=label)
    if isinstance(got, ToolResult):
        return Outcome(got.reply[:MAX_RESULT_CHARS], got if got.wrote else None, label)
    return Outcome(str(got or "Nothing found.")[:MAX_RESULT_CHARS], None, label)


# ── The tools ────────────────────────────────────────────────────────────────

def _reply(r: Optional[ToolResult], fallback: str) -> str:
    return r.reply if r is not None else fallback


def _calculate(a, ctx):
    expr = str(a.get("expression", "")).strip()
    from core.app import calc
    tidy = re.sub(r"([\d.]+)\s*%\s*of\s*([\d.]+)", r"(\1/100*\2)", expr.replace("×", "*").replace("÷", "/"), flags=re.I)
    try:
        return f"{expr} = {calc.fmt(calc.evaluate(tidy))}"
    except Exception as e:
        return f"Couldn't work out {expr}: {e}"


def _convert(a, ctx):
    amount = a.get("amount")
    text = f"{amount} {a.get('from_unit', '')} to {a.get('to_unit', '')}"
    return _reply(app_tools.convert_units(text), f"Can't convert {text} (unknown or mismatched units).")


def _daylight(ctx) -> str:
    """How much daylight is left — goes with every walking answer (a small model
    said "you'll be there before dark" without checking)."""
    here = ctx.where()
    if not here:
        return ""
    try:
        from core.app import sky
        left, times = sky.daylight_words(here[0], here[1], ctx.now())
        return f" {left}. {times}."
    except Exception:
        return ""


def _distance(a, ctx):
    place = str(a.get("place", "")).strip()
    if not place:
        return "Which place?"
    # A saved waypoint first, then the map's places
    here = ctx.where()
    if here and ctx.waypoints is not None:
        from core.app import waypoints as wp
        for w in ctx.waypoints.all():
            if w.name.lower() == place.lower():
                return (f"{w.name} (your waypoint): {wp.describe(wp.route(here[0], here[1], w.lat, w.lon))}."
                        + _daylight(ctx))
    r = app_tools.map_lookup(f"how far is {place}", ctx)
    if r is None or r.reply.startswith(("I can't find", "I don't know where")):
        return _reply(r, f"Can't find {place} on the map.")
    return r.reply + _daylight(ctx)


def _water(a, ctx):
    r = app_tools.map_lookup("nearest water", ctx)
    return _reply(r, "No map data for water here.") + (_daylight(ctx) if r and r.reply.startswith("The nearest water") else "")


def _height(a, ctx):
    return _reply(app_tools.map_lookup("how high am i", ctx), "No height data here.")


def _find(a, ctx):
    name = str(a.get("name", "")).strip()
    if ctx.map_engine is None or not name:
        return "The map isn't loaded."
    here = ctx.where()
    found = ctx.map_engine.search_locations(name, limit=3, near=here)
    if not found:
        return f"\"{name}\" isn't on the map."
    return "; ".join(f"{ctx.map_engine.describe_result(loc, here)} ({loc.lat:.4f}, {loc.lon:.4f})"
                     for loc in found)


def _sun(a, ctx):
    return _reply(app_tools.sky_now("when's sunset?", ctx), NO_PLACE)


def _moon(a, ctx):
    return _reply(app_tools.sky_now("what's the moon phase?", ctx), "Can't tell.")


def _sky(a, ctx):
    up = _reply(app_tools.stars_now("what's in the sky?", ctx), NO_PLACE)
    north = app_tools.stars_now("how do I find north by the stars?", ctx)
    return up + (" " + north.reply if north is not None and north.reply != up else "")


def _weather(a, ctx):
    here = ctx.where()
    if not here:
        return NO_PLACE
    from core.app import weather
    return weather.here(here[0], here[1]).for_prompt()


def _plant(a, ctx):
    here = ctx.where()
    if not here:
        return NO_PLACE
    from core.app import climate, planting
    n = climate.normals(here[0], here[1])
    if n is None:
        return "No climate data for where they are."
    cal = planting.calendar(n)
    now = ctx.now()
    todo = planting.this_month(cal, now.month - 1)
    s = cal["season"]
    parts = [f"Frost: {s.frost}" + (f", growing season about {s.growing_days} days" if s.growing_days else "")]
    for key, words in (("sow", "Sow outside"), ("plant", "Plant out"), ("indoors", "Start indoors")):
        if todo[key]:
            parts.append(f"{words}: {', '.join(todo[key])}")
    if len(parts) == 1:
        parts.append("Nothing to sow or plant this month.")
    return ". ".join(parts) + "."


def _journal(a, ctx):
    if ctx.journal is None:
        return "No journal."
    found = ctx.journal.for_prompt(str(a.get("query", "")), asked=True)
    return found or "Nothing in the journal about that."


def _person(a, ctx):
    name = str(a.get("name", "")).strip()
    if ctx.people is None:
        return "No people cards."
    p = ctx.people.get(name)
    if p is None:
        names = [x.name for x in ctx.people.all()]
        return f"No card for {name}." + (f" Cards: {', '.join(names)}." if names else "")
    return p.to_text()


def _who_knows(a, ctx):
    if ctx.people is None or not ctx.people.count():
        return "No people cards."
    skill = str(a.get("skill", "")).strip()
    found = [(p, ctx.people.skill_matches(p, skill)) for p in ctx.people.all()]
    found = [f"{p.name}: {', '.join(m)}" for p, m in found if m]
    return ("; ".join(found) if found else f"Nobody's card lists {skill}. Cards list: " +
            "; ".join(f"{p.name}: {p.skill_words() or 'nothing yet'}" for p in ctx.people.all()))


def _study(a, ctx):
    from core.library import study
    return study.notes_context(str(a.get("question", "")), limit=2, words=220) or "No study notes on that."


def _python(a, ctx):
    from core import sandbox
    result = sandbox.run(str(a.get("code", "")))
    return result.for_model()


def _note(a, ctx):
    if ctx.people is None:
        return "No people cards."
    name, field = str(a.get("name", "")).strip(), str(a.get("field", "notes")).strip().lower()
    value = str(a.get("value", "")).strip()
    if not name or not value:
        return "Which person, and what to save?"
    if field not in ("relation", "skills", "allergies", "conditions", "medications", "blood type",
                     "carrying capacity", "notes"):
        value, field = f"{field}: {value}", "notes"
    person = ctx.people.get(name)
    if person is None:
        ctx.people.add(name.strip().title() if name.islower() else name.strip())
        return app_tools._set_on_card(ctx, ctx.people.get(name).name, field, value, made=True)
    return app_tools._set_on_card(ctx, person.name, field, value)


def _log(a, ctx):
    text = str(a.get("text", "")).strip()
    if len(text) < 3:
        return "What should the entry say?"
    return app_tools.log_entry(f"log {text}", ctx) or "No journal."


def _waypoint(a, ctx):
    name = str(a.get("name", "")).strip().strip("\"'")[:40]
    if not name:
        return "What should the waypoint be called?"
    return app_tools.save_spot(f"save this spot as {name}", ctx) or "Couldn't save it."


_TOOLS = {
    "calculate": _calculate, "convert_units": _convert, "distance_to": _distance, "nearest_water": _water,
    "height_here": _height, "find_place": _find, "sun_and_daylight": _sun, "moon": _moon, "night_sky": _sky,
    "weather_here": _weather, "what_to_plant": _plant, "search_journal": _journal, "person_card": _person, "who_knows": _who_knows,
    "study_notes": _study, "run_python": _python, "note_on_person": _note, "add_journal_entry": _log,
    "save_waypoint": _waypoint,
}
