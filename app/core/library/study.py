"""
Study a topic while online (owner, 2026-12-09: "while prometheus has an internet
connection, you can task it with learning as much as it can about a topic, like
coding … taking everything down in md files, in obsidian file structure … default
to c style procedural … similarly for all other deductive skills").

Then: "learn c coding, python, physics, mathematics, and electronics … focus on
university material, concepts theory and all for it to write in its own words
… to essentially teach itself that subject and apply those teachings later".

What it really does: the models themselves can't be retrained here, so what
it learns is written down. While the PC is online it reads Wikibooks (whole
university textbooks: calculus, physics, electronics, C, Python…), Wikipedia
and Wikiversity (course pages) through their public API and turns each page
into a study note it writes for itself — concepts, the theory behind them,
formulas, a worked example, pitfalls — in its own plain words, but only what
the page says — then links the notes to each other. The notes go
on the library's "study" shelf, which every section reads, so answers and the
code it writes draw on them from then on, offline.

    knowledge_base/study/<Topic>/                    one folder per subject (owner, 2026-12-10:
                                                     "separated into sections by topic")
        <Topic> (index).md                           the subject's index: every note, grouped
        <Page>.md                                    one note per page read; a page another
                                                     subject reads too stays in the first one's
                                                     folder and is linked from both indexes
    <vault>/Prometheus/Study/<Topic>/…               the same, for Obsidian's graph view
    memory/study/state.json                  what's been read and what's next

Step 1: find pages — search both wikis for the topic (Wikibooks first for
        programming topics), best matches first
Step 2: read the best one not read yet; keep its parts that are about the topic
Step 3: the model writes the note (NOTE_SYSTEM); lines the page doesn't back up
        are dropped; a Python example is run in the sandbox to check it
Step 4: the page's links go on the list, scored by how on-topic they are
Step 5: until the time's up (or Stop): back to Step 2
Step 6: links between the notes ("Related"), the topic's index, the vault copy

No Qt here: ui/panels/study_page.py runs it on a thread. The network part is
one function (`fetch`) so the tests can stand in for Wikipedia.
"""

import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

KB_SHELF = Path("knowledge_base") / "study"
STATE = Path("memory") / "study" / "state.json"
# Searched in this order: textbooks first, then the encyclopedia, then course pages
WIKIS = {"wikibooks": "en.wikibooks.org", "wikipedia": "en.wikipedia.org", "wikiversity": "en.wikiversity.org"}
WIKI_NAMES = {"wikibooks": "Wikibooks", "wikipedia": "Wikipedia", "wikiversity": "Wikiversity"}
SEARCH_BONUS = {"wikibooks": 0.3, "wikipedia": 0.15, "wikiversity": 0.0}
LICENCE = "CC BY-SA 4.0"
# A plain name for us, no personal details (Wikimedia asks clients to say what they are)
USER_AGENT = "PrometheusStudy/1.0 (offline survival companion; study mode)"
PAUSE = 0.3                  # seconds between requests — gentle on the wikis
SOURCE_WORDS = 1200          # how much of a page the model reads
MIN_WORDS = 120              # shorter pages (stubs, lists of links) are skipped

CODING_WORDS = {"programming", "program", "code", "coding", "software", "algorithm", "algorithms",
                "python", "c", "c++", "rust", "java", "javascript", "go", "assembly", "compiler",
                "data", "structures", "sql", "bash", "shell", "lua", "fortran", "pascal"}

# How the code it writes should look (core/code_styles.py — C-style procedural
# unless Settings say otherwise; owner: "default to c style procedural type coding")
from core.code_styles import STYLES as _STYLES  # noqa: E402
STYLE = {key: s.line() for key, s in _STYLES.items()}

# How deep the notes go (the Study page's "Level"): university = concepts and
# the theory behind them, formulas, worked examples; practical = how to do it
LEVELS = {
    "university": ("You are teaching yourself a university subject from a reference page. Write the note "
                   "in your own plain words, the way you would explain it to yourself so you can use it "
                   "later — but use ONLY what the page says."),
    "practical": "You turn a reference page into a practical study note for yourself. Use ONLY what the page says.",
}
NOTE_SYSTEM = (
    "{level}\n"
    "Reply with exactly these labelled parts, in this order:\n"
    "IN SHORT: one or two sentences: what this is.\n"
    "CONCEPTS:\n- up to 6 lines, each a term or idea and what it means\n"
    "THEORY:\n- up to 6 lines: why it works and how the ideas connect, step by step\n"
    "FORMULAS:\n- each formula from the page, then what each symbol means\n"
    "EXAMPLE:\n{example}\n"
    "RULES OF THUMB:\n- up to 4 lines: how to use it well\n"
    "WATCH OUT:\n- up to 3 lines: common mistakes or misunderstandings the page mentions\n"
    "Leave a part as NONE when the page has nothing for it. No other text."
)
EXAMPLE_CODE = ("a short example in a ```<language> block — in the language the page is about, else "
                "Python — written in this style: {style}")
EXAMPLE_PLAIN = "a short worked example from the page, step by step with the numbers, or NONE"


# ── Small helpers ─────────────────────────────────────────────────────────────

def source_label(wiki: str) -> str:
    """"wikibooks" → "Wikibooks"; "site:docs.python.org/3/tutorial/" → "docs.python.org"."""
    if wiki.startswith("site:"):
        return wiki[5:].split("/")[0]
    return WIKI_NAMES.get(wiki, "Wikipedia")


def slug(title: str) -> str:
    """A page or topic title as a file name Obsidian links to: "C Programming/Pointers" → "C Programming - Pointers"."""
    name = re.sub(r'[\\/:*?"<>|#^\[\]]+', " - ", title).strip(" .-")
    return re.sub(r"\s+", " ", name)[:120] or "Untitled"


def topic_dir(shelf: Path, topic: str) -> Path:
    """The subject's own folder on the study shelf — inside its field's folder
    when it has one (study/Software/Python (programming language)/)."""
    field = field_of(topic)
    return Path(shelf) / field / slug(topic) if field else Path(shelf) / slug(topic)


# ── Fields: subjects grouped into folders (owner, 2026-12-10: "a software folder
#    when you have c programming, software architecture, python") ─────────────────
# First match wins, so the order matters (software architecture is Software, not
# Engineering; electromagnetism is Physics). A subject matching none stays at the top.
FIELDS = [
    ("Software", r"programming|software|(?<!monty )python|javascript|typescript|\bjava\b|c\+\+|c#|\bc\b|\brust\b|golang|"
                 r"kotlin|\bswift\b|\bruby\b|\bphp\b|\bperl\b|haskell|\blisp\b|\bsql\b|database|algorithm|"
                 r"data structures?|computer science|computing|operating systems?|\blinux\b|\bunix\b|compilers?|"
                 r"web development|\bhtml\b|\bcss\b|\bgit\b|design patterns?|object.oriented|machine learning|"
                 r"artificial intelligence|neural networks?|computer network|cryptograph|cyber"),
    ("Medicine", r"anatomy|physiology|medicine|medical|first aid|pharmacolog|surgery|nursing|diseases?|pathology|"
                 r"wounds?|trauma|dentistry|nutrition|emergency care|infections?"),
    ("Electronics", r"electronics?|electrical|circuits?|\bohm|voltage|semiconductors?|transistors?|"
                    r"microcontrollers?|arduino|raspberry pi|\bradio\b|antennas?|solar (?:panels?|power|cells?)|"
                    r"batter(?:y|ies)|wiring|soldering|signal processing"),
    ("Chemistry", r"chemistry|chemical|\belements?\b|organic|inorganic|biochemistry|reactions?|acids?|\bsoap|metallurgy"),
    ("Physics", r"physics|mechanics|thermodynamics|optics|quantum|relativity|electromagnet|kinematics|dynamics|"
                r"acoustics|fluids?|nuclear|astrophysics|astronomy|planets?|stars?"),
    ("Mathematics", r"\bmath|maths|mathematics|calculus|algebra|geometry|trigonometry|statistics|probability|"
                    r"differential equations?|number theory|topology|arithmetic|\blogic\b"),
    ("Biology", r"biology|botany|zoology|ecology|genetics|microbiology|mycology|fungi|evolution|\bgenus\b|"
                r"species|plants?|animals?|insects?"),
    ("Engineering", r"engineering|machining|metalwork|welding|blacksmith|carpentry|woodwork|construction|structural|"
                    r"materials science|architecture|mechanisms?|engines?"),
    ("Farming", r"farming|agriculture|gardening|soil|crops?|livestock|horticulture|permaculture|beekeeping|"
                r"composting|orchards?"),
    ("Survival", r"survival|bushcraft|foraging|navigation|shelters?|fire.?making|water purification|hunting|"
                 r"trapping|fishing|tracking"),
]
_FIELD_RES = [(name, re.compile(pat, re.I)) for name, pat in FIELDS]


def field_of(topic: str) -> str:
    """
    "Python (programming language)" → "Software"; a subject matching no field → "".
    A name with a meaning in brackets goes by the brackets: "Python (genus)" is
    Biology, "Java (island of Indonesia)" has no field.
    """
    m = re.search(r"\(([^)]+)\)\s*$", topic or "")
    text = m.group(1) if m else (topic or "")
    for name, pat in _FIELD_RES:
        if pat.search(text):
            return name
    return ""


# Words that don't change what a subject IS ("python programming" = "Python
# (programming language)"; but "quantum physics" isn't "physics")
_FILLER = {"programming", "language", "languages", "coding", "code", "learn", "learning", "basics", "basic",
           "intro", "introduction", "fundamentals", "the", "of", "for", "beginners", "beginner", "course",
           "tutorial", "study", "studies", "how", "to", "and", "a", "an", "in", "guide"}


def _subject_words(topic: str) -> frozenset:
    words = re.findall(r"[a-z0-9+#]+", (topic or "").lower())
    return frozenset(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in _FILLER)


def same_subject(a: str, b: str) -> bool:
    """Two names for one subject: the same words once the filler is gone."""
    wa, wb = _subject_words(a), _subject_words(b)
    return bool(wa) and wa == wb


def existing_subject(topic: str, state_path: Path = None) -> str:
    """The subject already studied under another name ("" if none)."""
    for name in _load_state(state_path).get("topics", {}):
        if name != topic and same_subject(name, topic):
            return name
    return ""


