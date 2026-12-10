"""
The library as a mind map (no Qt here — ui/panels/library_map.py draws it).

  Your library
  ├── Survival            ← each app section, with the folders it reads
  │   ├── US Army Survival Manual FM 3-05.70     (412 passages)
  │   │   ├── Water procurement                  ← the book's own headings,
  │   │   └── Firecraft                            fetched when you open it
  │   └── …
  ├── Every section       ← books every section reads (the_knowledge, foxfire…)
  ├── Your notes          ← the Obsidian vault, as it's laid out:
  │   ├── Garden              folders → notes → each note's headings,
  │   │   └── Seed plan         and the [[links]] between notes (drawn as
  │   │       └── Peas          dashed lines when both ends are showing)
  ├── Your documents      ← Personal documents
  └── Wikipedia           ← how many articles

Each book also knows which of your chats drew on it (`used_in`), once
answers carry their sources (saved on each reply since 2026-12-02).
"""

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

# Which section a folder is shown under: the first one (in this order)
# whose reading list has it
SECTION_ORDER = ["survival", "medical", "farming", "build", "chemistry", "electronics", "coding",
                 "navigation", "prometheus"]
SECTION_ICONS = {"survival": "flame", "medical": "heart-pulse", "farming": "sprout", "build": "hammer",
                 "chemistry": "flask-conical", "electronics": "zap", "navigation": "compass",
                 "coding": "code-xml", "prometheus": "message-circle"}


@dataclass
class Node:
    id: str
    label: str
    kind: str                       # root, section, folder, book, chapter, notes, note, docs, wiki
    icon: str = "folder"
    count: int = 0                  # passages, notes, articles… (shown after the name)
    children: List["Node"] = field(default_factory=list)
    data: Dict = field(default_factory=dict)
    branch: int = 0                 # which colour its connecting lines get

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


def pretty_folder(name: str) -> str:
    """'where_no_doctor' → 'Where no doctor', 'army_fm_3_05_70' → 'Army FM 3 05 70'."""
    words = name.replace("_", " ").split()
    keep_upper = {"fm", "tm", "us", "uk"}
    out = [w.upper() if w in keep_upper else w for w in words]
    return (out[0][:1].upper() + out[0][1:] + " " + " ".join(out[1:])).strip() if out else name


def book_counts(index_path=None, chunks: Optional[Iterable[Dict]] = None) -> Dict[tuple, int]:
    """{(folder, source): passages} — from the library index (fast), else from the chunk list."""
    counts: Dict[tuple, int] = {}
    if index_path is not None:
        try:
            db = sqlite3.connect(f"file:{index_path}?mode=ro", uri=True)
            has_books = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'books'").fetchone()
            # Indexes built since 2026-12-02 keep the counts; older ones are counted (slower)
            query = ("SELECT domain, source, n FROM books" if has_books else
                     "SELECT domain, source, COUNT(*) FROM passages GROUP BY domain, source")
            for domain, source, n in db.execute(query):
                counts[(domain, source)] = n
            db.close()
            return counts
        except sqlite3.Error:
            counts = {}
    for c in chunks or []:
        key = (c.get("domain", ""), c.get("source", ""))
        counts[key] = counts.get(key, 0) + 1
    return counts


