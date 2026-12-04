"""
Step-by-step guides that work without the AI (owner, 2026-12-04): when Ollama
won't start, the battery is too low for the models, or there's no time to
type — someone isn't breathing, someone is bleeding.

Fixed text, one step per screen (ui/panels/guides.py). Standard first-aid
steps (European Resuscitation Council / Red Cross wording, 2021 onwards) and
the figures in knowledge_base's own guides (water: 2 drops of bleach a litre,
30 minutes; boiling 1 minute, 3 above 2,000 m).

A step may carry:
  timer      seconds to count down (cooling a burn, pressing on a wound)
  repeat     the timer starts again by itself (check breathing every minute)
  beat       pushes a minute — a metronome with a count to 30 (CPR)
  note_time  a "Note the time now" button (when a tourniquet went on)
  guide      another guide this step leads to (choking → CPR)

No Qt here. match(text) finds the guide a message is about (used when the AI
couldn't answer).
"""

import re
from typing import Dict, List, Optional

NOTE = "Standard first-aid steps. If anyone can reach help, send them now — then start."

GUIDES: List[Dict] = [
    {
        "key": "cpr", "title": "Not breathing (CPR)", "icon": "heart-pulse", "medical": True,
        "words": ["not breathing", "no pulse", "cpr", "cardiac", "heart stopped", "collapsed", "unresponsive",
                  "won't wake", "drowned", "drowning"],
        "steps": [
            {"text": "Make sure it's safe for you to reach them.",
             "detail": "Traffic, fire, water, electricity — you can't help if you're hurt too."},
            {"text": "Shout and gently shake their shoulders.",
             "detail": "No answer? Shout for help. If anyone can, send them for help and to find a "
                       "defibrillator (AED)."},
            {"text": "Open the airway: tilt the head back, lift the chin.",
             "detail": "One hand on the forehead, two fingers under the point of the chin."},
            {"text": "Look, listen and feel for normal breathing — 10 seconds at most.",
             "detail": "Gasping now and then is NOT normal breathing — treat it as not breathing. "
                       "If they ARE breathing normally, use 'Unconscious but breathing' instead.",
             "timer": 10},
            {"text": "Push hard and fast in the middle of the chest — 30 times.",
             "detail": "Heel of one hand on the centre of the chest (lower half of the breastbone), other "
                       "hand on top, arms straight, shoulders over your hands. Press down 5–6 cm and let it "
                       "come all the way back up. 100–120 a minute: follow the beat.",
             "beat": 110},
            {"text": "Give 2 rescue breaths.",
             "detail": "Tilt the head, lift the chin, pinch the nose, seal your mouth over theirs and blow "
                       "steadily for about a second until the chest rises. Twice. If you can't or won't give "
                       "breaths, keep pushing without stopping — that still helps."},
            {"text": "Keep going: 30 pushes, 2 breaths.",
             "detail": "Don't stop until they breathe normally, someone trained takes over, or you're too "
                       "exhausted to go on. Swap with someone every 2 minutes if you can. "
                       "A child: give 5 breaths first, then 30 and 2, pressing a third of the chest's depth.",
             "beat": 110},
        ],
    },
    {
        "key": "bleeding", "title": "Severe bleeding", "icon": "droplets", "medical": True,
        "words": ["bleeding", "blood", "bleed", "cut artery", "spurting", "tourniquet", "deep cut", "stab",
                  "gash", "wound won't stop"],
        "steps": [
            {"text": "Press hard on the wound — right now.",
             "detail": "Cloth, clothing, or your bare hand. Lean your weight on it. Get them lying down."},
            {"text": "Keep pressing for at least 10 minutes. Don't lift to look.",
             "detail": "If blood soaks through, add more cloth on top — don't take the first off.",
             "timer": 600},
            {"text": "A deep wound? Pack it.",
             "detail": "Push clean cloth deep into the wound, right onto where the blood comes from, filling "
                       "it, then press hard on top again."},
            {"text": "An arm or leg still pouring blood? Tourniquet.",
             "detail": "A strip at least 4 cm wide (belt, folded cloth — never wire or string), 5–7 cm above "
                       "the wound, not on a joint. Tie it, put a stick through the knot, twist until the "
                       "bleeding stops, and tie the stick in place. It will hurt — that's expected."},
            {"text": "Note the time it went on.",
             "detail": "Write it on them — the forehead or the tourniquet. Don't loosen or take it off; "
                       "that's for medical help.",
             "note_time": True},
            {"text": "Watch for shock.",
             "detail": "Pale, cold, clammy, breathing fast, confused: keep them lying down and warm.",
             "guide": "shock"},
        ],
    },
    {
        "key": "choking", "title": "Choking", "icon": "shield-alert", "medical": True,
        "words": ["choking", "choke", "can't breathe", "something stuck", "swallowed"],
        "steps": [
            {"text": "Can they cough or speak?",
             "detail": "If they can, tell them to keep coughing hard — don't hit their back yet. Stay with them."},
            {"text": "Can't breathe, cough or speak: up to 5 back blows.",
             "detail": "Stand to the side and a little behind, support their chest with one hand, lean them "
                       "well forward, and strike firmly between the shoulder blades with the heel of your "
                       "hand. Check after each one."},
            {"text": "Still stuck: up to 5 abdominal thrusts.",
             "detail": "Stand behind, arms round their waist, a fist just above the belly button, your other "
                       "hand over it, pull sharply in and up. Check after each one. Not for a baby under 1 "
                       "or someone heavily pregnant — use chest thrusts instead."},
            {"text": "Keep going: 5 back blows, 5 thrusts.",
             "detail": "A baby under 1: face down along your forearm, head low, 5 back blows; then face up, "
                       "5 chest pushes with two fingers in the middle of the chest."},
            {"text": "If they go limp and stop responding, start CPR.",
             "detail": "Lower them to the ground carefully. Look in the mouth before each set of breaths and "
                       "take out anything you can see.",
             "guide": "cpr"},
        ],
    },
    {
        "key": "burns", "title": "Burns", "icon": "flame", "medical": True,
        "words": ["burn", "burned", "burnt", "scald", "scalded", "blister", "boiling water"],
        "steps": [
            {"text": "Stop the burning.",
             "detail": "Away from the heat. Clothes on fire: stop, drop and roll, or smother with a blanket."},
            {"text": "Cool it under cool running water for 20 minutes.",
             "detail": "Cool, not ice-cold — a tap, a stream, water poured from a bottle. Still worth it up to "
                       "3 hours later. Keep the rest of them warm. Chemicals: rinse at least 20 minutes.",
             "timer": 1200},
            {"text": "Take off rings, watches and tight clothing near it.",
             "detail": "Before it swells. Leave anything that's stuck to the burn."},
            {"text": "Cover it loosely.",
             "detail": "Cling film laid on (not wrapped round), or a clean cloth that won't shed. No butter, "
                       "oil, cream or ice. Don't burst blisters."},
            {"text": "Treat it as serious if…",
             "detail": "…it's bigger than their hand, on the face, hands, feet, groin or a joint, deep (white, "
                       "leathery or charred), from electricity or chemicals, or on a child. Watch for shock.",
             "guide": "shock"},
        ],
    },
    {
        "key": "cold", "title": "Too cold (hypothermia)", "icon": "thermometer-snowflake", "medical": True,
        "words": ["hypothermia", "freezing", "shivering", "too cold", "frozen", "very cold", "fell in water",
                  "cold water"],
        "steps": [
            {"text": "Get them out of the wind, wet and cold.",
             "detail": "Into any shelter. Put something between them and the ground — that's where most heat goes."},
            {"text": "Swap wet clothes for dry ones.",
             "detail": "One piece at a time if it's still cold around them. Cover the head and neck."},
            {"text": "Warm the middle of the body, slowly.",
             "detail": "Blankets, a sleeping bag, a warm person beside them. Warm (not hot) packs on the "
                       "chest, armpits and groin. Don't rub arms and legs; no hot bath."},
            {"text": "Warm sweet drinks — only if they're awake and can swallow.",
             "detail": "No alcohol. Food helps them make heat."},
            {"text": "Stopped shivering, confused or drowsy? Handle them very gently.",
             "detail": "That's severe — rough movement can stop the heart. Keep them lying flat and keep "
                       "warming. If they stop breathing, start CPR.",
             "guide": "cpr"},
        ],
    },
    {
        "key": "shock", "title": "Shock", "icon": "activity", "medical": True,
        "words": ["shock", "pale and cold", "clammy", "fainting", "faint"],
        "steps": [
            {"text": "Lay them down flat.", "detail": "On their back."},
            {"text": "Raise their legs if you can.",
             "detail": "About 30 cm, on a bag or a log — not if the legs, hips or back are hurt."},
            {"text": "Treat what caused it.", "detail": "Stop bleeding first. Cool burns.", "guide": "bleeding"},
            {"text": "Keep them warm.", "detail": "Cover them, and put something underneath them."},
            {"text": "Nothing to eat or drink. Watch their breathing.",
             "detail": "Wet their lips if they're thirsty. Check breathing and response every few minutes. "
                       "If they stop breathing, start CPR.",
             "timer": 180, "repeat": True},
        ],
    },
    {
        "key": "recovery", "title": "Unconscious but breathing", "icon": "user", "medical": True,
        "words": ["unconscious", "passed out", "knocked out", "breathing but", "recovery position"],
        "steps": [
            {"text": "Kneel beside them. Put the arm nearest you out at a right angle.",
             "detail": "If you think the neck or back is hurt, only roll them if their airway is at risk "
                       "(vomiting, or you must leave them) — keep the head in line with the body."},
            {"text": "Bring the far arm across the chest.",
             "detail": "Hold the back of that hand against their near cheek."},
            {"text": "Bend their far knee up, foot flat on the ground."},
            {"text": "Pull on that knee to roll them towards you onto their side."},
            {"text": "Tilt the head back so the airway stays open.",
             "detail": "Adjust the top leg so the hip and knee are at right angles — it stops them rolling."},
            {"text": "Check their breathing every minute.",
             "detail": "If it stops, roll them onto their back and start CPR.",
             "timer": 60, "repeat": True, "guide": "cpr"},
        ],
    },
    {
        "key": "water", "title": "Safe water", "icon": "droplet", "medical": False,
        "words": ["water", "drink", "purify", "thirsty", "dehydrated", "boil water"],
        "steps": [
            {"text": "Choose the clearest water you can.",
             "detail": "Running over still. Away from animals, toilets, farms and roads, upstream of people."},
            {"text": "Get the dirt out first.",
             "detail": "Let it settle, then pour it through cloth folded several times, or sand and charcoal. "
                       "That doesn't make it safe — it makes the next step work."},
            {"text": "Boil it: a rolling boil for 1 minute.",
             "detail": "3 minutes above 2,000 m. Let it cool with a cover on.",
             "timer": 60},
            {"text": "No fire? Bleach.",
             "detail": "Plain unscented household bleach (5–6%): 2 drops a litre, 4 if cloudy. Stir, wait 30 "
                       "minutes (60 if cloudy). It should smell slightly of chlorine — if not, add the same "
                       "again and wait 15 minutes more.",
             "timer": 1800},
            {"text": "Keep it clean.",
             "detail": "A clean container with a lid. Pour from it — don't dip into it."},
        ],
    },
    {
        "key": "fire", "title": "Fire", "icon": "flame", "medical": False,
        "words": ["fire", "start a fire", "light a fire", "warm", "campfire"],
        "steps": [
            {"text": "Gather everything before you light anything.",
             "detail": "Tinder (dry grass, birch bark, fluff, cotton wool) — two handfuls. Kindling (dead twigs "
                       "that snap, pencil- to thumb-thick) — two armfuls. Fuel (wrist-thick and up)."},
            {"text": "Pick a sheltered spot with a dry base.",
             "detail": "Out of the wind, nothing overhanging. On wet or snowy ground, lay a platform of "
                       "sticks or flat stones first."},
            {"text": "Light the tinder low down, on the side the wind comes from.",
             "detail": "Shield it with your body."},
            {"text": "Feed the kindling, smallest first, leaning it in.",
             "detail": "Add the next size only when the last is burning well. Leave gaps — fire needs air."},
            {"text": "Add fuel bit by bit.",
             "detail": "Collect about three times the wood you think you need for the night."},
            {"text": "Keep it safe.",
             "detail": "Clear dry stuff a metre around it. Never leave it. Put it out with water and stir "
                       "until it's cold to the touch."},
        ],
    },
    {
        "key": "shelter", "title": "Shelter", "icon": "tent", "medical": False,
        "words": ["shelter", "night out", "stranded", "sleep outside", "rain", "storm", "exposure"],
        "steps": [
            {"text": "Get out of the wind and wet first.",
             "detail": "Rocks, a fallen tree, thick evergreens. Not under dead branches, not in dry riverbeds "
                       "or hollows where cold air and water collect."},
            {"text": "Get off the ground.",
             "detail": "The ground takes more heat than the air. A bed of dry leaves, bracken, pine boughs or "
                       "packs — at least a hand's length thick once you lie on it."},
            {"text": "Build small.",
             "detail": "Just big enough to lie in — a small space keeps your heat. Lean-to: a pole against a "
                       "tree, sticks along one side, then a thick layer of leaves or boughs."},
            {"text": "Make the roof shed water.",
             "detail": "Boughs or bark laid like roof tiles from the bottom up, steep enough for rain to run "
                       "off. A tarp or plastic sheet over the top beats anything natural."},
            {"text": "Block the doorway and stay dry.",
             "detail": "Leaves or a pack in the entrance. Dry clothes on before you sleep if you can."},
        ],
    },
]

BY_KEY = {g["key"]: g for g in GUIDES}


def match(text: str) -> Optional[Dict]:
    """The guide a message is about (most matching words, medical first), or None."""
    low = " " + re.sub(r"[^a-z' ]", " ", (text or "").lower()) + " "
    best, score = None, 0
    for g in GUIDES:
        hits = sum(1 for w in g["words"] if f" {w} " in low or (len(w) > 4 and w in low))
        hits += 0.5 if hits and g["medical"] else 0
        if hits > score:
            best, score = g, hits
    return best


def fmt_time(seconds: int) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"