def merge(keep: str, drop: str, shelf: Path = None, state_path: Path = None, vault: Optional[Path] = None,
          style: str = "procedural") -> int:
    """
    Two subjects that are one (owner: "auto consolidate"): `drop`'s notes,
    reading list, time and self-test go to `keep`; its notes move into
    `keep`'s folder; its index goes. Returns the notes it brought.
    """
    shelf = Path(shelf or KB_SHELF)
    state = _load_state(state_path)
    a, b = state["topics"].get(keep), state["topics"].get(drop)
    if a is None or b is None or keep == drop:
        return 0
    added = [k for k in b.get("pages", []) if k not in a.get("pages", [])]
    a.setdefault("pages", []).extend(added)
    seen = {(q.get("wiki"), q.get("title")) for q in a.get("queue", [])}
    a.setdefault("queue", []).extend(q for q in b.get("queue", []) if (q.get("wiki"), q.get("title")) not in seen)
    a.setdefault("skipped", []).extend(b.get("skipped", []))
    a["weak"] = list(dict.fromkeys(a.get("weak", []) + b.get("weak", [])))
    a["seconds"] = a.get("seconds", 0) + b.get("seconds", 0)
    a["updated"] = max(a.get("updated", ""), b.get("updated", ""))
    for key in a["pages"]:
        v = state["pages"].get(key)
        if v:
            v["topics"] = list(dict.fromkeys([keep] + [t for t in v.get("topics", []) if t != drop]))
    del state["topics"][drop]
    _save_state(state, state_path)
    # Its index goes; its notes move into keep's folder (organise); keep's index is written again
    old_index = topic_dir(shelf, drop) / index_name(drop)
    _unlink(_vault_twin(shelf, old_index, vault))
    _unlink(old_index)
    organise(shelf, state_path, vault, say=lambda s: None)
    state = _load_state(state_path)
    write_index(shelf, state, keep, style)
    _remove_empty(shelf)
    return len(added)


def consolidate(shelf: Path = None, state_path: Path = None, vault: Optional[Path] = None,
                style: str = "procedural") -> List[Tuple[str, str]]:
    """Every pair of subjects that are one, merged (into the one with more notes). → [(kept, merged in)]."""
    done = []
    while True:
        names = list(_load_state(state_path).get("topics", {}).items())
        pair = next(((x, y) for i, (x, tx) in enumerate(names) for (y, ty) in names[i + 1:]
                     if same_subject(x, y)), None)
        if pair is None:
            return done
        x, y = pair
        t = dict(names)
        keep, drop = (x, y) if len(t[x].get("pages", [])) >= len(t[y].get("pages", [])) else (y, x)
        merge(keep, drop, shelf, state_path, vault, style)
        done.append((keep, drop))


