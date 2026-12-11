"""
The library as a mind map (data: core/library/library_map.py).

"Your library" sits in the middle; the sections branch out to the left and
right, then their folders and books. Click a card to see it on the right
(on a phone: underneath) — what it is, its chapters, which chats drew on it.
Double-click (or Enter) opens or closes a branch. Drag the background to
move around, wheel or +/− to zoom, "Fit" to see everything. "Find" opens the
branches that lead to whatever matches and marks the cards.

Drag a card to put it anywhere: what's under it comes along, and the map
remembers where you put it (memory/library_map_layout.json; "Tidy the
layout" puts everything back). Drag it onto the Trash in the corner to throw
it away: books are hidden from the library at once, notes go to the vault's
.trash folder, and Restore brings them back until the Trash is emptied
(core/library/trash.py).

Your Obsidian notes are a branch too: the vault's folders, its notes, each
note's headings. Notes that [[link]] to each other get a dashed line between
them when both are showing, and the details list the links both ways.

Colours: each branch has its own colour on its lines and on the bar at the
left of its cards (from ui/theme.BRANCHES) — never on the words.
"""

import json
from typing import Dict, List, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame, QGraphicsItem, QGraphicsObject, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from core.app.paths import PROJECT_DIR
from core.app.platform_info import PHONE_LAYOUT
from core.library.library_map import Node
from ui import icons, theme

H_GAP = 56              # space between columns
V_GAP = 10              # space between cards in a column
CARD_H = 34
MAX_TEXT = 240          # longer names are cut with …
DRAG_START = 6          # pixels the pointer moves before a press becomes a drag
LAYOUT_PATH = PROJECT_DIR / "memory" / "library_map_layout.json"


class _Card(QGraphicsObject):
    """One node: a rounded card, a bar in its branch colour, an icon and the name."""
    clicked = Signal(object)
    toggled = Signal(object)

    def __init__(self, node: Node, side: int, depth: int, open_: bool):
        super().__init__()
        self.node, self.side, self.depth, self.open = node, side, depth, open_
        self.marked = False                      # matched by Find
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setCursor(Qt.PointingHandCursor)
        self.setAcceptHoverEvents(True)
        self._hover = False
        self.view = None                          # the MindMap (for dragging)
        self.base = QPointF()                     # where the layout puts it, before your moves
        self._press = self._press_screen = None
        self._dragging = False
        f = theme.qfont("title" if depth == 0 else "body", bold=depth <= 1)
        self.font = f
        fm = QFontMetrics(f)
        self.text = fm.elidedText(node.label, Qt.ElideRight, MAX_TEXT)
        self.extra = f"{node.count:,}" if node.count else ""
        self.small = theme.qfont("caption")
        w = 12 + 18 + 8 + fm.horizontalAdvance(self.text) + 12
        if self.extra:
            w += QFontMetrics(self.small).horizontalAdvance(self.extra) + 8
        if node.children or node.kind == "book":
            w += 18                                 # room for the open/close chevron
        self.w, self.h = w, CARD_H + (8 if depth == 0 else 0)

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.w, self.h)

    def paint(self, p: QPainter, option, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        selected = self.isSelected()
        fill = theme.color("raised" if (selected or self._hover) else "card")
        edge = theme.color("accent") if (selected or self.marked) else theme.color("line")
        r = QRectF(0.5, 0.5, self.w - 1, self.h - 1)
        p.setPen(QPen(QColor(edge), 2 if (selected or self.marked) else 1))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, 8, 8)
        # The branch's colour: a bar on the card's left edge (not the root)
        if self.depth > 0:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.branch(self.node.branch)))
            p.drawRoundedRect(QRectF(1, 5, 3, self.h - 10), 1.5, 1.5)
        # Icon, name, count
        size = theme.icon_px("button")
        p.drawPixmap(QPointF(12, (self.h - size) / 2),
                     icons.pixmap(self.node.icon, size, "text" if self.depth <= 1 else "text_muted"))
        p.setPen(QColor(theme.color("text")))
        p.setFont(self.font)
        x = 12 + size + 8
        fm = QFontMetrics(self.font)
        p.drawText(QRectF(x, 0, self.w, self.h), Qt.AlignVCenter | Qt.AlignLeft, self.text)
        x += fm.horizontalAdvance(self.text) + 8
        if self.extra:
            p.setFont(self.small)
            p.setPen(QColor(theme.color("text_faint")))
            p.drawText(QRectF(x, 0, self.w, self.h), Qt.AlignVCenter | Qt.AlignLeft, self.extra)
        # Opens further: a chevron pointing outwards (down-up when open)
        if self.node.children or self.node.kind == "book":
            name = ("chevron-left" if self.side < 0 else "chevron-right") if not self.open else "chevrons-down-up"
            p.drawPixmap(QPointF(self.w - 22, (self.h - 14) / 2), icons.pixmap(name, 14, "text_faint"))

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self._press, self._press_screen, self._dragging = e.scenePos(), e.screenPos(), False
        self.clicked.emit(self.node)

    def mouseMoveEvent(self, e):
        """A press that moves more than a few pixels drags the card (and what's under it)."""
        if self._press is None or not (e.buttons() & Qt.LeftButton) or self.view is None:
            return
        if not self._dragging:
            if (e.screenPos() - self._press_screen).manhattanLength() < DRAG_START:
                return
            self._dragging = True
            self.setCursor(Qt.ClosedHandCursor)
            self.view.drag_started(self)
        self.view.drag_to(self, e.scenePos() - self._press, e.screenPos())

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self._dragging and self.view is not None:
            self.setCursor(Qt.PointingHandCursor)
            self.view.drag_ended(self, e.scenePos() - self._press, e.screenPos())
        self._press, self._dragging = None, False

    def mouseDoubleClickEvent(self, e):
        self.toggled.emit(self.node)


