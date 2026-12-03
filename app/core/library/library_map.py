"""
The library as a mind map (no Qt here — ui/panels/library_map.py draws it).

  Your library
  ├── Survival            ← each app section, with the folders it reads
  │   ├── US Army Survival Manual FM 3-05.70     (412 passages)
  │   │   ├── Water procurement                  ← the book's own headings,
  │   │   └── Firecraft                            fetched when you open it
  │   └── …
  ├── Every section       ← books every section reads (the_knowledge, foxfire…)
  ├── Your notes          ← the Obsidian vault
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
SECTION_ORDER = ["survival", "medical", "farming", "build", "chemistry", "electronics",
                 "navigation", "prometheus"]
SECTION_ICONS = {"survival": "flame", "medical": "heart-pulse", "farming": "sprout", "build": "hammer",
                 "chemistry": "flask-conical", "electronics": "zap", "navigation": "compass",
                 "prometheus": "message-circle"}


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
          documents: List[str] = (), wiki_articles: int = 0, cross_tab: Iterable[str] = ()) -> Node:
    """
    The whole map. tabs = the app's sections (each with .id, .name, .domains);
    counts from book_counts(); title_for(source) → a book's readable title.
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

    # Step 2: a folder holding a single book is just that book (one less level to open)
    for sec in sections.values():
        flat = []
        for f in sec.children:
            if len(f.children) == 1:
                flat.append(f.children[0])
            else:
                f.count = sum(b.count for b in f.children)
                f.children.sort(key=lambda b: b.label.lower())
                flat.append(f)
        sec.children = sorted(flat, key=lambda x: (x.kind != "folder", x.label.lower()))
        sec.count = sum(x.count for x in sec.children)

    ordered = [sections[s] for s in SECTION_ORDER if s in sections]
    ordered += [sections[s] for s in ("*every", "*other") if s in sections]
    if notes:
        ordered.append(Node("notes", "Your notes", "notes", "notebook", len(notes),
                            [Node(f"n:{t}", t, "note", "file-text") for t in list(notes)[:40]]))
    if documents:
        ordered.append(Node("docs", "Your documents", "docs", "paperclip", len(documents),
                            [Node(f"d:{t}", t, "note", "file-text") for t in list(documents)[:40]]))
    if wiki_articles:
        ordered.append(Node("wiki", "Wikipedia", "wiki", "search", wiki_articles))
    for i, node in enumerate(ordered):
        for item in node.walk():
            item.branch = i
    root.children = ordered
    root.count = sum(n.count for n in ordered if n.kind == "section")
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