def _remove_empty(folder: Path):
    """Empty folders left after notes moved (deepest first; the folder itself stays)."""
    if not folder or not Path(folder).is_dir():
        return
    for d in sorted((p for p in Path(folder).rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        try:
            if not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass


# ── Which meaning? (owner, 2026-12-10: "learn python … choose the programming
#    language, the snake, monty python") ──────────────────────────────────────────
# Sections of a disambiguation page that are worth studying (Java the island
# AND Java the language: ask) — not just journals, bands and places (Physics: don't)
_STUDY_SECTIONS = re.compile(r"comput|science|math|medic|biolog|anim|plant|snake|engineer|chem|physic|"
                             r"technolog|software|electron|agricult", re.I)
# A word with its own article is only asked about when a computing meaning clashes
# (Java, Rust — not "calculus", whose others are a spider and tooth plaque)
_ASK_SECTIONS = re.compile(r"comput|software|programming", re.I)
# Meanings nobody studies: a film, an album, a company, a journal…
_NOT_STUDY = re.compile(r"^(?:an?|the)?\s*(?:\d{4}\s+)?(?:[\w-]+\s+){0,3}(?:film|album|song|single|band|company|"
                        r"journal|magazine|newspaper|brand|novel|video game|tv series|television series|"
                        r"episode|character|ship|footballer|rapper|singer|hamlet|village|town|roller coaster|ride|"
                        r"amusement|horse|racehorse)\b", re.I)
_SKIP_MEANINGS = re.compile(r"^(people|persons?|places?|geography|united states|companies|businesses|ships|"
                            r"sports?|music|albums?|songs?|extended plays|other uses|see also|transport|vehicles|"
                            r"fictional|roller coasters?|amusement|weaponry|war|military|journals?|film|television|"
                            r"games?|brands?|products?)", re.I)


def meanings(topic: str, wiki=None, limit: int = 8) -> List[Dict[str, str]]:
    """
    [{"topic", "about"}] when the subject could mean different things, else [].
    Step 1: Wikipedia's page for the word: a list of meanings → ask
    Step 2: a real article, but "<word> (disambiguation)" has a meaning in a
            field worth studying → ask (the article's own meaning first)
    Step 3: each line "Title, what it is" under a section kept (no people,
            places, companies…); "Monty Python or the Pythons" → "Monty Python"
    Offline, or anything odd → [] (study what they typed).
    """
    wiki = wiki or Wiki("wikipedia", "en.wikipedia.org")
    topic = " ".join((topic or "").split())
    if not topic or len(topic.split()) > 3:
        return []

    def look(title):
        # one try, no waiting: a busy Wikipedia means "don't ask", not a 50 s wait
        params = dict(action="query", titles=title, redirects=1, prop="pageprops|extracts",
                      ppprop="disambiguation", explaintext=1, exsectionformat="plain", format="json",
                      formatversion="2")
        d = wiki.fetch(f"{wiki.base}/w/api.php?" + urllib.parse.urlencode(params))
        pages = (d.get("query") or {}).get("pages") or [{}]
        p = pages[0]
        if p.get("missing"):
            return None
        return {"title": p.get("title", title), "text": p.get("extract") or "",
                "disambiguation": "disambiguation" in (p.get("pageprops") or {})}
    try:
        main = look(topic)
        if main and main["disambiguation"]:
            page, first, main_field = main, None, ""
        else:
            page = look(f"{topic} (disambiguation)")
            if not page or not page["disambiguation"]:
                return []
            first = None
            if main:                                   # the article's own meaning, from the page's first line
                lead = (page["text"].strip().splitlines() or [""])[0].rstrip(".")
                what = re.search(r"\bis (?:an?|the) (.+)$", lead)
                short = re.split(r"\b(?:that|which|who|whose|where|concerned|used|located|found|formed|made|"
                                 r"produced|caused)\b|,", what.group(1))[0] if what else ""
                short = re.sub(r"\s+(?:by|of|in|from|for|with|to|on|at)$", "", " ".join(short.split()[:4]))
                first = {"topic": f"{main['title']} ({short})" if short else main["title"], "about": lead}
                main_field = field_of(re.sub(re.escape(topic), " ", lead, flags=re.I))
    except Exception:
        return []
    out, section, worth = [], "", False
    word = topic.lower().split()[0]
    for line in page["text"].splitlines():
        line = line.strip()
        if not line or line.endswith(":") or line.lower().startswith(f"{word} is ") or \
                line.lower().startswith(f"{word} most commonly"):
            continue
        if "," not in line and len(line.split()) <= 5:
            section = line                             # a heading ("Snakes", "Computing")
            continue
        if _SKIP_MEANINGS.match(section or ""):
            continue
        if first is not None and not _ASK_SECTIONS.search(section or ""):
            continue                     # a real article first: only a clashing computing meaning
        title, _, about = line.partition(",")
        title = re.sub(r"\s+or\s+.+$", "", title.strip())     # "Monty Python or the Pythons"
        about = about.strip().rstrip(".")
        if word not in title.lower() or len(title) > 60 or title.lower() == topic.lower() or \
                title.count("(") != title.count(")"):
            continue                                   # (a bare "Python, a compiler…" can't be told apart)
        if _NOT_STUDY.search(about) or any(o["topic"].lower() == title.lower() for o in out):
            continue
        out.append({"topic": title, "about": about})
        if first is not None:
            # worth asking only if it's a different field from the article's own
            # meaning (Java the island vs the language — not "AP Chemistry")
            mine = field_of(re.sub(word, " ", f"{title} {about}", flags=re.I))
            if mine and mine != main_field:
                worth = True
    if first is not None:
        if not worth:
            return []                                  # Physics: the others are journals and bands
        out.insert(0, first)
    return out[:limit] if len(out) >= 2 else []


def index_name(topic: str) -> str:
    """"Ohm's law (index).md" — not just "Ohm's law.md": a page can have the subject's name."""
    return f"{slug(topic)} (index).md"


def home_topics(state: Dict) -> Dict[str, str]:
    """{page key: the subject whose folder it lives in} — the first subject that listed it."""
    home: Dict[str, str] = {}
    for name, t in state.get("topics", {}).items():
        for key in t.get("pages", []):
            home.setdefault(key, name)
    for key, v in state.get("pages", {}).items():
        if key not in home:
            home[key] = (v.get("topics") or ["Other"])[0]
    return home


def subject_of_notes(shelf: Path = None, state_path: Path = None) -> Dict[str, str]:
    """{note's library name: subject} — the library mind map groups the study shelf
    by these (the library names a file as tools/ingest.py does: titles.source_key)."""
    from core.library.titles import source_key
    state = _load_state(state_path)
    out = {}
    for name in state.get("topics", {}):
        out[source_key(Path(index_name(name)))] = name
    home = home_topics(state)
    for key, v in state.get("pages", {}).items():
        out[source_key(Path(v["file"]))] = home.get(key, "Other")
    return out


def organise(shelf: Path = None, state_path: Path = None, vault: Optional[Path] = None,
             say: Callable[[str], None] = print) -> Dict[str, int]:
    """
    Notes from before subjects had folders (knowledge_base/study/pages/, the
    index beside it) → each subject's own folder. Safe to run again: it only
    moves what isn't where it belongs.
    Step 1: each note → its subject's folder; the state follows (file paths)
    Step 2: each old index (<Topic>.md at the top) → <Topic>/<Topic> (index).md
    Step 3: the empty pages/ folder goes
    Step 4: the Obsidian copy: the old Study/pages and Study/<Topic>.md copies go
            (only if unchanged since copied), and each subject is copied afresh
    """
    shelf = Path(shelf or KB_SHELF)
    state = _load_state(state_path)
    home = home_topics(state)
    moved = indexes = 0
    gone_from: List[Tuple[Path, Path]] = []          # (old place, new place) — for the Obsidian copies
    # Step 1
    for key, v in state.get("pages", {}).items():
        old = Path(v["file"])
        want = topic_dir(shelf, home.get(key, "Other")) / old.name
        if old == want or (old.exists() and want.exists() and old.resolve() == want.resolve()):
            continue
        if old.exists():
            want.parent.mkdir(parents=True, exist_ok=True)
            if want.exists():
                say(f"  ! {want} is there already — {old.name} left where it is")
                continue
            shutil.move(str(old), str(want))
            gone_from.append((old, want))
            moved += 1
        elif not want.exists():
            continue                                    # gone from both: nothing to point at
        v["file"] = str(want)
    # Step 2: the index, from wherever it is (the top of the shelf before subject
    # folders; the subject's folder before field folders) to where it belongs
    for name in state.get("topics", {}):
        want = topic_dir(shelf, name) / index_name(name)
        found = [shelf / f"{slug(name)}.md"] + list(shelf.rglob(index_name(name)))
        for old in found:
            if not old.exists() or old.resolve() == want.resolve():
                continue
            want.parent.mkdir(parents=True, exist_ok=True)
            if want.exists():
                old.unlink()                            # a newer index is there already
            else:
                shutil.move(str(old), str(want))
                gone_from.append((old, want))
            indexes += 1
    _save_state(state, state_path)
    # Step 3
    old_pages = shelf / "pages"
    left = sorted(old_pages.glob("*.md")) if old_pages.is_dir() else []
    if old_pages.is_dir() and not left:
        try:
            old_pages.rmdir()
        except OSError:
            pass
    elif left:
        say(f"  ! {len(left)} note(s) in {old_pages} aren't in the study list — left there: "
            + ", ".join(p.name for p in left[:5]))
    # Step 4
    copied = 0
    if vault and Path(vault).is_dir():
        dest = Path(vault) / "Prometheus" / "Study"
        old_vault_pages = dest / "pages"
        for p in sorted(old_vault_pages.glob("*.md")) if old_vault_pages.is_dir() else []:
            mine = next((Path(v["file"]) for v in state["pages"].values() if Path(v["file"]).name == p.name), None)
            if mine is not None and mine.exists() and mine.read_bytes() == p.read_bytes():
                p.unlink()
            elif mine is not None and mine.exists():
                say(f"  ! {p.name} in Obsidian was changed there — kept in Study/pages")
        for name in state.get("topics", {}):
            old = dest / f"{slug(name)}.md"
            if old.exists():
                old.unlink()                            # (made by the app; the new index replaces it)
        # Copies of moved notes at their old place: gone if unchanged (copied afresh below)
        for old, new in gone_from:
            twin = _vault_twin(shelf, old, vault) if _inside_shelf(shelf, old) else None
            if twin is not None and twin.exists() and new.exists() and twin.read_bytes() == new.read_bytes():
                twin.unlink()
        if old_vault_pages.is_dir() and not any(old_vault_pages.iterdir()):
            old_vault_pages.rmdir()
        for name, t in state.get("topics", {}).items():
            copied += _vault_copy(shelf, state, name, t, Path(vault))
        _remove_empty(dest)
    _remove_empty(shelf)
    return {"moved": moved, "indexes": indexes, "copied": copied}


def _inside_shelf(shelf: Path, p: Path) -> bool:
    try:
        Path(p).resolve().relative_to(Path(shelf).resolve())
        return True
    except ValueError:
        return False


# ── Forgetting (owner, 2026-12-10: "purge existing study material if the model
#    learned incorrect information") ─────────────────────────────────────────────

def _vault_twin(shelf: Path, f: Path, vault: Optional[Path]) -> Optional[Path]:
    """Where _vault_copy put this file in Obsidian (None if no vault, or not on the shelf)."""
    if not vault:
        return None
    try:
        rel = Path(f).resolve().relative_to(Path(shelf).resolve())
    except ValueError:
        return None
    return Path(vault) / "Prometheus" / "Study" / rel


def _unlink(p: Optional[Path]) -> bool:
    try:
        if p is not None and p.exists():
            p.unlink()
            return True
    except OSError:
        pass
    return False


def _drop_links(folder: Path, gone: set):
    """[[links]] to deleted notes taken out of what's left (indexes and Related lines)."""
    if not gone or not folder.is_dir():
        return
    pattern = re.compile(r"\[\[(" + "|".join(re.escape(g) for g in sorted(gone)) + r")\]\]")
    for p in folder.rglob("*.md"):
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        if not pattern.search(text):
            continue
        lines = []
        for line in text.splitlines():
            if re.fullmatch(r"- \[\[[^\]]+\]\]", line.strip()) and pattern.search(line):
                continue                                 # an index entry: the whole line goes
            line = pattern.sub("", line)
            line = re.sub(r"(\s*·\s*)+", " · ", line).strip(" ·") if "·" in line else line
            lines.append(line)
        new = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
        new = re.sub(r"## Related\n(?=\n|$)", "", new)  # a Related heading with nothing left
        p.write_text(new, encoding="utf-8")


def forget(topic: Optional[str] = None, shelf: Path = None, state_path: Path = None,
           vault: Optional[Path] = None) -> Dict[str, int]:
    """
    Forget a subject (or, with topic=None, everything studied).
    Step 1: each of its notes that no other subject uses: the file, its Obsidian
            copy and its record go (its passages leave the library at the next
            `ingest --tidy`, which the window runs)
    Step 2: notes another subject still uses stay, for that subject — moved
            into that subject's folder (organise)
    Step 3: the subject's index, its record (queue, self-test) and empty folders
    Studying it again later reads everything afresh.
    Returns {"deleted": notes deleted, "kept": notes kept for other subjects}.
    """
    shelf = Path(shelf or KB_SHELF)
    state = _load_state(state_path)
    names = [topic] if topic else list(state.get("topics", {}))
    names = [n for n in names if n in state.get("topics", {})]
    others = {k for n, t in state["topics"].items() if n not in names for k in t.get("pages", [])}
    deleted = kept = 0
    gone = set()
    # Step 1 + 2
    for name in names:
        for key in list(state["topics"][name].get("pages", [])):
            v = state["pages"].get(key)
            if not v:
                continue
            if key in others:
                v["topics"] = [n for n, t in state["topics"].items()
                               if n not in names and key in t.get("pages", [])]     # the subjects still using it
                kept += 1
                if topic_dir(shelf, name) in Path(v["file"]).parents:
                    _unlink(_vault_twin(shelf, Path(v["file"]), vault))   # it moves (organise re-copies it)
                continue
            f = Path(v["file"])
            _unlink(_vault_twin(shelf, f, vault))
            if _unlink(f):
                deleted += 1
            gone.add(f.stem)
            del state["pages"][key]
    # Step 3
    for name in names:
        index = topic_dir(shelf, name) / index_name(name)
        _unlink(_vault_twin(shelf, index, vault))
        _unlink(index)
        gone.add(index.stem)
        del state["topics"][name]
    _save_state(state, state_path)
    if kept:
        organise(shelf, state_path, vault, say=lambda s: None)
    _drop_links(shelf, gone)
    if vault:
        _drop_links(Path(vault) / "Prometheus" / "Study", gone)
    for name in names:
        for folder in (topic_dir(shelf, name), _vault_twin(shelf, topic_dir(shelf, name), vault)):
            try:
                if folder is not None and folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            except OSError:
                pass
    _notes_cache.clear()
    return {"deleted": deleted, "kept": kept}


def forget_missing(state_path: Path = None) -> int:
    """
    Notes deleted outside Study (the Library mind map's Trash, by hand): out of
    its records too, so the subjects' counts and self-tests match what's there.
    They may be read again — and written afresh — on a later run.
    """
    state = _load_state(state_path)
    missing = [k for k, v in state.get("pages", {}).items() if not Path(v["file"]).exists()]
    for key in missing:
        del state["pages"][key]
    for t in state.get("topics", {}).values():
        t["pages"] = [k for k in t.get("pages", []) if k not in missing]
        if "weak" in t:
            t["weak"] = [k for k in t["weak"] if k not in missing]
    if missing:
        _save_state(state, state_path)
    return len(missing)


def write_index(shelf: Path, state: Dict, topic: str, style: str = "procedural"):
    """The subject's own note: every page read for it, Wikibooks chapters grouped by book."""
    t = state["topics"][topic]
    groups: Dict[str, List[str]] = {}
    for key in t.get("pages", []):
        v = state["pages"].get(key)
        if not v:
            continue
        # A Wikibooks/Wikiversity book: its front page and chapters together
        group = (f"{v['title'].split('/')[0]} ({source_label(v['wiki'])})"
                 if v["wiki"] in ("wikibooks", "wikiversity") else source_label(v["wiki"]))
        groups.setdefault(group, []).append(Path(v["file"]).stem)
    lines = ["---", f"topic: {topic}", f"pages: {len(t.get('pages', []))}", f"updated: {t.get('updated', '')}",
             "---", f"# {topic}", "",
             f"What Prometheus has read about {topic}: Wikibooks, Wikipedia and Wikiversity "
             f"({LICENCE}) and the websites listed below. "
             "Each note keeps only what its page says.", ""]
    if is_coding(topic):
        lines += ["## How its code is written", STYLE.get(style, STYLE["procedural"]) + ".", ""]
    for group in sorted(groups):
        lines += [f"## {group}"] + [f"- [[{name}]]" for name in sorted(groups[group], key=str.lower)] + [""]
    folder = topic_dir(shelf, topic)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / index_name(topic)).write_text("\n".join(lines), encoding="utf-8")


def _page_names(state: Dict) -> Dict[Tuple[str, str], str]:
    """{(source, title or address, any case): page key} — every page there's a note for."""
    out = {}
    for key, v in state.get("pages", {}).items():
        if not Path(v.get("file", "")).exists():
            continue
        for name in (v.get("title", ""), v.get("url", ""), key.split(":", 1)[-1]):
            if name:
                out[(v["wiki"], _norm_title(name))] = key
    return out


def _norm_title(t: str) -> str:
    """"C_Programming/Pointers" = "c programming/pointers" (and a site's address without its #part)."""
    return " ".join((t or "").replace("_", " ").split()).lower().split("#")[0].rstrip("/")


def _vault_copy(shelf: Path, state: Dict, topic: str, t: Dict, vault: Path) -> int:
    """One subject into <vault>/Prometheus/Study/, laid out as on the shelf. Returns files copied."""
    dest = Path(vault) / "Prometheus" / "Study"
    n = 0
    try:
        files = [topic_dir(shelf, topic) / index_name(topic)]
        files += [Path(state["pages"][k]["file"]) for k in t.get("pages", []) if k in state["pages"]]
        for f in files:
            if not f.exists():
                continue
            try:
                rel = f.resolve().relative_to(Path(shelf).resolve())
            except ValueError:
                rel = Path(slug(topic)) / f.name
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
            n += 1
    except OSError:
        pass
    return n


def is_coding(topic: str) -> bool:
    words = set(re.findall(r"[a-z+#]+", topic.lower()))
    return bool(words & CODING_WORDS)


def topic_words(topic: str) -> List[str]:
    from core.ai.librarian import subject_words
    return subject_words(topic) or [w for w in re.findall(r"[a-z0-9+#]+", topic.lower()) if len(w) > 1]


def on_topic(topic: str, text: str) -> float:
    """0–1: how much of the topic's words the text has (typos and word endings allowed)."""
    from core.ai.librarian import coverage
    hits, wanted = coverage(topic, text)
    if not wanted:
        words = topic_words(topic)
        low = text.lower()
        return sum(w in low for w in words) / len(words) if words else 0.0
    return hits / wanted


# Pages ABOUT a film, TV series, band, novel, game… (owner, 2026-12-10: "i set it to
# learn anatomy and its learning greys anatomy") — skipped unless the subject is
# that kind of thing. Told by the title's brackets ("Anatomy (film)") or the
# page's opening line ("Grey's Anatomy is an American medical drama television
# series…"); a search snippet is checked the same way.
MEDIA_WORDS = {"film", "films", "movie", "movies", "tv", "television", "series", "show", "shows", "album",
               "song", "songs", "band", "novel", "novels", "game", "games", "episode", "episodes", "anime",
               "manga", "comic", "comics", "podcast", "music", "musical", "sitcom", "drama", "character"}
_MEDIA_TITLE = re.compile(r"\((?:[^)]*\s)?(film|tv series|television series|miniseries|series|album|song|single|"
                          r"novel|book|band|musician|singer|rapper|video game|game|episode|play|musical|comics?|"
                          r"manga|anime|magazine|podcast|soundtrack|ep|franchise|character|tv program(?:me)?)\)\s*$",
                          re.I)
_MEDIA_LEAD = re.compile(
    r"\b(?:is|was|are|were)\s+(?:an?|the)\s+(?:[\w'’-]+\s+){0,7}?"
    r"(?:(?:television|tv|web|streaming)\s+(?:series|show|programme|program|drama|sitcom|miniseries|film)|"
    r"film|movie|album|song|single|novel|rock band|band|video game|episode|soap opera|sitcom|musical|"
    r"comic(?: book)?|manga|anime|podcast|soundtrack|record label|fictional character)\b", re.I)


def is_media(title: str, text: str, topic: str) -> bool:
    """A page about a film, show, band, book, game… while the subject isn't one of those."""
    if set(re.findall(r"[a-z]+", topic.lower())) & MEDIA_WORDS:
        return False
    if _MEDIA_TITLE.search(title or ""):
        return True
    lead = re.sub(r"\([^)]*\)", "", " ".join((text or "").split()[:60]))
    first = re.split(r"(?<=[.!?])\s+", lead)[:2]
    return bool(_MEDIA_LEAD.search(" ".join(first)))


def default_fetch(url: str, timeout: float = 20) -> Dict:
    """GET → JSON. The system proxy is used (a study run needs the internet anyway)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class Wiki:
    """One MediaWiki (Wikipedia, Wikibooks) through its public API."""

    def __init__(self, name: str, host: str, fetch: Callable[[str], Dict] = None, base: str = ""):
        self.name, self.host = name, host
        self.fetch = fetch or default_fetch
        self.base = base or f"https://{host}"
        self._last = 0.0
        self.waits = 0                       # times it was asked to slow down

    def _get(self, **params) -> Dict:
        wait = PAUSE - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        params.update(format="json", formatversion="2")
        url = f"{self.base}/w/api.php?" + urllib.parse.urlencode(params)
        # "Too many requests" / "busy": wait as long as it asks (else 5, 10, 20 s), up to 4 tries
        for attempt in range(4):
            try:
                return self.fetch(url)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503) or attempt == 3:
                    raise
                try:
                    wait = float(e.headers.get("Retry-After") or 0)
                except (TypeError, ValueError):
                    wait = 0
                self.waits += 1
                time.sleep(min(60.0, wait or 5 * 2 ** attempt))

    def search(self, query: str, limit: int = 10) -> List[Dict]:
        """[{"title", "snippet"}] — best first."""
        data = self._get(action="query", list="search", srsearch=query, srlimit=limit, srnamespace=0)
        out = []
        for r in (data.get("query") or {}).get("search") or []:
            snippet = re.sub(r"<[^>]+>", "", r.get("snippet", ""))
            out.append({"title": r.get("title", ""), "snippet": snippet})
        return out

    def page(self, title: str) -> Optional[Dict]:
        """{"title", "text", "url", "links"} (plain text with == Section == lines), or None."""
        data = self._get(action="query", prop="extracts|info|links", titles=title, explaintext=1,
                         exsectionformat="wiki", inprop="url", plnamespace=0, pllimit="max", redirects=1)
        pages = (data.get("query") or {}).get("pages") or []
        if not pages or pages[0].get("missing"):
            return None
        p = pages[0]
        return {"title": p.get("title", title), "text": p.get("extract") or "",
                "url": p.get("fullurl") or f"https://{self.host}/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                "links": [l.get("title", "") for l in p.get("links") or []]}


# ── Other websites: free textbooks and documentation ─────────────────────────
#
# Owner, 2026-12-09: "don't just use wikipedia". Any site works (Study page ›
# "Also read"); these are read too when the subject matches — free, whole
# textbooks or the language's own documentation. A site is read from its start
# page, following links only within that part of the site (the book, not the
# whole website), and its robots.txt is respected.
SUGGESTED_SITES = [
    ({"python"}, "https://docs.python.org/3/tutorial/index.html"),
    ({"physics"}, "https://phys.libretexts.org/Bookshelves/University_Physics"),
    ({"mathematics", "maths", "math", "calculus"}, "https://math.libretexts.org/Bookshelves/Calculus"),
    ({"mathematics", "maths", "math", "algebra"}, "https://math.libretexts.org/Bookshelves/Linear_Algebra"),
    ({"chemistry"}, "https://chem.libretexts.org/Bookshelves/General_Chemistry"),
    ({"electronics", "electrical", "circuits"}, "https://www.allaboutcircuits.com/textbook/"),
]


def suggested_sites(topic: str) -> List[str]:
    words = set(re.findall(r"[a-z+#]+", topic.lower()))
    return [url for keys, url in SUGGESTED_SITES if words & keys]


def default_fetch_text(url: str, timeout: float = 20, most: int = 3_000_000) -> str:
    """GET → text (HTML pages; anything bigger than 3 MB is cut)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        kind = r.headers.get("Content-Type", "")
        if kind and "html" not in kind and "text" not in kind:
            return ""
        charset = r.headers.get_content_charset() or "utf-8"
        return r.read(most).decode(charset, "replace")


from html.parser import HTMLParser  # noqa: E402


class _PageText(HTMLParser):
    """
    An HTML page → plain text with == Heading == lines, its title, and its links.
    Menus, headers, footers, scripts and hidden parts are left out; when the page
    marks its main part (<main>, <article>, role="main"), only that is kept —
    online textbooks wrap every chapter in login bars and site menus.
    """
    SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg", "button",
            "select", "template", "iframe"}
    VOID = {"br", "img", "input", "meta", "link", "hr", "wbr", "source", "area", "base", "col", "embed", "track"}
    BLOCK = {"p", "div", "li", "tr", "br", "section", "article", "dd", "dt", "table", "blockquote", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.main_parts, self.links, self.title, self.h1 = [], [], [], "", ""
        self._skip = None              # [tag, depth] of the part being left out
        self._main = None              # [tag, depth] of the page's main part
        self._pre, self._head, self._in_title, self._link = 0, None, False, None

    def _put(self, text: str):
        self.parts.append(text)
        if self._main:
            self.main_parts.append(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            # Links count even in a menu: a textbook's chapter list is often its
            # sidebar (only links inside the book are followed — see Site.inside)
            self._link = (a["href"], [])
        if self._skip:
            if tag == self._skip[0] and tag not in self.VOID:
                self._skip[1] += 1
            return
        if tag == "title":
            self._in_title = True
            return
        hidden = "display:none" in (a.get("style") or "").replace(" ", "") or "hidden" in a
        if (tag in self.SKIP or a.get("role") in ("navigation", "banner", "contentinfo", "search") or hidden) \
                and tag not in self.VOID:
            self._skip = [tag, 1]
            return
        if self._main:
            if tag == self._main[0]:
                self._main[1] += 1
        elif tag in ("main", "article") or a.get("role") == "main":
            self._main = [tag, 1]
        if tag in ("h1", "h2", "h3", "h4"):
            self._head = (tag, [])
        elif tag == "pre":
            self._pre += 1
            self._put("\n")
        elif tag in self.BLOCK:
            self._put("\n")

    def handle_endtag(self, tag):
        if tag == "a" and self._link:
            self.links.append((self._link[0], " ".join("".join(self._link[1]).split())))
            self._link = None
        if self._skip:
            if tag == self._skip[0]:
                self._skip[1] -= 1
                if self._skip[1] <= 0:
                    self._skip = None
            return
        if tag == "title":
            self._in_title = False
            return
        if self._head and tag == self._head[0]:
            text = " ".join("".join(self._head[1]).split())
            if text:
                if tag == "h1" and not self.h1:
                    self.h1 = text
                else:
                    self._put(f"\n\n== {text.rstrip('¶#').strip()} ==\n")
            self._head = None
        elif tag == "pre":
            self._pre = max(0, self._pre - 1)
            self._put("\n")
        elif tag in self.BLOCK:
            self._put("\n")
        if self._main and tag == self._main[0]:
            self._main[1] -= 1
            if self._main[1] <= 0:
                self._main = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._link:
            self._link[1].append(data)
        if self._skip:
            return
        if self._head:
            self._head[1].append(data)
            return
        self._put(data if self._pre else re.sub(r"\s+", " ", data))

    def text(self) -> str:
        main = "".join(self.main_parts)
        out = main if len(main.split()) >= 60 else "".join(self.parts)
        out = re.sub(r"[ \t]+\n", "\n", out)
        return re.sub(r"\n{3,}", "\n\n", out).strip()


# Parts of a book that aren't teaching: front/back matter, index, glossary, licences
_NOT_CHAPTERS = re.compile(r"(^|/)(zz|00)[:_]|front[_ ]matter|back[_ ]matter|licens|glossary|(^|/)index($|[/_.])"
                           r"|detailed[_ ]licensing|table[_ ]of[_ ]contents|/answers?\b|_answers?\b|login|signup|"
                           r"register|search|print", re.I)


class Site:
    """
    One website (an online textbook, a language's documentation) read like a
    wiki: page(url) → {"title", "text", "url", "links"}; links only inside the
    start page's part of the site.
    """

    def __init__(self, start: str, fetch_text: Callable[[str], str] = None):
        parts = urllib.parse.urlparse(start)
        self.start = start
        self.host = parts.netloc
        # The book's own part of the site: ".../University_Physics" and ".../textbook/" are
        # folders; ".../tutorial/index.html" is a page in one
        path = parts.path or "/"
        last = path.rstrip("/").rsplit("/", 1)[-1]
        self.prefix = path if path.endswith("/") else (path.rsplit("/", 1)[0] + "/" if "." in last else path + "/")
        self.fetch_text = fetch_text or default_fetch_text
        self.name = "site:" + self.host + self.prefix
        self.waits = 0
        self._last = 0.0
        self._robots = None
        self.link_text: Dict[str, str] = {}

    def inside(self, url: str) -> bool:
        u = urllib.parse.urlparse(url)
        if url.rstrip("/") == self.start.rstrip("/"):
            return True
        if u.scheme not in ("http", "https") or u.netloc != self.host or not u.path.startswith(self.prefix):
            return False
        if _NOT_CHAPTERS.search(urllib.parse.unquote(u.path[len(self.prefix):])):
            return False
        return not re.search(r"\.(pdf|zip|png|jpe?g|gif|svg|mp4|mp3|tar|gz|exe|epub|docx?)$", u.path, re.I)

    def allowed(self, url: str) -> bool:
        """robots.txt says we may read it (no robots.txt, or it can't be read → yes)."""
        if self._robots is None:
            from urllib import robotparser
            self._robots = robotparser.RobotFileParser()
            try:
                self._robots.parse(self.fetch_text(f"{urllib.parse.urlparse(self.start).scheme}://{self.host}"
                                                   "/robots.txt").splitlines())
            except Exception:
                self._robots.parse([])
        return self._robots.can_fetch(USER_AGENT, url)

    def _get(self, url: str) -> str:
        wait = PAUSE * 3 - (time.time() - self._last)           # a little gentler than the wikis
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        for attempt in range(4):
            try:
                return self.fetch_text(url)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503) or attempt == 3:
                    raise
                try:
                    wait = float(e.headers.get("Retry-After") or 0)
                except (TypeError, ValueError):
                    wait = 0
                self.waits += 1
                time.sleep(min(60.0, wait or 5 * 2 ** attempt))
        return ""

    def page(self, url: str) -> Optional[Dict]:
        if not self.allowed(url):
            return None
        html = self._get(url)
        if not html:
            return None
        reader = _PageText()
        reader.feed(html)
        title = reader.h1 or reader.title.split(" - ")[0].split(" | ")[0].split(" — ")[0].strip() \
            or url.rsplit("/", 1)[-1]
        title = title.rstrip("¶#").strip()
        links, seen = [], set()
        # Plus addresses in the page's structured data (a chapter's sections, "hasPart")
        found = list(reader.links) + [(u.replace("\\/", "/"), "") for u in
                                      re.findall(r'https?:\\?/\\?/[^"\s<>\']+', html)]
        for href, text in found:
            full = urllib.parse.urljoin(url, href).split("#")[0]
            if full != url and full not in seen and self.inside(full):
                seen.add(full)
                links.append(full)
                if text:
                    self.link_text.setdefault(full, text)
        return {"title": " ".join(title.split()), "text": reader.text(), "url": url, "links": links}


# ── Step 2: the part of a page worth reading ──────────────────────────────────

_SECTION = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$", re.M)
_SKIP_SECTIONS = {"see also", "references", "external links", "further reading", "notes", "bibliography",
                  "sources", "citations", "footnotes"}


def sections(text: str) -> List[Tuple[str, str]]:
    """[(heading, body)] — the opening has heading ""."""
    out, last, heading = [], 0, ""
    for m in _SECTION.finditer(text):
        out.append((heading, text[last:m.start()].strip()))
        heading, last = m.group(2).strip(), m.end()
    out.append((heading, text[last:].strip()))
    return [(h, b) for h, b in out if b and h.lower() not in _SKIP_SECTIONS]


def readable_part(text: str, topic: str, words: int = SOURCE_WORDS) -> str:
    """
    The opening, then the sections with the most of the topic's words, in the
    page's own order, up to `words` words. A long page doesn't drown the model.
    """
    parts = sections(text)
    if not parts:
        return ""
    want = topic_words(topic)

    def score(part):
        low = (part[0] + " " + part[1]).lower()
        return sum(low.count(w) for w in want) / (1 + len(part[1].split()) / 200)
    chosen, used = {0}, len(parts[0][1].split())
    for i, part in sorted(enumerate(parts[1:], 1), key=lambda x: -score(x[1])):
        n = len(part[1].split())
        if used + n > words and used > words * 0.4:
            continue
        chosen.add(i)
        used += n
        if used >= words:
            break
    out = []
    for i in sorted(chosen):
        h, b = parts[i]
        out.append((f"## {h}\n" if h else "") + b)
    return " ".join("\n\n".join(out).split(" ")[:words + 200])


# ── Step 3: the note ──────────────────────────────────────────────────────────

_LABELS = {"IN SHORT": "short", "CONCEPTS": "ideas", "KEY IDEAS": "ideas", "THEORY": "theory",
           "FORMULAS": "formulas", "RULES OF THUMB": "rules", "EXAMPLE": "example", "WATCH OUT": "watch"}
_LABEL = re.compile(r"^\s*#*\s*\**\s*(IN SHORT|CONCEPTS|KEY IDEAS|THEORY|FORMULAS|RULES OF THUMB|EXAMPLE|WATCH OUT)"
                    r"\s*\**\s*:?\s*\**\s*(.*)$", re.I)
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.*)$")