class MindMap(QGraphicsView):
    """The drawing: lays out what's open, draws lines and cards."""
    picked = Signal(object)            # a Node was clicked
    wants_children = Signal(object)    # a book was opened: fetch its chapters
    trash_dropped = Signal(object)     # a Node was dragged onto the Trash
    trash_opened = Signal()            # the Trash was clicked

    def __init__(self):
        super().__init__()
        self.setObjectName("mindMap")
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.root: Optional[Node] = None
        self.opened: set = set()
        self.marked: set = set()
        self.selected_id = None
        self._cards: Dict[str, _Card] = {}
        self._lines: List[tuple] = []          # (path item, parent card, child card, side)
        self._link_items: List = []
        self._moving: List[tuple] = []         # (card, where it was) while dragging
        self.layout_path = LAYOUT_PATH
        self.offsets: Dict[str, List[float]] = self._load_layout()
        # The Trash: always in the bottom corner, so it's there wherever you drag
        self.trash_btn = QPushButton("Trash", self)
        self.trash_btn.setObjectName("trashZone")
        self.trash_btn.setCursor(Qt.PointingHandCursor)
        self.trash_btn.setToolTip("Drag a book, folder or note here to throw it away. Click to see what's in it.")
        icons.put(self.trash_btn, "trash-2")
        theme.fix_height(self.trash_btn, "action")
        self.trash_btn.clicked.connect(self.trash_opened)
        self._hot = False
        theme.state.changed.connect(self.redraw)

    # ── Where you've put things ────────────────────────────────────────────

    def _load_layout(self) -> Dict[str, List[float]]:
        try:
            data = json.loads(self.layout_path.read_text(encoding="utf-8"))
            return {k: [float(v[0]), float(v[1])] for k, v in data.items()}
        except (OSError, ValueError, TypeError, IndexError):
            return {}

    def _save_layout(self):
        try:
            self.layout_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.layout_path.with_suffix(".saving")
            tmp.write_text(json.dumps(self.offsets), encoding="utf-8")
            tmp.replace(self.layout_path)
        except OSError:
            pass

    def reset_layout(self):
        """Everything back where the layout puts it."""
        self.offsets = {}
        self._save_layout()
        self.redraw()

    # ── The Trash in the corner ────────────────────────────────────────────

    def set_trash_count(self, n: int):
        self.trash_btn.setText(f"Trash · {n}" if n else "Trash")
        self.trash_btn.adjustSize()
        theme.fix_height(self.trash_btn, "action")
        self._place_trash()

    def _place_trash(self):
        b = self.trash_btn
        b.adjustSize()
        b.move(self.width() - b.width() - 16, self.height() - b.height() - 16)
        b.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_trash()

    def _over_trash(self, screen_pos) -> bool:
        point = screen_pos.toPoint() if hasattr(screen_pos, "toPoint") else screen_pos
        p = self.mapFromGlobal(point)
        return self.trash_btn.geometry().adjusted(-8, -8, 8, 8).contains(p)

    def _set_hot(self, hot: bool):
        """The Trash lights up (raised fill, danger border and icon) while a card is over it."""
        if hot == self._hot:
            return
        self._hot = hot
        self.trash_btn.setProperty("hot", hot)
        icons.put(self.trash_btn, "trash-2", "danger" if hot else "text_muted")
        self.trash_btn.style().unpolish(self.trash_btn)
        self.trash_btn.style().polish(self.trash_btn)

    # ── Dragging a card ────────────────────────────────────────────────────

    def drag_started(self, card: _Card):
        """The card and every card shown under it move together."""
        ids = {n.id for n in card.node.walk()}
        self._moving = [(c, QPointF(c.pos())) for nid, c in self._cards.items() if nid in ids]
        for c, _ in self._moving:
            c.setZValue(2)

    def drag_to(self, card: _Card, delta: QPointF, screen_pos):
        for c, start in self._moving:
            c.setPos(start + delta)
        self._redraw_lines()
        self._set_hot(self._over_trash(screen_pos))

    def drag_ended(self, card: _Card, delta: QPointF, screen_pos):
        over = self._over_trash(screen_pos)
        self._set_hot(False)
        for c, _ in self._moving:
            c.setZValue(1)
        self._moving = []
        if over:
            # (handled after this mouse event: the map is rebuilt, which deletes this card)
            QTimer.singleShot(0, lambda node=card.node: self.trash_dropped.emit(node))
            return
        old = self.offsets.get(card.node.id, [0.0, 0.0])
        self.offsets[card.node.id] = [round(old[0] + delta.x(), 1), round(old[1] + delta.y(), 1)]
        self._save_layout()
        self.scene().setSceneRect(self.scene().itemsBoundingRect().adjusted(-80, -80, 80, 80))

    # ── What's shown ───────────────────────────────────────────────────────

    def set_tree(self, root: Node, opened=("root",)):
        self.root = root
        self.opened = set(opened)
        self.redraw()

    def toggle(self, node: Node):
        if node.id in self.opened:
            self.opened.discard(node.id)
        else:
            self.opened.add(node.id)
            if node.kind == "book" and not node.children:
                self.wants_children.emit(node)
        self.redraw()

    def open_path_to(self, ids: set):
        """Open every branch leading to these nodes (for Find)."""
        def walk(n: Node, path: List[str]) -> bool:
            hit = n.id in ids
            for c in n.children:
                if walk(c, path + [n.id]):
                    hit = True
                    self.opened.add(n.id)
            return hit
        if self.root:
            walk(self.root, [])
        self.marked = set(ids)
        self.redraw()

    # ── Layout and drawing ─────────────────────────────────────────────────

    def redraw(self):
        scene = self.scene()
        scene.clear()
        self._cards, self._lines, self._link_items, self._moving = {}, [], [], []
        if not self.root:
            return
        root_card = self._card(self.root, 0, 0)
        # Step 1: share the sections between the right and the left, by height
        right, left, hr, hl = [], [], 0.0, 0.0
        for child in self.root.children:
            h = self._height(child, 1)
            if hr <= hl:
                right.append(child)
                hr += h
            else:
                left.append(child)
                hl += h
        root_card.base = QPointF(-root_card.w / 2, -root_card.h / 2)
        shift = self._offset(self.root.id)
        root_card.setPos(root_card.base + shift)
        # Step 2: each side is a column per depth, children stacked and centred on their parent
        for side, kids, total in ((1, right, hr), (-1, left, hl)):
            y = -total / 2
            for child in kids:
                h = self._height(child, 1)
                self._place(child, 1, side, y, h, root_card, shift)
                y += h
        self._draw_links()
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-80, -80, 80, 80))

    MAX_LINK_LINES = 400

    def _draw_links(self):
        """
        Notes that link to each other ([[…]]): a dashed curve between the two
        cards when both are showing — from the side of each card that faces
        the other, bowed outwards so it doesn't run along a column of cards.
        """
        pen = QPen(QColor(theme.color("text_faint")), 1.2, Qt.DashLine)
        pen.setCapStyle(Qt.RoundCap)
        drawn, done = 0, set()
        for card in list(self._cards.values()):
            if card.node.kind != "note":
                continue
            for target in card.node.data.get("links", []):
                other = self._cards.get(target)
                pair = frozenset((card.node.id, target))
                if other is None or pair in done or drawn >= self.MAX_LINK_LINES:
                    continue
                done.add(pair)                      # linked both ways: one line
                a, b = card.sceneBoundingRect(), other.sceneBoundingRect()
                if a.left() < b.right() and b.left() < a.right():
                    # Same column: leave from the outer side (away from the
                    # middle) and bow outwards, clear of the tree's own lines
                    out = -1 if card.side < 0 else 1
                    start = QPointF(a.left() if out < 0 else a.right(), a.center().y())
                    end = QPointF(b.left() if out < 0 else b.right(), b.center().y())
                    edge = min(start.x(), end.x()) if out < 0 else max(start.x(), end.x())
                    bow = out * (28 + abs(end.y() - start.y()) * 0.12)
                    c1, c2 = QPointF(edge + bow, start.y()), QPointF(edge + bow, end.y())
                else:
                    right = b.center().x() >= a.center().x()
                    start = QPointF(a.right() if right else a.left(), a.center().y())
                    end = QPointF(b.left() if right else b.right(), b.center().y())
                    mid = (start.x() + end.x()) / 2
                    c1, c2 = QPointF(mid, start.y()), QPointF(mid, end.y())
                path = QPainterPath(start)
                path.cubicTo(c1, c2, end)
                item = self.scene().addPath(path, pen)
                item.setZValue(0.5)
                self._link_items.append(item)
                drawn += 1

    def _height(self, node: Node, depth: int) -> float:
        own = CARD_H + V_GAP
        if node.id in self.opened and node.children:
            return max(own, sum(self._height(c, depth + 1) for c in node.children))
        return own

    def _offset(self, node_id: str) -> QPointF:
        o = self.offsets.get(node_id)
        return QPointF(o[0], o[1]) if o else QPointF()

    def _redraw_lines(self):
        """While dragging: the branch lines follow the cards; note links are drawn again."""
        for item, a, b, side in self._lines:
            item.setPath(self._curve(a, b, side))
        for item in self._link_items:
            self.scene().removeItem(item)
        self._link_items = []
        self._draw_links()

    def _card(self, node: Node, depth: int, side: int) -> _Card:
        card = _Card(node, side, depth, node.id in self.opened)
        card.view = self
        card.marked = node.id in self.marked
        card.clicked.connect(self._clicked)
        card.toggled.connect(self.toggle)
        self.scene().addItem(card)
        card.setZValue(1)
        if node.id == self.selected_id:
            card.setSelected(True)
        self._cards[node.id] = card
        return card

    def _place(self, node: Node, depth: int, side: int, top: float, height: float, parent: _Card,
               shift: QPointF = QPointF()):
        """
        Step 1: where the layout puts it (beside its parent's layout place)
        Step 2: moved by your drags — its parents' and its own — so a branch
                you moved keeps its shape
        """
        card = self._card(node, depth, side)
        y = top + (height - V_GAP) / 2 - card.h / 2
        px = parent.base.x() + (parent.w if side > 0 else 0)
        x = px + H_GAP if side > 0 else px - H_GAP - card.w
        card.base = QPointF(x, y)
        shift = shift + self._offset(node.id)
        card.setPos(card.base + shift)
        self._line(parent, card, side, node.branch, depth)
        if node.id in self.opened:
            t = top
            for child in node.children:
                h = self._height(child, depth + 1)
                self._place(child, depth + 1, side, t, h, card, shift)
                t += h

    def _line(self, a: _Card, b: _Card, side: int, branch: int, depth: int):
        """A curve from the parent's edge to the child's edge, in the branch colour."""
        pen = QPen(QColor(theme.branch(branch)), 3 if depth == 1 else 1.6)
        pen.setCapStyle(Qt.RoundCap)
        item = self.scene().addPath(self._curve(a, b, side), pen)
        item.setZValue(0)
        self._lines.append((item, a, b, side))

    @staticmethod
    def _curve(a: _Card, b: _Card, side: int) -> QPainterPath:
        """From the side of the parent facing the child to the child's near side
        (a card dragged past its parent is joined from the other side)."""
        right = (b.pos().x() + b.w / 2) >= (a.pos().x() + a.w / 2)
        start = QPointF(a.pos().x() + (a.w if right else 0), a.pos().y() + a.h / 2)
        end = QPointF(b.pos().x() + (0 if right else b.w), b.pos().y() + b.h / 2)
        mid = (start.x() + end.x()) / 2
        path = QPainterPath(start)
        path.cubicTo(QPointF(mid, start.y()), QPointF(mid, end.y()), end)
        return path

    def _clicked(self, node: Node):
        self.selected_id = node.id
        self.picked.emit(node)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self.selected_id:
            node = next((n for n in self.root.walk() if n.id == self.selected_id), None)
            if node:
                self.toggle(node)
                return
        super().keyPressEvent(e)

    # ── Zoom ───────────────────────────────────────────────────────────────

    def wheelEvent(self, e):
        self.zoom(1.15 if e.angleDelta().y() > 0 else 1 / 1.15)

    def zoom(self, factor: float):
        scale = self.transform().m11() * factor
        if 0.2 <= scale <= 3.0:
            self.scale(factor, factor)

    def fit(self, readable: bool = False):
        """Everything on screen. readable=True never shrinks the words below
        about two-thirds size — it centres on the picked card instead."""
        self.fitInView(self.scene().itemsBoundingRect().adjusted(-20, -20, 20, 20), Qt.KeepAspectRatio)
        if self.transform().m11() > 1.0:
            self.resetTransform()
        if readable and self.transform().m11() < 0.7:
            self.resetTransform()
            self.scale(0.8, 0.8)
            if self.selected_id in self._cards:
                self.centerOn(self._cards[self.selected_id])
                return
        self.centerOn(self.scene().itemsBoundingRect().center())

    def centre_on(self, node_id: str):
        card = self._cards.get(node_id)
        if card:
            self.centerOn(card)


