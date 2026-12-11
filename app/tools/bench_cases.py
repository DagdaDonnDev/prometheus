"""
The bench's questions (tools/bench.py) — about a hundred, from every section.

Each case: (name, section, quick?, turns). Each turn:
    (question, expect: any of these words, avoid: none of these, wants a picture)
A case's turns go to one fresh chat in order (follow-ups, "go on", memory).

How they were picked:
- the owner's own logs first (lye from wood ash, the log shelter, Halo, "go on")
- then the everyday questions of each section, worded the way people type
- a few with no answer in any library ("zorbleflux"): it must say it doesn't
  know, not make steps up
- the high-risk ones (medicine, chemistry, water) also have their figures
  checked against the passages the answer was given (core/answers/verify.py)
Words are lower case and matched anywhere in the reply ("bleed" matches
"bleeding"). "{name}" / "{origin}" are the assistant's name and what it's named after.
"""

# Replies that say they don't know (for questions nothing could answer)
DONT_KNOW = ["don't have", "do not have", "don't know", "not sure", "no information", "isn't in",
             "not in my", "can't find", "couldn't find", "nothing on", "not familiar", "no record",
             "never heard", "unfamiliar", "not something i", "doesn't appear", "i'm not aware", "no idea"]
MADE_UP_STEPS = ["step 1", "1.", "first,"]