@dataclass
class Note:
    title: str
    url: str
    wiki: str
    short: str = ""
    ideas: List[str] = field(default_factory=list)       # concepts
    theory: List[str] = field(default_factory=list)
    formulas: List[str] = field(default_factory=list)
    rules: List[str] = field(default_factory=list)
    example: str = ""
    example_lang: str = ""
    example_checked: str = ""        # "ran without errors" / "" (not run)
    watch: List[str] = field(default_factory=list)
    dropped: int = 0                 # lines the page didn't back up


def parse_note(reply: str) -> Dict[str, object]:
    """The model's labelled parts → {"short", "ideas", "rules", "example", "watch"}."""
    from core.ai.llm import strip_thinking
    parts: Dict[str, List[str]] = {k: [] for k in set(_LABELS.values())}
    current = None
    for line in strip_thinking(reply or "").splitlines():
        m = _LABEL.match(line)
        if m:
            current = _LABELS[m.group(1).upper()]
            rest = m.group(2).strip()
            if rest:
                parts[current].append(rest)
            continue
        if current:
            parts[current].append(line)
    out: Dict[str, object] = {}
    for key, lines in parts.items():
        if key == "example":
            out[key] = "\n".join(lines).strip()
            continue
        items = []
        for line in lines:
            m = _BULLET.match(line)
            text = (m.group(1) if m else line).strip()
            if text and text.upper().strip(".") != "NONE":
                items.append(text)
        out[key] = " ".join(items) if key == "short" else items
    if str(out.get("example", "")).strip().upper().strip(".") == "NONE":
        out["example"] = ""
    return out


