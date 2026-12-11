"""
The Library section: two views of your library, switched at the top.
  Search     type and find (ui/panels/wiki_search.py — unchanged)
  Mind map   everything at a glance, branch by branch (ui/panels/library_map.py)
And the book reader (ui/panels/book_reader.py), which opens right here in
place of both — pages like a book — with "‹ Library" to go back.
"""

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QStackedWidget, QTabBar, QVBoxLayout, QWidget

from ui import icons
from ui.panels.library_map import LibraryMapPanel
from ui.panels.wiki_search import WikiSearchWidget


class LibraryPanel(QWidget):
    ask_about = Signal(str)
    ask_in = Signal(str, str)
    open_chat = Signal(str, str)

    # Each view's name, icon and intro line (page_frame rule 1)
    HEADS = [("Search", "search", "Your books, notes and Wikipedia at once — each result says where it's "
              "from. Click one to read it here."),
             ("Mind map", "network", "Everything in your library as a map. Click a card to see what it is and "
              "where it's been used; drag cards to arrange them, or onto the Trash.")]

    def __init__(self, knowledge, map_loader=None, chapter_loader=None, used_loader=None, vault=None):
        super().__init__()
        self.setObjectName("wikiPanel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # Step 1: the view switch
        self.views = QTabBar()
        self.views.setDrawBase(False)
        self.views.setExpanding(False)
        self.views.addTab(icons.icon("search"), "Search")
        self.views.addTab(icons.icon("network"), "Mind map")
        lay.addWidget(self.views)
        # Step 1a: the shared page header (ui/page_frame) — its name and intro follow the view
        from ui import page_frame
        self._head_box = QWidget()
        hb = page_frame.body_layout(self._head_box, (page_frame.MARGINS[0], page_frame.MARGINS[1],
                                                     page_frame.MARGINS[2], 4))
        self.header = page_frame.PageHeader(*self.HEADS[0])
        hb.addWidget(self.header)
        lay.addWidget(self._head_box)
        # Step 1b: adding books — drop them on the page, or Add books (roadmap item 10)
        from ui.panels.import_bar import ImportBar
        self.importer = ImportBar()
        lay.addWidget(self.importer)
        self.setAcceptDrops(True)
        # Step 2: the views
        self.search = WikiSearchWidget(knowledge)
        self.mind_map = LibraryMapPanel(map_loader, chapter_loader, used_loader, vault)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.search)
        self.stack.addWidget(self.mind_map)
        lay.addWidget(self.stack, 1)
        self.views.currentChanged.connect(self.stack.setCurrentIndex)
        self.views.currentChanged.connect(self._show_head)
        # Step 3: what the views ask the window to do
        self.search.ask_about.connect(self.ask_about)
        self.search.ask_in.connect(self.ask_in)
        self.mind_map.ask.connect(self.ask_about)
        self.mind_map.open_chat.connect(self.open_chat)
        self.mind_map.read.connect(self._read)
        self.search.read_book.connect(self.open_book)
        self.reader = None
        self.tts = None                         # the window's voice (Read aloud in the reader)
        self._outside = False

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.importer.offer(paths)
            e.acceptProposedAction()

    def use_outside_switch(self):
        """The window's left bar picks Search or Mind map (layout "C"): no tabs here."""
        self._outside = True
        self.views.hide()

    def show_view(self, i: int):
        """0 Search, 1 Mind map (closes an open book first)."""
        if self.reader is not None:
            self.close_book()
        self.views.setCurrentIndex(i)
        self.stack.setCurrentIndex(i)
        self._show_head(i)
        if i == 0:
            self.search.focus_search()

    def open_book(self, path: str, title: str, domain: str = "", source: str = "", page: int = 0) -> bool:
        """The book in the reader, here in the Library (page is 1-based; 0 =
        where you left off). False when there's nothing that can be shown."""
        from core.library import book_pages
        from ui.panels.book_reader import BookReader
        pages = book_pages.open_book(path, domain, source)
        if pages is None:
            return False
        self.close_book()
        self.reader = BookReader(pages, title, path, domain, start=(page - 1) if page else None,
                                 key=path or f"{domain}/{source}", back=self.close_book,
                                 tts=getattr(self, "tts", None))
        self.reader.ask_about.connect(lambda d, t: self.ask_in.emit(d, t))
        self.stack.addWidget(self.reader)
        self.stack.setCurrentWidget(self.reader)
        self.views.hide()
        self._head_box.hide()                   # (the reader has its own head: the book's name, ‹ Library)
        self.reader.view.setFocus()
        return True

    def close_book(self):
        """‹ Library: back to the view you came from."""
        if self.reader is not None:
            self.reader.close_reader()
            self.stack.removeWidget(self.reader)
            self.reader.deleteLater()
            self.reader = None
        self.views.setVisible(not self._outside)
        self.stack.setCurrentIndex(self.views.currentIndex())
        self._show_head(self.views.currentIndex())

    def _show_head(self, i: int):
        title, icon, intro = self.HEADS[max(0, min(i, len(self.HEADS) - 1))]
        self.header.set_title(title)
        self.header.set_icon(icon)
        self.header.set_intro(intro)
        self._head_box.show()

    def _read(self, node_id: str, title: str):
        """
        'Read it' on the map → the book itself, as pages, right here. Only if
        there's nothing to show (a note, a document, a book whose file has
        moved) → the Search view instead, looking it up.
        """
        # One of your notes (or a heading in one): the note itself, as pages;
        # a heading is found and marked like Find
        if node_id.startswith(("n:", "h:")):
            path = node_id[2:].rsplit("#", 1)[0] if node_id.startswith("h:") else node_id[2:]
            if Path(path).exists():
                name = Path(path).stem
                if self.open_book(path, name):
                    if node_id.startswith("h:") and self.reader is not None:
                        self.reader.mark_passage(title, None)
                    return
        if node_id.startswith("b:") and "/" in node_id:
            from core.library.search_all import book_file
            domain, source = node_id[2:].rsplit("/", 1)
            path = book_file(domain, source)
            if self.open_book(str(path) if path else "", title, domain, source):
                return
        self.views.setCurrentIndex(0)
        self.search._box.setText(title)
        self.search._search_now()

    def show_map(self):
        self.views.setCurrentIndex(1)

    def focus_search(self):
        if self.views.currentIndex() == 0:
            self.search.focus_search()