def build(tabs, counts: Dict[tuple, int], title_for=None, notes: List[str] = (),
          documents: List[str] = (), wiki_articles: int = 0, cross_tab: Iterable[str] = (),
          study_subjects: Optional[Dict[str, str]] = None) -> Node:
    """
    The whole map. tabs = the app's sections (each with .id, .name, .domains);
    counts from book_counts(); title_for(source) → a book's readable title;
    study_subjects {note: subject} (core/library/study.subject_of_notes) puts
    the study shelf's notes under one branch per subject.
    """
    title_for = title_for or (lambda s: None)
    cross = set(cross_tab)
    by_id = {t.id: t for t in tabs}
    home: Dict[str, str] = {}                # folder → section id
    # Step 1: a folder named after a section goes there (navigation → Navigate),
    # then each other folder goes to the first section that reads it
    for sid in SECTION_ORDER:
        if sid in by_id:
            home[sid] = sid
    for sid in SECTION_ORDER:
        tab = by_id.get(sid)
        for folder in (getattr(tab, "domains", None) or []):
            if folder not in cross and folder not in home:
                home[folder] = sid

    root = Node("root", "Your library", "root", "book-open")
    sections: Dict[str, Node] = {}
    folders: Dict[str, Node] = {}

    def section_node(sid: str) -> Node:
        if sid not in sections:
            if sid == "*every":
                node = Node("s:every", "Every section", "section", "layers")
            elif sid == "*other":
                node = Node("s:other", "Other books", "section", "folder")
            else:
                tab = by_id.get(sid)
                node = Node(f"s:{sid}", tab.name if tab else sid, "section", SECTION_ICONS.get(sid, "folder"))
            sections[sid] = node
        return sections[sid]

    for (folder, source), n in sorted(counts.items()):
        if folder in ("wikipedia", ""):
            continue
        sid = "*every" if folder in cross else home.get(folder, "*other")
        sec = section_node(sid)
        if folder not in folders:
            folders[folder] = Node(f"f:{folder}", pretty_folder(folder), "folder", "folder",
                                   data={"folder": folder})
            sec.children.append(folders[folder])
        title = title_for(source) or pretty_folder(source)
        folders[folder].children.append(Node(f"b:{folder}/{source}", title, "book", "book-open", n,
                                             data={"folder": folder, "source": source}))

    # Step 1b: the study shelf, one branch per subject studied
    if study_subjects and "study" in folders:
        shelf = folders["study"]
        by_subject: Dict[str, Node] = {}
        loose = []
        for b in shelf.children:
            subject = study_subjects.get(b.data.get("source", ""))
            if not subject:
                loose.append(b)
                continue
            if subject not in by_subject:
                by_subject[subject] = Node(f"f:study/{subject}", subject, "folder", "graduation-cap",
                                           data={"folder": "study", "subject": subject})
            by_subject[subject].children.append(b)
        for node in by_subject.values():
            node.count = sum(b.count for b in node.children)
            node.children.sort(key=lambda b: (not b.data.get("source", "").endswith("(index)"),
                                              b.label.lower()))           # the index first
        # …and the subjects under their field (Software, Physics…), as the folders are
        from core.library.study import field_of
        fields: Dict[str, Node] = {}
        top = []
        for subject, node in sorted(by_subject.items(), key=lambda kv: kv[0].lower()):
            field = field_of(subject)
            if not field:
                top.append(node)
                continue
            if field not in fields:
                fields[field] = Node(f"f:study/{field}", field, "folder", "folder",
                                     data={"folder": "study", "field": field})
            node.id = f"f:study/{field}/{subject}"
            fields[field].children.append(node)
        for f in fields.values():
            f.count = sum(n.count for n in f.children)
        shelf.children = sorted(fields.values(), key=lambda n: n.label.lower()) + top + loose

    # Step 2: a folder holding a single book is just that book (one less level to open)
    for sec in sections.values():
        flat = []
        for f in sec.children:
            if len(f.children) == 1:
                flat.append(f.children[0])
            else:
                f.count = sum(b.count for b in f.children)
                if not any(c.kind == "folder" for c in f.children):     # (subjects keep their order)
                    f.children.sort(key=lambda b: b.label.lower())
                flat.append(f)
        sec.children = sorted(flat, key=lambda x: (x.kind != "folder", x.label.lower()))
        sec.count = sum(x.count for x in sec.children)

    ordered = [sections[s] for s in SECTION_ORDER if s in sections]
    ordered += [sections[s] for s in ("*every", "*other") if s in sections]
    if isinstance(notes, Node):
        ordered.append(notes)                 # the vault's tree (notes_tree below)
    elif notes:
        ordered.append(Node("notes", "Your notes", "notes", "notebook", len(notes),
                            [Node(f"n:{t}", t, "note", "file-text") for t in list(notes)[:40]]))
    if documents:
        ordered.append(Node("docs", "Your documents", "docs", "paperclip", len(documents),
                            [Node(f"d:{t}", t, "note", "file-text") for t in list(documents)[:40]]))
    if wiki_articles:
        ordered.append(Node("wiki", "Wikipedia", "wiki", "globe", wiki_articles))
    for i, node in enumerate(ordered):
        for item in node.walk():
            item.branch = i
    root.children = ordered
    root.count = sum(n.count for n in ordered if n.kind == "section")
    return root