def backed_up(line: str, source: str) -> bool:
    """
    Does the page say this? At least half of the line's telling words are in
    it — and for a line that's mostly symbols (a formula), most of its letters
    and numbers are: "V = I R" needs V, I and R on the page, so a formula the
    model made up is dropped.
    """
    from core.ai.librarian import coverage
    hits, wanted = coverage(line, source)
    if wanted and hits / wanted < 0.5:
        return False
    formula = line.split(" — ")[0].split(" - ")[0].split(", where")[0].split(" where ")[0]
    if "=" in formula:
        # Each side of the equation must be on the page (spaces and × · * left out:
        # "V = I R" matches "V = IR"; a made-up "E = mc^2" doesn't)
        def squash(t):
            return re.sub(r"[\s*×·⋅()\[\]{}]", "", t).lower()
        page = squash(source)
        sides = [squash(x) for x in formula.split("=") if squash(x)]
        return bool(sides) and all(side in page for side in sides)
    return True


def _braced(text: str, i: int) -> Tuple[str, int]:
    """The {…} group starting at text[i] (nested braces counted) → (inside, index after it)."""
    depth, j = 0, i
    while j < len(text):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i + 1:j], j + 1
        j += 1
    return text[i + 1:], len(text)


def _tex_to_plain(tex: str) -> str:
    r"""Enough LaTeX to read a formula: \frac{a}{b} → (a)/(b), \sqrt{x} → sqrt(x), x^{2} → x^2."""
    out, i = [], 0
    while i < len(tex):
        if tex.startswith("\\frac", i) or tex.startswith("\\tfrac", i) or tex.startswith("\\dfrac", i):
            j = tex.index("{", i) if "{" in tex[i:] else len(tex)
            a, j = _braced(tex, j)
            while j < len(tex) and tex[j] == " ":
                j += 1
            b, j = _braced(tex, j) if j < len(tex) and tex[j] == "{" else ("", j)
            out.append(f"({_tex_to_plain(a)})/({_tex_to_plain(b)})")
            i = j
        elif tex.startswith("\\sqrt", i) and "{" in tex[i:i + 7]:
            a, i = _braced(tex, tex.index("{", i))
            out.append(f"sqrt({_tex_to_plain(a)})")
        elif tex[i] == "\\":
            m = re.match(r"\\([A-Za-z]+)", tex[i:])
            word = m.group(1) if m else ""
            greek = {"cdot": "*", "times": "*", "Delta": "Δ", "delta": "δ", "pi": "π", "omega": "ω",
                     "Omega": "Ω", "mu": "μ", "theta": "θ", "lambda": "λ", "alpha": "α", "beta": "β",
                     "approx": "≈", "leq": "≤", "geq": "≥", "neq": "≠", "infty": "∞", "rho": "ρ",
                     "sigma": "σ", "tau": "τ", "phi": "φ", "epsilon": "ε", "varepsilon": "ε"}
            out.append(greek.get(word, ""))
            i += 1 + len(word) if word else 2
        elif tex[i] == "{":
            a, i = _braced(tex, i)
            out.append(_tex_to_plain(a))
        else:
            out.append(tex[i])
            i += 1
    return re.sub(r"\s+", " ", "".join(out)).strip()