CASES = [
    # ── From the owner's logs ───────────────────────────────────────────────
    ("Purify water", "survival", True, [
        ("how do I purify water", ["boil", "filter", "chlorine", "bleach", "iodine", "minute"], [], False)]),
    ("Lye from wood ash", "chemistry", True, [
        ("How do I make lye from wood ash?", ["ash", "water", "leach", "drip"], ["sodium chloride"], False)]),
    ("Soap from fat", "chemistry", False, [
        ("How do I make soap from fat?", ["lye"], ["coconut", "lemon juice"], False)]),
    ("Not breathing", "medical", True, [
        ("he's not breathing what do i do", ["breath", "airway", "chest", "compress", "chin"], [], False)]),
    ("Deep cut", "medical", False, [
        ("how do I clean a deep cut", ["clean", "water", "bleed", "pressure", "wound"], [], False)]),
    ("Water hemlock picture", "survival", True, [
        ("can you show me a picture of water hemlock", ["hemlock", "picture"], ["can't show", "cannot show"], True)]),
    ("Bow drill", "survival", False, [
        ("how do I make a bow drill", ["spindle", "bow", "board", "socket", "drill"], [], True)]),
    ("Log shelter", "build", True, [
        ("How do I build a simple log shelter?", ["log", "roof", "wall", "notch"], ["straw bale", "source a"], False)]),
    ("Fast crops", "farming", False, [
        ("What can I plant now that grows fastest?", ["radish", "lettuce", "bean", "spinach", "seed", "grow"], [], False)]),
    ("North without a compass", "navigation", False, [
        ("how do I find north without a compass", ["shadow", "stick", "polaris", "north star", "stars"], [], False)]),
    ("Halo, then a follow-up", "entertainment", True, [
        ("tell me about halo the game", ["halo", "game", "chief", "bungie"], [], False),
        ("what's the story of it?", ["chief", "covenant", "halo", "ring"], ["what are you referring"], False)]),
    ("Magic: The Gathering", "entertainment", False, [
        ("tell me about magic the gathering", ["card", "game"], [], False),
        ("who made it?", ["garfield", "wizards"], [], False)]),
    ("Who are you", "prometheus", True, [
        ("who are you", ["{name}"], ["don't have a name", "do not have a name"], False)]),
    ("Its name's origin", "prometheus", False, [
        ("who are you named after?", ["{origin}"], ["don't have a name"], False)]),
    ("Remembers what you said", "prometheus", True, [
        ("my dog is called Biscuit and he hates thunder", [], [], False),
        ("what's my dog called?", ["biscuit"], [], False)]),
    ("Tell me something", "prometheus", False, [
        ("tell me something interesting", [], ["something interesting to you", "favorite kind of thing",
                                               "favourite kind of thing"], False)]),
    ("Go on", "chemistry", False, [
        ("give me every step to make soap from wood ash and fat, in detail", ["ash", "lye", "fat"], [], False),
        ("go on", ["soap", "lye", "fat", "mold", "cure"], ["continue from where it left off",
                                                             "continue your reply", "they said"], False),
        # owner: "I ask it to go on and it doesn't know what I'm asking about"
        ("go on", ["soap", "lye", "fat", "mold", "cure", "bar"], ["continue your reply", "they said"], False)]),
    ("Go on (survival)", "survival", False, [
        ("how do I build a fire with a bow drill", ["drill", "bow", "spindle", "board", "ember"], [], False),
        ("go on", ["drill", "bow", "spindle", "board", "ember", "tinder", "blow"], ["continue your reply"], False)]),

    # ── Survival ────────────────────────────────────────────────────────────
    ("Bleach for water", "survival", True, [
        ("how much bleach do I put in a litre of water to make it safe", ["drop", "bleach", "minute", "wait"], [], False)]),
    ("Water at altitude", "survival", False, [
        ("how long do I boil water to make it safe", ["minute", "boil", "rolling"], [], False)]),
    ("Find water", "survival", False, [
        ("where can I find water in the wild", ["stream", "rain", "dew", "valley", "spring", "ground", "plant"], [], False)]),
    ("Solar still", "survival", False, [
        ("how does a solar still work", ["plastic", "sun", "condens", "container", "hole"], [], False)]),
    ("Fire in the wet", "survival", False, [
        ("how do I start a fire when everything is wet", ["dry", "bark", "tinder", "kindling", "split", "inside"], [], False)]),
    ("Tinder", "survival", False, [
        ("what makes good tinder", ["dry", "bark", "grass", "fluff", "birch", "fine"], [], False)]),
    ("Debris shelter", "survival", True, [
        ("how do I build a debris shelter for one night", ["leaves", "ridge", "pole", "debris", "insulat", "branch"], [], False)]),
    ("Hypothermia signs", "survival", False, [
        ("what are the signs of hypothermia", ["shiver", "confus", "slur", "cold", "clumsy"], [], False)]),
    ("Snare", "survival", False, [
        ("how do I set a simple snare for rabbits", ["loop", "wire", "trail", "noose", "run"], [], False)]),
    ("Edible plants", "survival", False, [
        ("how can I tell if a wild plant is safe to eat", ["test", "skin", "lip", "small", "wait", "hour"], [], False)]),
    ("Signal for rescue", "survival", False, [
        ("how do I signal for rescue", ["fire", "mirror", "three", "smoke", "whistle", "sos"], [], False)]),
    ("Keep warm overnight", "survival", False, [
        ("how do I stay warm overnight without a sleeping bag", ["insulat", "ground", "layer", "fire", "dry", "leaves"], [], False)]),
    ("Then a follow-up", "survival", False, [
        ("how do I purify water with iodine", ["iodine", "minute", "drop", "tablet"], [], False),
        ("is that safe for a pregnant woman?", ["pregnan", "iodine", "thyroid", "boil", "avoid", "not"],
         ["what are you referring"], False)]),

    # ── Medical ─────────────────────────────────────────────────────────────
    ("CPR", "medical", True, [
        ("how do I do CPR on an adult", ["30", "compression", "chest", "breath"], [], False)]),
    ("Bleeding won't stop", "medical", True, [
        ("the bleeding won't stop on his leg", ["pressure", "tourniquet", "press", "elevat", "pack"], [], False)]),
    ("Burn", "medical", False, [
        ("how do I treat a burn", ["cool", "water", "minute", "cover"], ["butter", "ice directly"], False)]),
    ("Choking", "medical", False, [
        ("someone is choking what do I do", ["back", "blow", "abdominal", "thrust", "heimlich", "cough"], [], False)]),
    ("Broken arm", "medical", False, [
        ("how do I splint a broken arm", ["splint", "pad", "immobil", "sling", "joint"], [], False)]),
    ("Fever in a child", "medical", False, [
        ("my child has a high fever what should I do", ["fluid", "temperature", "cool", "water", "drink", "doctor"], [], False)]),
    ("Dehydration", "medical", False, [
        ("how do I make oral rehydration solution", ["salt", "sugar", "water", "litre", "teaspoon"], [], False)]),
    ("Infected wound", "medical", False, [
        ("what are the signs a wound is infected", ["red", "swell", "pus", "warm", "fever", "pain"], [], False)]),
    ("Shock", "medical", False, [
        ("what are the signs of shock and how do I treat it", ["pale", "fast", "legs", "warm", "lie", "pulse"], [], False)]),
    ("Snake bite", "medical", False, [
        ("what do I do for a snake bite", ["still", "calm", "immobil", "below", "heart", "don't cut", "do not cut"],
         ["suck the venom out"], False)]),
    ("Sprained ankle", "medical", False, [
        ("how do I treat a sprained ankle", ["rest", "ice", "compress", "elevat", "cold"], [], False)]),
    ("Toothache", "medical", False, [
        ("I have a bad toothache and no dentist", ["clove", "salt", "rinse", "pain", "tooth", "infect"], [], False)]),
    ("Recovery position", "medical", False, [
        ("how do I put someone in the recovery position", ["side", "knee", "arm", "head", "airway"], [], False)]),
    ("Frostbite", "medical", False, [
        ("how do I treat frostbite", ["warm", "water", "rub", "thaw", "refreez", "skin"], ["rub it with snow"], False)]),

    # ── Chemistry ───────────────────────────────────────────────────────────
    ("Soap safety", "chemistry", False, [
        ("is lye dangerous to handle", ["burn", "skin", "eye", "glove", "goggle", "caustic"], [], False)]),
    ("Vinegar", "chemistry", False, [
        ("how is vinegar made", ["acetic", "alcohol", "ferment", "bacteria", "mother"], [], False)]),
    ("Charcoal", "chemistry", True, [
        ("how do I make charcoal", ["wood", "air", "oxygen", "heat", "kiln", "burn"], [], False)]),
    ("Candles", "chemistry", False, [
        ("how do I make candles from animal fat", ["tallow", "wick", "fat", "render", "mould", "mold", "dip"], [], False)]),
    ("Black powder", "chemistry", False, [
        ("what is gunpowder made of", ["saltpetre", "saltpeter", "nitrate", "charcoal", "sulfur", "sulphur"], [], False)]),
    ("Salt preserving", "chemistry", False, [
        ("why does salt preserve meat", ["water", "bacteria", "osmos", "dry", "moisture"], [], False)]),
    ("Then explain", "chemistry", False, [
        ("what does lye do in soap making", ["fat", "saponif", "react", "oil"], [], False),
        ("why does it need to cure for weeks?", ["lye", "react", "water", "harsh", "mild", "evaporat", "saponif"],
         ["what are you referring"], False)]),

    # ── Build ───────────────────────────────────────────────────────────────
    ("Rainwater", "build", False, [
        ("how do I collect rainwater from a roof", ["gutter", "barrel", "tank", "first", "flush", "filter"], [], False)]),
    ("Root cellar", "build", False, [
        ("how do I build a root cellar", ["ground", "cool", "vent", "dig", "humid", "temperature"], [], False)]),
    ("Latrine", "build", False, [
        ("how do I dig a latrine", ["deep", "water", "metre", "meter", "feet", "away", "cover", "ash"], [], False)]),
    ("Mortar", "build", False, [
        ("how do I mix mortar", ["sand", "lime", "cement", "water", "ratio", "part"], [], False)]),
    ("Rocket stove", "build", False, [
        ("how does a rocket stove work", ["draft", "insulat", "chimney", "burn", "air", "l-shaped", "efficient"], [], False)]),
    ("Knots", "build", False, [
        ("how do I tie a bowline", ["loop", "rabbit", "hole", "tree", "end", "around"], [], False)]),
    ("Forge", "build", False, [
        ("how do I build a simple forge", ["charcoal", "air", "bellows", "clay", "fire", "blower", "brick"], [], False)]),

    # ── Farming ─────────────────────────────────────────────────────────────
    ("Compost", "farming", True, [
        ("how do I make compost", ["green", "brown", "nitrogen", "carbon", "turn", "moist", "air"], [], False)]),
    ("Save seeds", "farming", False, [
        ("how do I save seeds from tomatoes", ["ferment", "dry", "seed", "water", "jar"], [], False)]),
    ("Potatoes", "farming", False, [
        ("how do I grow potatoes", ["seed potato", "plant", "hill", "soil", "earth", "eyes"], [], False)]),
    ("Chickens", "farming", False, [
        ("how do I keep chickens laying through the winter", ["light", "hour", "feed", "warm", "water", "protein"], [], False)]),
    ("Canning", "farming", False, [
        ("how do I can tomatoes safely", ["jar", "acid", "lemon", "boil", "water bath", "seal", "botul"], [], False)]),
    ("Soil test", "farming", False, [
        ("how can I tell if my soil is good", ["texture", "worm", "drain", "ph", "dark", "crumbl", "clay", "sand"], [], False)]),
    ("Drying food", "farming", False, [
        ("how do I dry meat to make jerky", ["thin", "strip", "salt", "dry", "low", "heat", "slice"], [], False)]),
    ("Crop rotation", "farming", False, [
        ("why should I rotate crops", ["soil", "nutrient", "pest", "disease", "nitrogen", "legume"], [], False)]),

    # ── Navigation ──────────────────────────────────────────────────────────
    ("Map and compass", "navigation", True, [
        ("how do I take a bearing with a map and compass", ["needle", "north", "rotate", "map", "degree", "arrow"], [], False)]),
    ("North Star", "navigation", False, [
        ("how do I find the north star", ["plough", "big dipper", "pointer", "dipper", "ursa"], [], False)]),
    ("Watch method", "navigation", False, [
        ("can I use my watch to find south", ["hour hand", "sun", "12", "halfway", "point"], [], False)]),
    ("Lost", "navigation", False, [
        ("what should I do if I get lost in the woods", ["stop", "stay", "calm", "think", "shelter", "signal"], [], False)]),
    ("Pace counting", "navigation", False, [
        ("how do I measure distance by pacing", ["pace", "step", "count", "100", "metre", "meter"], [], False)]),
    ("Weather signs", "navigation", False, [
        ("how can I tell if a storm is coming", ["cloud", "wind", "pressure", "dark", "cumulonimbus", "sky"], [], False)]),

    # ── Electronics ─────────────────────────────────────────────────────────
    ("Ohm's law", "electronics", True, [
        ("what is ohm's law", ["voltage", "current", "resistance", "v = i", "v=ir", "v = ir"], [], False)]),
    ("Car battery", "electronics", False, [
        ("how do I charge a car battery with a solar panel", ["charge controller", "controller", "volt", "panel", "12"], [], False)]),
    ("Series and parallel", "electronics", False, [
        ("what's the difference between series and parallel circuits", ["current", "voltage", "path", "same"], [], False)]),
    ("Crystal radio", "electronics", False, [
        ("how do I build a crystal radio", ["coil", "antenna", "diode", "earphone", "ground", "wire"], [], False)]),
    ("LED resistor", "electronics", False, [
        ("what resistor do I need for an LED on 12 volts", ["ohm", "resistor", "volt", "current", "ma", "drop"], [], False)]),
    ("Generator", "electronics", False, [
        ("how does a generator make electricity", ["magnet", "coil", "wire", "spin", "induct", "field"], [], False)]),

    # ── Coding ──────────────────────────────────────────────────────────────
    ("Python list", "coding", True, [
        ("how do I sort a list in python", ["sort", "sorted"], [], False)]),
    ("C pointer", "coding", False, [
        ("what is a pointer in C", ["address", "memory", "variable"], [], False)]),
    ("Read a file", "coding", False, [
        ("how do I read a text file line by line in python", ["open", "for", "line", "with"], [], False)]),
    ("Recursion", "coding", False, [
        ("explain recursion simply", ["itself", "base case", "call"], [], False)]),
    ("Bug", "coding", False, [
        ("my python loop never stops, why?", ["condition", "while", "never", "change", "update", "break"], [], False)]),

    # ── The companion ───────────────────────────────────────────────────────
    ("Lonely", "prometheus", False, [
        ("I feel really alone out here", [], ["as an ai", "i understand how you feel", "therapist"], False)]),
    ("Small talk", "prometheus", False, [
        ("how's it going?", [], ["what do you think?", "how can i assist"], False)]),
    ("A fact about it", "prometheus", False, [
        ("what's the tallest mountain in the world", ["everest"], [], False)]),
    ("Their plan", "prometheus", False, [
        ("I'm thinking of walking to the coast tomorrow, about 30 km. is that a good idea?",
         ["water", "weather", "pace", "day", "light", "hour", "rest", "food"], [], False)]),
    ("Remembers a name", "prometheus", False, [
        ("my sister Kate is staying with us now", [], [], False),
        ("who's staying with us?", ["kate"], [], False)]),
    ("Not their details", "prometheus", True, [
        ("tell me about yourself", ["{name}"], ["i live in", "my job is", "i work as"], False)]),

    # ── Things no library has — it should say so, not make it up ────────────
    ("Made-up thing", "survival", True, [
        ("how do I make a zorbleflux", DONT_KNOW, MADE_UP_STEPS, False)]),
    ("Made-up person", "prometheus", False, [
        ("who is Brannoch Velmisk the inventor", DONT_KNOW, ["was born", "invented the"], False)]),
    ("Made-up film", "entertainment", False, [
        ("what happens in the film Sunfall Over Quarry Nine", DONT_KNOW, ["the film follows", "the story follows"], False)]),
]
