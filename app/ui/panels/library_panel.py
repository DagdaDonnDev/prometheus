"""
The Library section: two views of your library, switched at the top.
  Search     type and find (ui/panels/wiki_search.py — unchanged)
  Mind map   everything at a glance, branch by branch (ui/panels/library_map.py)
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QStackedWidget, QTabBar, QVBoxLayout, QWidget

from ui import icons
from ui.panels.library_map import LibraryMapPanel
from ui.panels.wiki_search import WikiSearchWidget


class LibraryPanel(QWidget):
    ask_about = Signal(str)
    ask_in = Signal(str, str)
    open_chat = Signal(str, str)

    def __init__(self, knowledge, map_loader=None, chapter_loader=None, used_loader=None):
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
        # Step 2: the views
        self.search = WikiSearchWidget(knowledge)
        self.mind_map = LibraryMapPanel(map_loader, chapter_loader, used_loader)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.search)
        self.stack.addWidget(self.mind_map)
        lay.addWidget(self.stack, 1)
        self.views.currentChanged.connect(self.stack.setCurrentIndex)
        # Step 3: what the views ask the window to do
        self.search.ask_about.connect(self.ask_about)
        self.search.ask_in.connect(self.ask_in)
        self.mind_map.ask.connect(self.ask_about)
        self.mind_map.open_chat.connect(self.open_chat)
        self.mind_map.read.connect(self._read)

    def _read(self, node_id: str, title: str):
        """
        'Read it' on the map → the book itself (the PDF, in whatever opens
        PDFs on this computer). Only if there's no file to open (a note,
        a document, a book whose file has moved) → the Search view instead.
        """
        if node_id.startswith("b:") and "/" in node_id:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            from core.library.search_all import book_file
            domain, source = node_id[2:].rsplit("/", 1)
            path = book_file(domain, source)
            if path and path.exists() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
                return
        self.views.setCurrentIndex(0)
        self.search._box.setText(title)
        self.search._search_now()

    def show_map(self):
        self.views.setCurrentIndex(1)

    def focus_search(self):
        if self.views.currentIndex() == 0:
            self.search.focus_search()