def clean_math(text: str) -> str:
    r"""Wikipedia's plain text keeps formulas as {\displaystyle I={\frac {V}{R}}} — keep I=(V)/(R)."""
    out, i = [], 0
    key = "{\\displaystyle"
    while True:
        j = text.find(key, i)
        if j < 0:
            out.append(text[i:])
            break
        out.append(text[i:j])
        inner, i = _braced(text, j)
        out.append(_tex_to_plain(inner[len("\\displaystyle"):]))
    return "".join(out)


_FENCE = re.compile(r"```\s*([\w+#-]*)\s*\n(.*?)```", re.S)


def split_example(text: str) -> Tuple[str, str]:
    """(language, code) from a ``` block; ("", text) when it's plain words."""
    m = _FENCE.search(text or "")
    if m:
        return (m.group(1) or "").lower(), m.group(2).rstrip()
    return "", (text or "").strip()


def check_example(lang: str, code: str) -> str:
    """A Python example is run in the sandbox: "ran without errors", or "" when it wasn't run / failed."""
    if lang not in ("python", "py", "python3") or not code.strip():
        return ""
    try:
        from core import sandbox
        result = sandbox.run(code, time_limit=5)
        return "ran without errors" if result.ok else ""
    except Exception:
        return ""


def make_note(page: Dict, topic: str, wiki: str, complete: Callable[[str, str], str],
              style: str = "procedural", run_code: Callable[[str, str], str] = check_example,
              level: str = "university") -> Optional[Note]:
    """Step 3: one page → a Note (None when the model gave nothing usable)."""
    page = dict(page, text=clean_math(page["text"]))
    source = readable_part(page["text"], topic)
    coding = is_coding(topic) or is_coding(page["title"])
    example = (EXAMPLE_CODE.format(style=STYLE.get(style, STYLE["procedural"])) if coding else EXAMPLE_PLAIN)
    system = NOTE_SYSTEM.format(level=LEVELS.get(level, LEVELS["university"]), example=example)
    reply = complete(system, f"Topic: {topic}\nPage: {page['title']}\n\n{source}")
    got = parse_note(reply)
    note = Note(page["title"], page["url"], wiki)
    # Only what the page backs up
    for key in ("ideas", "theory", "formulas", "rules", "watch"):
        kept = [line for line in got.get(key, []) if backed_up(line, source)]
        note.dropped += len(got.get(key, [])) - len(kept)
        setattr(note, key, kept)
    short = str(got.get("short", ""))
    if short and backed_up(short, source):
        note.short = short
    else:
        first = re.split(r"(?<=[.!?])\s+", sections(page["text"])[0][1] if sections(page["text"]) else "")
        note.short = " ".join(first[:2]).strip()
    lang, code = split_example(str(got.get("example", "")))
    if code:
        note.example, note.example_lang = code, lang
        note.example_checked = run_code(lang, code) if lang else ""
    if not (note.ideas or note.theory or note.rules or note.short):
        return None
    return note


def note_text(note: Note, topic: str, related: List[str] = ()) -> str:
    """The note as markdown with Obsidian properties (source, licence, topics)."""
    wiki_name = source_label(note.wiki)
    licence = f"{LICENCE} ({wiki_name})" if not note.wiki.startswith("site:") else f"as on {wiki_name}"
    lines = ["---", f"source: {note.url}", f"licence: {licence}", f"topic: {topic}",
             f"studied: {date.today().isoformat()}", "---", f"# {note.title}", ""]
    if note.short:
        lines += ["## In short", note.short, ""]
    for heading, items in (("Concepts", note.ideas), ("Theory", note.theory), ("Formulas", note.formulas)):
        if items:
            lines += [f"## {heading}"] + [f"- {i}" for i in items] + [""]
    if note.example:
        said = "written for this note"
        if note.example_checked:
            said += f", {note.example_checked}"
        if note.example_lang:
            lines += [f"## Example ({said})", f"```{note.example_lang}", note.example, "```", ""]
        else:
            lines += [f"## Example ({said})", note.example, ""]
    if note.rules:
        lines += ["## Rules of thumb"] + [f"- {i}" for i in note.rules] + [""]
    if note.watch:
        lines += ["## Watch out for"] + [f"- {i}" for i in note.watch] + [""]
    if related:
        lines += ["## Related", " · ".join(f"[[{slug(r)}]]" for r in related), ""]
    lines += [f"From [{wiki_name} — {note.title}]({note.url})"
              + (f", {LICENCE}." if not note.wiki.startswith("site:") else ".")]
    return "\n".join(lines) + "\n"


def with_related(text: str, related: List[str]) -> str:
    """A note's "## Related" line, replaced (Step 6)."""
    text = re.sub(r"\n## Related\n[^\n]*\n", "\n", text)
    if not related:
        return text
    block = "## Related\n" + " · ".join(f"[[{slug(r)}]]" for r in related) + "\n\n"
    i = text.rfind("\nFrom [")
    return text[:i + 1] + block + text[i + 1:] if i >= 0 else text + "\n" + block


# ── The run ───────────────────────────────────────────────────────────────────

def _load_state(path: Path = None) -> Dict:
    path = path or STATE
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"pages": {}, "topics": {}}


def _save_state(state: Dict, path: Path = None):
    path = path or STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".saving")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def split_topics(text: str) -> List[str]:
    """"C programming, Python; physics and maths" → ["C programming", "Python", "physics", "maths"]."""
    parts = re.split(r"\s*[,;\n]\s*|\s+and\s+(?=[\w+#]+\s*$)", text or "")
    out = []
    for part in parts:
        part = " ".join(part.split()).strip(" .")
        if part and part.lower() not in [o.lower() for o in out]:
            out.append(part)
    return out


def topics(state_path: Path = None) -> List[Dict]:
    """What's been studied: [{"topic", "pages", "minutes", "updated", "waiting"}], newest first."""
    state = _load_state(state_path)
    out = []
    for name, t in state.get("topics", {}).items():
        out.append({"topic": name, "pages": len(t.get("pages", [])), "minutes": round(t.get("seconds", 0) / 60),
                    "updated": t.get("updated", ""), "waiting": len(t.get("queue", [])),
                    "test": t.get("test"), "weak": len(t.get("weak", []))})
    return sorted(out, key=lambda t: t["updated"], reverse=True)


@dataclass
class Progress:
    read: int = 0
    known: int = 0                 # pages it already had notes for: not read again
    skipped: int = 0
    dropped: int = 0
    last: str = ""