# ── Your Obsidian notes ─────────────────────────────────────────────────────

_NOTE_HEADING = re.compile(r"^(#{1,4})[ \t]+(.+?)[ \t#]*$")
_WIKILINK = re.compile(r"\[\[([^\]|#^]+)(?:[#^][^\]|]*)?(?:\|[^\]]*)?\]\]")
MAX_IN_FOLDER = 60          # more notes than this in one folder → split A–F, G–M…


def note_headings(text: str) -> List[tuple]:
    """[(level, heading)] in order — not the ones inside ``` code blocks."""
    out, fenced = [], False
    for line in (text or "").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        m = None if fenced else _NOTE_HEADING.match(line)
        if m and m.group(2).strip():
            out.append((len(m.group(1)), m.group(2).strip()))
    return out


def note_links(text: str) -> List[str]:
    """The notes this one links to, by name: [[Seed plan]], [[Garden/Seed plan|plan]], [[Peas#Sowing]]."""
    seen, out = set(), []
    for target in _WIKILINK.findall(text or ""):
        name = target.strip().replace("\\", "/").rsplit("/", 1)[-1]
        if name.lower().endswith(".md"):
            name = name[:-3]
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def _heading_nodes(path: str, headings: List[tuple], title: str) -> List[Node]:
    """A note's headings, nested by level (### under the ## above it)."""
    top: List[Node] = []
    stack: List[tuple] = []                  # (level, node)
    for i, (level, text) in enumerate(headings):
        node = Node(f"h:{path}#{i}", text, "heading", "hash",
                    data={"path": path, "heading": text, "ask": f"{text} (from my note {title})"})
        while stack and stack[-1][0] >= level:
            stack.pop()
        (stack[-1][1].children if stack else top).append(node)
        stack.append((level, node))
    return top