class _Details(QFrame):
    """What's picked: name, where it is, its chapters, the chats that drew on it."""
    open_chat = Signal(str, str)        # section id, chat id
    read = Signal(str, str)             # a book or note to read: its node id, its title
    ask = Signal(str)
    jump = Signal(str)                  # a linked note: show it on the map

    def __init__(self):
        super().__init__()
        self.setObjectName("locationInfo")
        if not PHONE_LAYOUT:
            self.setFixedWidth(300)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(16, 16, 16, 16)
        self.lay.setSpacing(theme.GAP)
        self.show_node(None)

    def _clear(self, layout=None):
        """Everything shown before goes — gone at once, not after the next redraw."""
        layout = layout or self.lay
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout():
                self._clear(item.layout())

    def show_node(self, node: Optional[Node], used: List[Dict] = (), where: str = "",
                  names: Optional[Dict[str, str]] = None):
        self._clear()
        if node is None:
            hint = QLabel("Click a card to see what it is and where it's been used. "
                          "Double-click opens or closes a branch.")
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            self.lay.addWidget(hint)
            self.lay.addStretch()
            return
        head = icons.heading(node.label, node.icon)
        head.text_label.setWordWrap(True)
        self.lay.addWidget(head)
        facts = []
        if where:
            facts.append(where)
        if node.kind == "book":
            facts.append(f"{node.count:,} passages")
        elif node.count:
            facts.append({"wiki": f"{node.count:,} articles", "notes": f"{node.count:,} notes",
                          "docs": f"{node.count:,} documents"}.get(node.kind, f"{node.count:,} passages"))
        if facts:
            line = QLabel(" · ".join(facts))
            line.setObjectName("hint")
            line.setWordWrap(True)
            self.lay.addWidget(line)
        if node.kind in ("book", "note") and node.children:
            self.lay.addWidget(self._group("Chapters" if node.kind == "book" else "Headings"))
            for ch in node.children[:8]:
                lbl = QLabel(ch.label)
                lbl.setWordWrap(True)
                self.lay.addWidget(lbl)
        if node.kind == "note" and node.data.get("path"):
            # Links both ways, each a button that finds that note on the map
            for heading, key in (("Links to", "links"), ("Linked from", "linked_from")):
                ids = node.data.get(key) or []
                if not ids:
                    continue
                self.lay.addWidget(self._group(f"{heading} · {len(ids)}"))
                for nid in ids[:10]:
                    b = QPushButton((names or {}).get(nid, nid.split("/")[-1]))
                    b.setObjectName("navItem")
                    icons.put(b, "link", tip="Show it on the map")
                    theme.fix_height(b, "row")
                    b.clicked.connect(lambda _=False, nid=nid: self.jump.emit(nid))
                    self.lay.addWidget(b)
                if len(ids) > 10:
                    more = QLabel(f"and {len(ids) - 10} more")
                    more.setObjectName("hint")
                    self.lay.addWidget(more)
        if node.kind in ("book", "note", "heading"):
            if node.kind != "heading":
                self._used_in(used)
            row = QHBoxLayout()
            read = QPushButton("Read it")
            icons.put(read, "book-open")
            ask = QPushButton("Ask about it")
            ask.setObjectName("primaryBtn")
            icons.put(ask, "message-circle", "on_accent")
            for b in (read, ask):
                theme.fix_height(b, "action")
                row.addWidget(b)
            read.clicked.connect(lambda: self.read.emit(node.id, node.label))
            ask.clicked.connect(lambda: self.ask.emit(node.data.get("ask") or node.label))
            self.lay.addLayout(row)
        self.lay.addStretch()

    def _used_in(self, used):
        """The chats whose answers drew on this book or note."""
        self.lay.addWidget(self._group("Used in your chats"))
        if used:
            for u in used:
                b = QPushButton(u["title"])
                b.setObjectName("navItem")
                b.setToolTip(f"{u['tab_name']} — open this chat")
                where_icon = icons.section_icon(u["tab"])
                icons.put(b, where_icon)
                theme.fix_height(b, "row")
                b.clicked.connect(lambda _=False, u=u: self.open_chat.emit(u["tab"], u["chat_id"]))
                self.lay.addWidget(b)
        else:
            none = QLabel("Not yet — answers that draw on it will be listed here.")
            none.setObjectName("hint")
            none.setWordWrap(True)
            self.lay.addWidget(none)

    def show_trash(self, items: List[Dict], restore, empty, message: str = ""):
        """
        What's in the Trash: each thing with when it went in and Restore;
        Empty the Trash at the bottom (it asks first). message = what just
        happened ("Moved … to the Trash", or why something couldn't go in).
        """
        from core.library.trash import describe
        self._clear()
        self.lay.addWidget(icons.heading("Trash", "trash-2"))
        if message:
            said = QLabel(message)
            said.setWordWrap(True)
            said.setObjectName("trashNote")
            self.lay.addWidget(said)
        hint = QLabel("Drag books, folders and notes onto the Trash. Books leave searches and answers "
                      "at once; notes go to your vault's .trash folder. Nothing is deleted until you "
                      "empty it.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.lay.addWidget(hint)
        if not items:
            none = QLabel("The Trash is empty.")
            none.setObjectName("hint")
            self.lay.addWidget(none)
        for item in items[:40]:
            row = QHBoxLayout()
            row.setSpacing(theme.GAP)
            words = QVBoxLayout()
            words.setSpacing(0)
            name = QLabel(item.get("label", ""))
            name.setWordWrap(True)
            what = QLabel(describe(item))
            what.setObjectName("hint")
            words.addWidget(name)
            words.addWidget(what)
            row.addLayout(words, 1)
            back = QPushButton()
            back.setObjectName("smallBtn")
            theme.fix_square(back, "row")
            icons.put(back, "undo-2", tip=f"Restore {item.get('label', '')}")
            back.clicked.connect(lambda _=False, i=item["id"]: restore(i))
            row.addWidget(back, 0, Qt.AlignTop)
            self.lay.addLayout(row)
        if len(items) > 40:
            more = QLabel(f"and {len(items) - 40} more")
            more.setObjectName("hint")
            self.lay.addWidget(more)
        if items:
            go = QPushButton("Empty the Trash")
            go.setObjectName("dangerBtn")
            icons.put(go, "trash-2", "danger")
            theme.fix_height(go, "action")
            go.clicked.connect(empty)
            self.lay.addWidget(go)
        self.lay.addStretch()

    @staticmethod
    def _group(text):
        g = QLabel(text)
        g.setObjectName("groupHeading")
        return g


class LibraryMapPanel(QWidget):
    """Toolbar (Find, zoom, fit, tidy) + the map + the details beside it."""
    open_chat = Signal(str, str)
    read = Signal(str, str)
    ask = Signal(str)
    said = Signal(str)                  # a line for the status bar
    trash_changed = Signal(bool)        # something went in or out; True = books deleted (tidy the index)

    def __init__(self, loader=None, chapter_loader=None, used_loader=None, vault=None, trash=None):
        super().__init__()
        from core.library.trash import Trash
        self._loader = loader                   # () -> Node
        self._chapters = chapter_loader         # (Node) -> [str]
        self._used = used_loader                # (title) -> [dict]
        self._vault = vault or (lambda: None)   # () -> the Obsidian vault folder, or None
        self.trash = trash or Trash()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Step 1: toolbar
        bar = QFrame()
        bar.setObjectName("assessmentHeader")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(32, 8, 32, 8)            # (the page's margins — ui/page_frame)
        bl.setSpacing(theme.GAP)
        self._find = QLineEdit()
        self._find.setPlaceholderText("Find in the map")
        self._find.setClearButtonEnabled(True)
        self._find.addAction(icons.icon("search", "text_faint"), QLineEdit.LeadingPosition)
        theme.fix_height(self._find, "row")
        self._find.returnPressed.connect(self._do_find)
        self._find.textChanged.connect(lambda t: t or self._do_find())
        bl.addWidget(self._find, 1)
        for icon, tip, slot in (("minus", "Zoom out", lambda: self.map.zoom(1 / 1.25)),
                                ("plus", "Zoom in", lambda: self.map.zoom(1.25)),
                                ("maximize", "Fit everything on screen", lambda: self.map.fit()),
                                ("chevrons-down-up", "Close every branch", self._collapse),
                                ("move", "Tidy the layout: put every card you moved back in place",
                                 self._tidy)):
            b = QPushButton()
            b.setObjectName("smallBtn")
            theme.fix_square(b, "row")
            icons.put(b, icon, tip=tip)
            b.clicked.connect(slot)
            bl.addWidget(b)
        outer.addWidget(bar)

        # Step 2: the map and the details (side by side; a phone stacks them)
        self.map = MindMap()
        self.details = _Details()
        split = QSplitter(Qt.Vertical if PHONE_LAYOUT else Qt.Horizontal)
        split.addWidget(self.map)
        split.addWidget(self.details)
        split.setStretchFactor(0, 1)
        outer.addWidget(split, 1)
        self.map.picked.connect(self._picked)
        self.map.wants_children.connect(self._load_chapters)
        self.details.open_chat.connect(self.open_chat)
        self.details.read.connect(self.read)
        self.details.ask.connect(self.ask)
        self.details.jump.connect(self.show_on_map)
        self.map.trash_dropped.connect(self._to_trash)
        self.map.trash_opened.connect(lambda: self._show_trash())
        self.map.set_trash_count(self.trash.count())
        self._loaded = False

    def showEvent(self, e):
        super().showEvent(e)
        if not self._loaded and self._loader:
            self.set_tree(self._loader())

    def set_tree(self, root: Node, opened=("root",)):
        self._loaded = True
        self.map.set_tree(root, opened)
        self.map.fit(readable=True)

    def _picked(self, node: Node):
        where = ""
        for parent in self.map.root.walk():
            if node in parent.children and parent.kind in ("section", "folder", "notes", "note", "heading"):
                where = parent.label
        used = self._used(node.label) if (self._used and node.kind in ("book", "note")) else []
        names = None
        if node.kind == "note":
            wanted = set(node.data.get("links", [])) | set(node.data.get("linked_from", []))
            names = {n.id: n.label for n in self.map.root.walk() if n.id in wanted}
        self.details.show_node(node, used, where, names)

    def show_on_map(self, node_id: str):
        """A linked note: open the branches down to it, centre on it, show its details."""
        node = next((n for n in self.map.root.walk() if n.id == node_id), None) if self.map.root else None
        if node is None:
            return
        self.map.selected_id = node_id
        self.map.open_path_to({node_id})
        self.map.centre_on(node_id)
        self._picked(node)

    def _load_chapters(self, node: Node):
        if self._chapters and not node.children:
            for title in self._chapters(node):
                node.children.append(Node(f"c:{node.id}/{title}", title, "chapter", "file-text",
                                          branch=node.branch))

    def _do_find(self):
        words = [w for w in self._find.text().lower().split() if w]
        if not words or not self.map.root:
            self.map.marked = set()
            self.map.redraw()
            return
        hits = {n.id for n in self.map.root.walk() if n.kind != "root"
                and all(w in n.label.lower() for w in words)}
        self.map.open_path_to(hits)
        if hits:
            self.map.centre_on(next(iter(hits)))

    # ── The Trash ──────────────────────────────────────────────────────────

    def _reload(self):
        """The map again, as it was (branches open, where you are), without what's in the Trash."""
        if self._loader:
            centre = self.map.mapToScene(self.map.viewport().rect().center())
            self.map.set_tree(self._loader(), self.map.opened)
            self.map.centerOn(centre)
        self.map.set_trash_count(self.trash.count())

    def _show_trash(self, message: str = ""):
        self.details.show_trash(self.trash.items(), self._restore, self._empty, message)

    def _to_trash(self, node: Node):
        """A card dropped on the Trash: in it goes (or back it springs, with why)."""
        try:
            self.trash.put(node, self._vault())
        except (ValueError, OSError) as e:
            self.map.redraw()                   # the card springs back
            self._show_trash(str(e))
            self.said.emit(f"⚠ {e}")
            return
        if self.map.selected_id == node.id:
            self.map.selected_id = None
        self._reload()
        self._show_trash(f"Moved “{node.label}” to the Trash.")
        self.said.emit(f"✓ “{node.label}” is in the Trash — Restore is beside it")
        self.trash_changed.emit(False)

    def _restore(self, item_id: str):
        name = self.trash.restore(item_id)
        if not name:
            return
        self._reload()
        self._show_trash(f"Restored “{name}”.")
        self.said.emit(f"✓ Restored {name}")
        self.trash_changed.emit(False)

    def _empty(self):
        from ui.layout_helpers import confirm_danger
        n = self.trash.count()
        if not n or not confirm_danger(
                self, "Empty the Trash",
                f"Delete {'this' if n == 1 else f'these {n}'} for good? Books' files and their page "
                "pictures are deleted, and the notes in it. This can't be undone.", "Delete for good"):
            return
        books, notes = self.trash.empty()
        self._reload()
        parts = [f"{books} book{'s' if books != 1 else ''}" if books else "",
                 f"{notes} note{'s' if notes != 1 else ''}" if notes else ""]
        done = " and ".join(p for p in parts if p) or "nothing left on disk"
        self._show_trash(f"Deleted {done}.")
        self.said.emit(f"✓ Trash emptied: {done} deleted")
        self.trash_changed.emit(books > 0)

    def _tidy(self):
        self.map.reset_layout()
        self.map.fit(readable=True)

    def _collapse(self):
        self.map.opened = {"root"}
        self.map.marked = set()
        self.map.redraw()
        self.map.fit()