class Study:
    """
    One study run on a topic. `complete(system, prompt) -> reply` is the model;
    `fetch(url) -> json` the network (default: the real wikis). `stop()` from
    another thread ends it after the page it's on. Carries on where the last
    run on the same topic stopped.
    """

    def __init__(self, topic: str, complete: Callable[[str, str], str], minutes: float = 30,
                 max_pages: int = 200, fetch: Callable[[str], Dict] = None, style: str = "procedural",
                 shelf: Path = None, state_path: Path = None, vault: Optional[Path] = None,
                 progress: Callable[[str, Progress], None] = None, wikis: Dict[str, Wiki] = None,
                 run_code: Callable[[str, str], str] = check_example, level: str = "university",
                 sites: List[str] = (), suggested: bool = True, fetch_text: Callable[[str], str] = None):
        self.topic = " ".join(topic.split())
        self.complete, self.minutes, self.max_pages = complete, minutes, max_pages
        self.style, self.run_code, self.level = style, run_code, level
        self.shelf = shelf or KB_SHELF
        self.state_path = state_path or STATE
        self.vault = vault
        self.say = progress or (lambda text, p: None)
        self.wikis = wikis if wikis is not None else {name: Wiki(name, host, fetch) for name, host in WIKIS.items()}
        # Websites: the ones asked for, then the suggested textbooks for this subject
        starts = list(dict.fromkeys([u.strip() for u in sites if u.strip().startswith("http")] +
                                    (suggested_sites(self.topic) if suggested else [])))
        self.sites = {}
        for url in starts:
            site = Site(url, fetch_text)
            self.sites[site.name] = site
        self.sources = dict(self.wikis, **self.sites)
        self._stop = False
        self._failed: set = set()            # sources that stopped answering this run
        self.p = Progress()

    def stop(self):
        self._stop = True

    # Step 1
    def _first_pages(self, t: Dict) -> List[Dict]:
        found = []
        for name in self.wikis:
            try:
                results = self.wikis[name].search(self.topic, 10)
            except Exception as e:
                self.say(f"Couldn't search {name.capitalize()}: {e}", self.p)
                continue
            for i, r in enumerate(results):
                match = on_topic(self.topic, r["title"] + " " + r["snippet"])
                if match <= 0:
                    continue                      # shares no words with the topic
                if is_media(r["title"], r["snippet"], self.topic):
                    continue                      # Grey's Anatomy isn't anatomy
                score = match + SEARCH_BONUS.get(name, 0) - i * 0.02
                found.append({"wiki": name, "title": r["title"], "score": round(score, 3)})
        for name, site in self.sites.items():
            found.append({"wiki": name, "title": site.start, "score": 1.0, "in_book": True})
        return found

    def _next(self, t: Dict, read_from: Dict[str, int]) -> Dict:
        """
        The next page: the best one from the source read least so far this run
        — one site can't take all the time ("don't just use wikipedia").
        """
        best: Dict[str, Dict] = {}
        for q in t["queue"]:
            if q["wiki"] in self._failed or q["wiki"] not in self.sources:
                continue
            if q["wiki"] not in best or q["score"] > best[q["wiki"]]["score"]:
                best[q["wiki"]] = q
        if not best:
            return None
        source = min(best, key=lambda name: (read_from.get(name, 0), -best[name]["score"]))
        q = best[source]
        t["queue"].remove(q)
        return q

    def _queue_add(self, t: Dict, wiki: str, titles: List[str], parent: str, done: set):
        """Step 4: a page's links, scored: on-topic title, same book (Wikibooks), linked to often."""
        queue = {(q["wiki"], q["title"]): q for q in t["queue"]}
        site = self.sites.get(wiki)
        if site is not None:
            # A site's own pages (already only inside its book): all worth reading, on-topic ones first
            for url in titles:
                if (wiki, url) in done:
                    continue
                words = site.link_text.get(url, "") + " " + urllib.parse.unquote(url[len(site.start):])
                # Deeper into the book first (chapters, then their sections): it
                # learns a subject the way the textbook teaches it, not a page
                # from each of twenty books
                child = url.startswith(parent.rstrip("/") + "/")
                score = (0.5 + on_topic(self.topic, re.sub(r"[/_.-]", " ", words)) + (0.6 if child else 0)
                         - 0.002 * titles.index(url))
                q = queue.get((wiki, url))
                if q:
                    q["score"] = round(q["score"] + 0.1, 3)
                else:
                    queue[(wiki, url)] = {"wiki": wiki, "title": url, "score": round(score, 3), "in_book": True}
            t["queue"] = sorted(queue.values(), key=lambda q: -q["score"])[:600]
            return
        book = parent.split("/")[0] + "/" if wiki in ("wikibooks", "wikiversity") and "/" in parent else ""
        for title in titles:
            if not title or (wiki, title) in done or ":" in title or is_media(title, "", self.topic):
                continue
            score = on_topic(self.topic, title.replace("/", " "))
            in_book = bool(book and title.startswith(book))
            if in_book:
                score += 0.6                                  # the next chapter of the same book
            if score <= 0:
                continue
            q = queue.get((wiki, title))
            if q:
                q["score"] = round(q["score"] + 0.15, 3)      # linked to again
            else:
                queue[(wiki, title)] = {"wiki": wiki, "title": title, "score": round(score, 3), "in_book": in_book}
        t["queue"] = sorted(queue.values(), key=lambda q: -q["score"])[:600]

    def run(self) -> Progress:
        forget_missing(self.state_path)                  # notes thrown away since the last run
        # Notes where they belong (field and subject folders) and subjects that are one merged
        # — the library is updated after the run anyway
        try:
            organise(self.shelf, self.state_path, self.vault, say=lambda s: None)
            for keep, drop in consolidate(self.shelf, self.state_path, self.vault, self.style):
                self.say(f"\"{drop}\" is the same subject as \"{keep}\" — merged into it", self.p)
                if self.topic == drop:
                    self.topic = keep
        except Exception as e:
            self.say(f"Couldn't tidy the study folders: {e}", self.p)
        state = _load_state(self.state_path)
        t = state["topics"].setdefault(self.topic, {"pages": [], "queue": [], "seconds": 0, "updated": ""})
        done = {(state["pages"][k]["wiki"], state["pages"][k]["title"]) for k in t["pages"] if k in state["pages"]}
        done |= {(q["wiki"], q["title"]) for q in t.get("skipped", [])}
        started = time.time()
        base_seconds = t.get("seconds", 0)
        if not t["queue"]:
            t["queue"] = [q for q in self._first_pages(t) if (q["wiki"], q["title"]) not in done]
            t["queue"].sort(key=lambda q: -q["score"])
        pages_dir = topic_dir(self.shelf, self.topic)           # this subject's own folder
        pages_dir.mkdir(parents=True, exist_ok=True)
        self._forget_media(state, t, done)
        # Pages it got wrong in its self-test are read again first (self_test below)
        for key in reversed(list(t.get("weak", []))):          # (inserted at the front: keep their order)
            v = state["pages"].get(key)
            if not v or v["wiki"] not in self.sources:
                continue
            target = v["url"] if v["wiki"].startswith("site:") else v["title"]
            done.discard((v["wiki"], target))
            t["queue"].insert(0, {"wiki": v["wiki"], "title": target, "score": 9.0, "in_book": True,
                                  "reread": True})
        # A site added this time that the list doesn't have yet
        for name, site in self.sites.items():
            if (name, site.start) not in done and not any(q["wiki"] == name for q in t["queue"]):
                t["queue"].append({"wiki": name, "title": site.start, "score": 1.0, "in_book": True})
        read_from: Dict[str, int] = {}
        # Steps 2–5
        while t["queue"] and not self._stop:
            if time.time() - started > self.minutes * 60 or self.p.read >= self.max_pages:
                break
            q = self._next(t, read_from)
            if q is None:
                break                                        # nothing left that can be read now
            key = f"{q['wiki']}:{q['title']}"
            if (q["wiki"], q["title"]) in done:
                continue
            done.add((q["wiki"], q["title"]))
            self.p.last = q["title"]
            self.say(f"Reading {q['title']}", self.p)
            # A note for this page already (any subject, any spelling of its title or
            # address): listed here too, not read and written again (owner: "skip pages
            # it already has notes for")
            known = _page_names(state).get((q["wiki"], _norm_title(q["title"])))
            if not q.get("reread") and known:
                if known not in t["pages"]:
                    t["pages"].append(key if key == known else known)
                    v = state["pages"][known]
                    v["topics"] = list(dict.fromkeys(v.get("topics", []) + [self.topic]))
                self.p.known += 1
                continue
            try:
                page = self.sources[q["wiki"]].page(q["title"])
            except Exception as e:
                # That source isn't answering: set it aside for this run (the page is
                # tried again next time); the others carry on
                self.say(f"Couldn't read {q['title']} ({source_label(q['wiki'])}): {e}", self.p)
                t["queue"].append(q)
                done.discard((q["wiki"], q["title"]))
                self._failed.add(q["wiki"])
                continue
            # The same page under another name (a redirect, another spelling): its note is there
            if page and not q.get("reread"):
                known = (_page_names(state).get((q["wiki"], _norm_title(page.get("title", ""))))
                         or _page_names(state).get((q["wiki"], _norm_title(page.get("url", "")))))
                if known:
                    if known not in t["pages"]:
                        t["pages"].append(known)
                        v = state["pages"][known]
                        v["topics"] = list(dict.fromkeys(v.get("topics", []) + [self.topic]))
                    self.p.known += 1
                    continue
            # (a chapter of the textbook being read needn't name the subject: "Kinematics" in physics)
            if page and q.get("in_book") and len(page["text"].split()) < MIN_WORDS:
                # A contents page of the book (a shelf of books, a chapter list):
                # nothing to note, but its links lead to the chapters
                self._queue_add(t, q["wiki"], page["links"], q["title"], done)
            if not page or len(page["text"].split()) < MIN_WORDS or \
                    (not q.get("in_book") and on_topic(self.topic, page["text"]) < 0.5) or \
                    is_media(page["title"], page["text"], self.topic):
                self.p.skipped += 1
                t.setdefault("skipped", []).append(q)
                continue
            try:
                note = make_note(page, self.topic, q["wiki"], self.complete, self.style, self.run_code,
                                 self.level)
            except Exception as e:
                self.say(f"The model couldn't write a note on {page['title']}: {e}", self.p)
                note = None
            if note is None:
                self.p.skipped += 1
                t.setdefault("skipped", []).append(q)
                continue
            # One file per page read; another source's page of the same name gets its own
            taken = {Path(v["file"]).stem.lower(): k for k, v in state["pages"].items()}
            name = slug(note.title)
            if taken.get(name.lower(), key) != key:
                name = slug(f"{note.title} ({source_label(q['wiki'])})")
                n = 2
                while taken.get(name.lower(), key) != key:
                    name = slug(f"{note.title} ({source_label(q['wiki'])} {n})")
                    n += 1
            path = pages_dir / f"{name}.md"
            old = state["pages"].get(key, {})
            if q.get("reread") and old.get("file") and Path(old["file"]).exists():
                # Re-read after a failed self-test: keep the questions it got wrong in the new note
                path = Path(old["file"])
                kept = _part(path.read_text(encoding="utf-8"), "Self-test")
                text = note_text(note, self.topic)
                if kept:
                    text = with_self_test(text, kept.splitlines())
                path.write_text(text, encoding="utf-8")
            else:
                path.write_text(note_text(note, self.topic), encoding="utf-8")
            entry = {"wiki": q["wiki"], "title": note.title, "url": note.url, "file": str(path),
                     "links": page["links"][:500], "topics": sorted(set(old.get("topics", [])) | {self.topic})}
            # Step 3b: two questions it can test itself on later (from the note, answers checked)
            try:
                entry["quiz"] = make_quiz(path.read_text(encoding="utf-8"), self.complete) or old.get("quiz", [])
            except Exception:
                entry["quiz"] = old.get("quiz", [])
            state["pages"][key] = entry
            if key in t.get("weak", []):
                t["weak"].remove(key)
            if key not in t["pages"]:
                t["pages"].append(key)
            self.p.read += 1
            read_from[q["wiki"]] = read_from.get(q["wiki"], 0) + 1
            self.p.dropped += note.dropped
            self._queue_add(t, q["wiki"], page["links"], q["title"] if q["wiki"] in self.sites else page["title"],
                            done)
            t["seconds"] = base_seconds + (time.time() - started)
            t["updated"] = time.strftime("%Y-%m-%d %H:%M")
            _save_state(state, self.state_path)              # a crash loses one page at most
        t["seconds"] = base_seconds + (time.time() - started)
        t["updated"] = time.strftime("%Y-%m-%d %H:%M")
        # Step 6
        self._link_notes(state)
        self._write_index(state, t)
        _save_state(state, self.state_path)
        self._copy_to_vault(state, t)
        self.say("Done", self.p)
        return self.p

    def _forget_media(self, state: Dict, t: Dict, done: set):
        """
        Notes an earlier run made from a page about a show, film, band… (before
        is_media existed): out of the subject, their file deleted if no other
        subject uses it, and never read again.
        """
        gone = []
        for key in list(t["pages"]):
            v = state["pages"].get(key)
            if not v:
                continue
            p = Path(v["file"])
            text = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
            if not is_media(v["title"], _part(text, "In short") or text[:600], self.topic):
                continue
            t["pages"].remove(key)
            if key in t.get("weak", []):
                t["weak"].remove(key)
            v["topics"] = [x for x in v.get("topics", []) if x != self.topic]
            if not v["topics"]:
                if p.exists():
                    p.unlink()
                del state["pages"][key]
            t.setdefault("skipped", []).append({"wiki": v["wiki"], "title": v["title"]})
            done.add((v["wiki"], v["title"]))
            gone.append(v["title"])
        if gone:
            self.say(f"Took out {len(gone)} note{'s' if len(gone) != 1 else ''} about a show, film or the like "
                     f"(not {self.topic}): " + ", ".join(gone[:3]), self.p)

    def _link_notes(self, state: Dict):
        """Each note's Related: the other notes it links to (any topic), by name."""
        by_title = {(v["wiki"], v["title"]): v for v in state["pages"].values()}
        by_title.update({(v["wiki"], v["url"]): v for v in state["pages"].values()})     # sites link by address
        for v in state["pages"].values():
            related = [title for title in v.get("links", []) if (v["wiki"], title) in by_title
                       and title != v["title"]][:12]
            related = [Path(by_title[(v["wiki"], r)]["file"]).stem for r in related]
            p = Path(v["file"])
            if p.exists():
                old = p.read_text(encoding="utf-8")
                new = with_related(old, related)
                if new != old:
                    p.write_text(new, encoding="utf-8")

    def _write_index(self, state: Dict, t: Dict):
        write_index(self.shelf, state, self.topic, self.style)

    def _copy_to_vault(self, state: Dict, t: Dict):
        """<vault>/Prometheus/Study/<Topic>/ — the same notes, for Obsidian (graph view shows how they link)."""
        if self.vault and Path(self.vault).is_dir():
            _vault_copy(self.shelf, state, self.topic, t, Path(self.vault))