def _split_alphabetically(notes: List[Node], folder_id: str) -> List[Node]:
    """A big folder → groups of about MAX_IN_FOLDER/2 by first letter ("A–F", "G–M"…)."""
    notes = sorted(notes, key=lambda n: n.label.lower())
    size = max(1, MAX_IN_FOLDER // 2)
    groups = []
    for i in range(0, len(notes), size):
        part = notes[i:i + size]
        a, b = part[0].label[:1].upper() or "?", part[-1].label[:1].upper() or "?"
        label = a if a == b else f"{a}–{b}"
        groups.append(Node(f"{folder_id}/{i}", label, "folder", "folder", len(part), part))
    return groups


def notes_tree(notes: Dict[str, tuple], vault=None) -> Optional[Node]:
    """
    The vault as a branch of the mind map: {path: (mtime, title, text)}
    (core/library/obsidian._own_notes) → "Your notes".
    Step 1: each note → a card, with its headings under it and its links
            (data["links"], and data["linked_from"] — the notes linking to it)
    Step 2: folders as in the vault; a folder of more than MAX_IN_FOLDER notes
            is split by first letter, so one branch doesn't run off the screen
    Step 3: folders first, then notes, A to Z; counts = notes inside
    """
    from pathlib import Path
    if not notes:
        return None
    base = Path(vault) if vault else None
    # Step 1
    cards: Dict[str, Node] = {}
    by_name: Dict[str, Node] = {}
    for path, (_, title, text) in sorted(notes.items()):
        node = Node(f"n:{path}", title, "note", "file-text",
                    data={"path": path, "links": note_links(text), "linked_from": []})
        # (a "# Title" that just repeats the note's name isn't a heading of its own)
        heads = [(lvl, h) for lvl, h in note_headings(text) if not (lvl == 1 and h.lower() == title.lower())]
        node.children = _heading_nodes(path, heads, title)
        cards[path] = node
        by_name.setdefault(title.lower(), node)
    for node in cards.values():
        node.data["links"] = [by_name[t.lower()].id for t in node.data["links"]
                              if t.lower() in by_name and by_name[t.lower()] is not node]
    ids = {n.id: n for n in cards.values()}
    for node in cards.values():
        for target in node.data["links"]:
            ids[target].data["linked_from"].append(node.id)
    # Step 2
    folders: Dict[str, Node] = {}
    root = Node("notes", "Your notes", "notes", "notebook", len(cards))

    def folder(rel: str) -> Node:
        if rel in ("", "."):
            return root
        if rel not in folders:
            parent = folder(str(Path(rel).parent).replace("\\", "/"))
            folders[rel] = Node(f"nf:{rel}", Path(rel).name, "folder", "folder")
            parent.children.append(folders[rel])
        return folders[rel]

    for path, node in cards.items():
        try:
            rel = str(Path(path).parent.relative_to(base)).replace("\\", "/") if base else ""
        except ValueError:
            rel = ""
        folder(rel).children.append(node)
    # Step 3
    def tidy(n: Node) -> int:
        subs = [c for c in n.children if c.kind == "folder"]
        own = [c for c in n.children if c.kind == "note"]
        total = len(own) + sum(tidy(c) for c in subs)
        subs.sort(key=lambda c: c.label.lower())
        own.sort(key=lambda c: c.label.lower())
        if len(own) > MAX_IN_FOLDER:
            own = _split_alphabetically(own, n.id)
        n.children = subs + own
        n.count = total
        return total
    tidy(root)
    return root


_JOIN = {"a", "an", "and", "of", "the", "for", "from", "to", "in", "on", "with", "without", "by", "or", "at"}
_NUMBERED = re.compile(r"^\d+[.)]$")


def chapter_label(after: str, most: int = 10) -> str:
    """
    Just the heading, out of a passage where the text runs on after it
    ("Signs of Water Nearby - Animal trails at…" → "Signs of Water Nearby"):
    Step 1: take words while they're Capitalised, joining words (of, and…),
            numbers, a dash — or a (bracket)
    Step 2: stop at a plain lowercase word, a hyphen, a new list number
            ("1."), or a "Label:" that starts the text ("Kills: 100%")
    Step 3: if it stopped on running text, the last Capitalised word began
            that sentence ("…Threes You can survive") — leave it off, or cut
            after a closing bracket when there is one
    """
    words = after.split()
    kept, ran_on = [], False
    for i, w in enumerate(words[:most + 2]):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        bare = w.strip("()—–,")
        if i > 0 and (_NUMBERED.match(w) or w == "-"):
            break
        if w.endswith(":") and kept and not (nxt[:1].isupper() or nxt[:1] == "("):
            break
        if bare and bare[:1].islower() and bare.lower() not in _JOIN:
            ran_on = True
            break
        kept.append(w)
        if len(kept) >= most:
            break
    if ran_on and kept:
        closing = max((k for k, w in enumerate(kept) if w.endswith(")")), default=-1)
        if closing >= 0:
            kept = kept[:closing + 1]
        elif len(kept) > 1 and kept[-1][:1].isupper():
            kept = kept[:-1]
    while kept and kept[-1].lower().strip(",") in _JOIN | {"—", "–", "-"}:
        kept.pop()
    return " ".join(kept).rstrip(":.,—– ")


def chapters(texts: Iterable[str], limit: int = 12) -> List[str]:
    """A book's headings (## and ###), in order, from its passages — books
    written in Markdown have them; scanned PDFs usually don't. Headings are
    found by their # marks, as the answers find them (core/ai/librarian)."""
    from core.ai.librarian import _HEADING_MARK
    seen, out = set(), []
    for text in texts:
        marks = list(_HEADING_MARK.finditer(text or ""))
        for k, m in enumerate(marks):
            if len(m.group(1)) == 1:
                continue                        # "# Title" — the book's own name
            end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
            h = chapter_label(text[m.end():end])
            key = h.lower()
            if len(h) >= 3 and key not in seen:
                seen.add(key)
                out.append(h)
                if len(out) >= limit:
                    return out
    return out


def used_in(tab_manager, source_title: str, limit: int = 8) -> List[Dict]:
    """Chats whose answers drew on this book: [{tab, chat_id, title, updated}] newest first."""
    found = []
    for tab in getattr(tab_manager, "tabs", []):
        for chat in tab.all_chats():
            if any(source_title in " ".join(m.get("sources") or []) for m in chat.get("history", [])
                   if m.get("role") == "assistant"):
                found.append({"tab": tab.id, "tab_name": tab.name, "chat_id": chat["id"],
                              "title": chat.get("title") or "New chat", "updated": chat.get("updated", "")})
    found.sort(key=lambda c: c["updated"], reverse=True)
    return found[:limit]