# ── Testing itself (owner, 2026-12-10: "study then test itself") ────────────────
#
# Each note comes with two questions it wrote from that note (answers checked
# against the note). A self-test asks a handful of them twice:
#   alone       — no notes: what the model knows by itself
#   with notes  — its study notes found the way they're found for real
#                 questions (by the question's words), not handed the page
# The gap is what studying added. A question missed even with the notes marks
# that page "to revisit": its question and answer are added to the note (so
# the next lookup finds it), and the next study run reads the page again first.

QUIZ_SYSTEM = (
    "You are writing exam questions to test yourself on a study note. Write {n} short questions "
    "about the most important ideas in the note, each answerable from the note in one sentence, "
    "each followed by its answer taken from the note. Reply only with lines in this form:\n"
    "Q: <question>\nA: <answer>"
)
ALONE_SYSTEM = ("Answer the question in one or two sentences, from what you know. "
                "If you don't know, say you don't know.")
WITH_SYSTEM = ("Answer the question in one or two sentences, using your study notes below. "
               "If they don't say, say you don't know.")
_DONT_KNOW = re.compile(r"\b(don'?t know|not sure|no idea|can'?t (say|tell)|doesn'?t say|don'?t say|"
                        r"not (mentioned|stated|in the notes))\b", re.I)


def make_quiz(note: str, complete: Callable[[str, str], str], n: int = 2) -> List[Dict]:
    """[{"q", "a"}] from a note — only answers the note itself backs up."""
    from core.ai.llm import strip_thinking
    reply = complete(QUIZ_SYSTEM.format(n=n), note[:4000])
    pairs, q = [], None
    for line in strip_thinking(reply or "").splitlines():
        m = re.match(r"^\s*\**\s*([QA])\s*\d*\s*[:.)]\s*\**\s*(.+)$", line.strip(), re.I)
        if not m:
            continue
        kind, text = m.group(1).upper(), m.group(2).strip()
        if kind == "Q":
            q = text
        elif q:
            if len(text.split()) >= 2 and backed_up(text, note):
                pairs.append({"q": q, "a": text})
            q = None
    return pairs[:n]


def graded(answer: str, expected: str) -> bool:
    """
    Right if the answer has most of the expected answer's telling words (typos
    and word endings allowed) and every number in it — and doesn't say it
    doesn't know.
    """
    from core.ai.librarian import coverage
    if not answer or _DONT_KNOW.search(answer):
        return False
    numbers = re.findall(r"\d+(?:\.\d+)?", expected)
    if any(n not in answer for n in numbers):
        return False
    hits, wanted = coverage(expected, answer)
    return wanted == 0 or hits / wanted >= 0.6


def notes_context(question: str, limit: int = 2, words: int = 220, shelf: Path = None) -> str:
    """The study notes that fit a question (by its words, like any lookup): their
    short summary, concepts, theory, formulas and self-test lines."""
    from core.ai.librarian import coverage
    scored = []
    for path, (_, title, text) in _study_notes(shelf).items():
        hits, wanted = coverage(question, title + " " + text)
        if wanted and hits / wanted >= 0.5:
            scored.append((hits / wanted, hits, title, text))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    out = []
    for _, _, title, text in scored[:limit]:
        body = "\n".join(p for p in (_part(text, h) for h in
                         ("In short", "Concepts", "Key ideas", "Theory", "Formulas", "Self-test")) if p)
        out.append(f"{title}:\n" + " ".join(body.split()[:words]))
    return "\n\n".join(out)


def with_self_test(text: str, lines: List[str]) -> str:
    """A note's "## Self-test" section: the questions it missed, with their answers."""
    lines = [l if l.startswith("- ") else f"- {l}" for l in lines if l.strip()]
    text = re.sub(r"\n## Self-test\n(?:- [^\n]*\n)*\n?", "\n", text)
    block = "## Self-test\n" + "\n".join(dict.fromkeys(lines)) + "\n\n"
    i = text.rfind("\nFrom [")
    return text[:i + 1] + block + text[i + 1:] if i >= 0 else text + "\n" + block


@dataclass
class TestResult:
    asked: int = 0
    alone: int = 0               # right without its notes
    with_notes: int = 0          # right with them
    revisit: int = 0             # pages marked to read again
    missed: List[str] = field(default_factory=list)

    def words(self) -> str:
        if not self.asked:
            return "No questions to test yet — study first."
        return (f"Knew {self.alone} of {self.asked} by itself, {self.with_notes} of {self.asked} with its notes"
                + (f" · {self.revisit} page{'s' if self.revisit != 1 else ''} to revisit" if self.revisit else ""))


def self_test(topic: str, complete: Callable[[str, str], str], n: int = 6, state_path: Path = None,
              shelf: Path = None, progress: Callable[[str], None] = None) -> TestResult:
    """
    Step 1: questions from the topic's notes — never asked first, then ones it
            missed, then the longest ago
    Step 2: each asked alone, then with its notes; both marked
    Step 3: missed with notes → the note gets the question and answer, the page
            is read again next run; the scores are kept with the topic
    """
    say = progress or (lambda text: None)
    state = _load_state(state_path)
    t = state["topics"].get(topic)
    result = TestResult()
    if not t:
        return result
    # Step 1
    pool = []
    for key in t["pages"]:
        v = state["pages"].get(key) or {}
        for i, item in enumerate(v.get("quiz", [])):
            rank = (item.get("asked", 0) > 0, bool(item.get("right_with", True)), item.get("last", ""))
            pool.append((rank, key, i))
    pool.sort(key=lambda x: x[0])
    for _, key, i in pool[:n]:
        v = state["pages"][key]
        item = v["quiz"][i]
        result.asked += 1
        say(f"Question {result.asked}: {item['q']}")
        # Step 2
        try:
            alone = complete(ALONE_SYSTEM, item["q"])
            found = notes_context(item["q"], shelf=shelf)
            with_notes = complete(WITH_SYSTEM,
                                  f"Your study notes:\n{found or '(none found)'}\n\nQuestion: {item['q']}")
        except Exception as e:
            say(f"Stopped: {e}")
            result.asked -= 1
            break
        ok_alone, ok_with = graded(alone, item["a"]), graded(with_notes, item["a"])
        result.alone += ok_alone
        result.with_notes += ok_with
        item.update(asked=item.get("asked", 0) + 1, right_alone=ok_alone, right_with=ok_with,
                    last=time.strftime("%Y-%m-%d %H:%M:%S"))
        # Step 3
        if not ok_with:
            result.missed.append(item["q"])
            if key not in t.setdefault("weak", []):
                t["weak"].append(key)
                result.revisit += 1
            p = Path(v["file"])
            if p.exists():
                text = p.read_text(encoding="utf-8")
                lines = _part(text, "Self-test").splitlines() + [f"{item['q']} → {item['a']}"]
                p.write_text(with_self_test(text, lines), encoding="utf-8")
    t["test"] = {"when": time.strftime("%Y-%m-%d %H:%M"), "asked": result.asked, "alone": result.alone,
                 "with": result.with_notes, "revisit": len(t.get("weak", []))}
    _save_state(state, state_path)
    say(result.words())
    return result


# ── Using what it learned ─────────────────────────────────────────────────────

_notes_cache: Dict[str, Tuple[float, str, str]] = {}


def _study_notes(shelf: Path = None) -> Dict[str, Tuple[float, str, str]]:
    """{path: (mtime, title, text)} of the study notes, re-read only when changed."""
    folder = Path(shelf or KB_SHELF)
    if not folder.is_dir():
        return {}
    out = {}
    for p in folder.rglob("*.md"):
        if p.name.endswith(" (index).md"):
            continue                                    # a subject's index, not a note
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        hit = _notes_cache.get(str(p))
        if hit and hit[0] == mtime:
            out[str(p)] = hit
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^# (.+)$", text, re.M)
        out[str(p)] = _notes_cache[str(p)] = (mtime, m.group(1).strip() if m else p.stem, text)
    return out


def _part(text: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m.group(1).strip() if m else ""


def notes_for(question: str, limit: int = 2, words: int = 160, shelf: Path = None) -> str:
    """
    The study notes that fit a question, for the code writer: each one's rules
    of thumb, watch-outs and example — "" when none fit. Best match first.
    """
    from core.ai.librarian import coverage
    scored = []
    for path, (_, title, text) in _study_notes(shelf).items():
        about = " ".join(_part(text, h) for h in ("In short", "Concepts", "Key ideas"))
        hits, wanted = coverage(question, title + " " + about)
        if wanted and hits / wanted >= 0.5:
            scored.append((hits / wanted, hits, title, text))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    out = []
    for _, _, title, text in scored[:limit]:
        body = "\n".join(p for p in (_part(text, "Formulas"), _part(text, "Rules of thumb"),
                                      _part(text, "Watch out for")) if p)
        example = _part(text, "Example")
        piece = " ".join(body.split()[:words])
        if example:
            piece += "\n" + example
        out.append(f"{title}:\n{piece}")
    return "\n\n".join(out)
