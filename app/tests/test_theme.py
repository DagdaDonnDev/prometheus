"""
The UI guidelines, checked (owner, 2026-12-02):
  - colours are tokens with a dark and a light value; text reaches 4.5:1 and
    coloured marks 3:1 against every surface, in both themes
  - nothing outside ui/theme.py writes a colour; style.qss only uses tokens
  - no emoji as icons; every icon named in the code exists
  - every button is one of the fixed heights (phone: at least 48), measured
    on the rendered widgets, not read from the code
"""

import ast
import importlib.util
import os
import re
import subprocess
import sys
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(APP, "ui")


def _ui_files():
    for root, _, files in os.walk(UI):
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(root, f)


def _strings(path):
    """Every string literal in a file that isn't a docstring."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                docs.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.lineno, node.value


class TestColours(unittest.TestCase):
    def test_text_and_marks_are_readable_on_every_surface(self):
        from ui import theme
        for name, values in theme.THEMES.items():
            for surface in theme.SURFACES:
                for text in theme.TEXTS:
                    ratio = theme.contrast(values[text], values[surface])
                    self.assertGreaterEqual(ratio, 4.5, f"{name}: {text} on {surface} is {ratio:.2f}:1")
                for mark in theme.MARKS:
                    ratio = theme.contrast(values[mark], values[surface])
                    self.assertGreaterEqual(ratio, 3.0, f"{name}: {mark} on {surface} is {ratio:.2f}:1")
            for colour in theme.BRANCHES[name]:            # mind map lines and bars
                for surface in ("bg", "surface", "card"):
                    self.assertGreaterEqual(theme.contrast(colour, values[surface]), 3.0, f"{name} branch {colour}")
            # Words on the filled buttons
            self.assertGreaterEqual(theme.contrast(values["on_accent"], values["accent_fill"]), 4.5)
            self.assertGreaterEqual(theme.contrast(values["on_danger"], values["danger_fill"]), 4.5)

    def test_both_themes_have_the_same_tokens(self):
        from ui import theme
        for name, values in theme.THEMES.items():
            self.assertEqual(set(values), set(theme.THEMES["dark"]), name)
            self.assertIn(name, theme.THEME_INFO)
            self.assertIn(theme.THEME_INFO[name]["base"], theme.MAP)
        self.assertEqual(set(theme.MAP["dark"]), set(theme.MAP["light"]))

    def test_the_style_sheet_uses_only_tokens(self):
        from ui import theme
        with open(os.path.join(UI, "style.qss"), encoding="utf-8") as f:
            raw = f.read()
        body = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b(?![\w-])", body), [],
                         "a colour written straight into style.qss")
        self.assertEqual(re.findall(r"\b\d+px\b", " ".join(re.findall(r"font-size:[^;]+;", body))), [],
                         "a font size written straight into style.qss (use @f_…)")
        for name in theme.THEMES:
            theme.state.name = name
            sheet = theme.stylesheet()                 # raises on an unknown @token
            self.assertNotIn("@", re.sub(r'url\("[^"]*"\)', "", sheet))
        theme.state.name = "dark"

    def test_no_colours_in_the_code(self):
        for path in _ui_files():
            if path.endswith("theme.py"):
                continue
            for line, text in _strings(path):
                self.assertIsNone(re.search(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", text),
                                  f"{os.path.relpath(path, APP)}:{line} writes a colour: {text[:60]}")


class TestIcons(unittest.TestCase):
    # Marks the status line turns into icons (StatusLine.MARKS) — never shown as text
    STATUS_MARKS = "✓⚠⏹💡⚕🚨🛡❓"
    EMOJI = re.compile("[\U0001F000-\U0001FFFF☀-➿⬀-⯿⌀-⏿️]")

    def test_no_emoji_in_what_the_screens_show(self):
        for path in _ui_files():
            for line, text in _strings(path):
                for ch in self.EMOJI.findall(text):
                    if ch in self.STATUS_MARKS and text.lstrip().startswith(ch):
                        continue                          # a status-line mark (drawn as an icon)
                    if path.endswith("main_window.py") and len(text) <= 2:
                        continue                          # StatusLine.MARKS keys
                    self.fail(f"{os.path.relpath(path, APP)}:{line} shows an emoji: {text[:60]!r}")

    def test_every_icon_named_exists(self):
        from ui import icons
        names = set(icons.SECTION_ICONS.values())
        pattern = re.compile(r'(?:icons\.(?:put|icon|label|heading)\([^)]*?|icon_line\(|tool\(|section_icon\([^)]*\) or )"([a-z0-9-]+)"')
        for path in _ui_files():
            with open(path, encoding="utf-8") as f:
                names.update(pattern.findall(f.read()))
        from ui.dialogs import assessment
        from ui.panels import quick_access
        names.update(assessment.OPTION_ICONS.values())
        names.update(p[1].rstrip("!") for p in assessment.generate_priorities(
            {"injury": "serious", "temperature": "freezing", "companions": "group", "supplies": "tools"}))
        names.update(a["icon"] for a in quick_access.QUICK_ACTIONS)
        names.discard("")
        from ui import theme
        names -= set(theme.THEMES["dark"]) | set(theme.ICONS) | set(theme.FONTS)   # tones, sizes, text steps
        names -= {"icon"}
        missing = sorted(n for n in names if not os.path.exists(os.path.join(icons.ICON_DIR, n + ".svg")))
        self.assertEqual(missing, [])
        self.assertTrue(os.path.exists(os.path.join(icons.ICON_DIR, "LICENSE")))


# ── Rendered sizes ─────────────────────────────────────────────────────────

MEASURE = r'''
import os, sys, json
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["HF_HUB_OFFLINE"] = "1"
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[2])
from PySide6.QtWidgets import QApplication, QPushButton, QToolButton, QWidget, QLineEdit
app = QApplication([])
from ui import theme
theme.apply(app, sys.argv[3], 100)

from core.you.memory import Memory
from core.you.tabs import TabManager
from core.voice.stt import STTEngine
from ui.chat.nav_panel import NavPanel
from ui.chat.chats_panel import ChatsPanel
from ui.chat.input_bar import InputBar
from ui.chat.chat_view import ChatView
from ui.panels.sidebar import Sidebar
from ui.panels.review_panel import ReviewPanel
from ui.panels.quick_access import QuickAccessWidget
from ui.panels.wiki_search import WikiSearchWidget
from ui.dialogs.assessment import AssessmentWidget
from ui.dialogs.skill_tree import SkillTreeWidget
from ui.dialogs.settings_dialog import SettingsDialog
from core.app.config import Config

memory = Memory()
tabs = TabManager()
from core.you import claims
claims.stage([claims.Claim("person", "Kate (sister)", "Kate is your sister", "my sister Kate", 0.7),
              claims.Claim("work", "carpenter", "You work as a carpenter", "I'm a carpenter", 0.7)], memory)

class _STT:
    available = False
    error = "off"

chat = ChatView()
tab = tabs.get_tab("survival")
tab.history = [{"role": "user", "content": "how do I purify water"},
               {"role": "assistant", "content": "Boil it for a minute."}]
chat.load_tab(tab)
screens = {
    "nav": NavPanel(tabs, ChatsPanel()), "composer": InputBar(_STT()), "chat": chat,
    "sidebar": Sidebar(memory), "review": ReviewPanel(memory), "quick_help": QuickAccessWidget(),
    "search": WikiSearchWidget(), "situation_check": AssessmentWidget(memory, tabs),
    "skills": SkillTreeWidget(memory), "settings": SettingsDialog(Config(), memory),
}
from ui.panels.library_map import LibraryMapPanel
from ui.chat.chat_switcher import ChatSwitcher
from core.library.library_map import Node
lib = LibraryMapPanel()
book = Node("b:1", "Where There Is No Doctor", "book", "book-open", 400)
lib.set_tree(Node("root", "Your library", "root", "book-open", children=[book]))
lib.details.show_node(book, [{"tab": "medical", "tab_name": "Medical", "chat_id": "c1", "title": "A cut"}])
screens["mind_map"] = lib
screens["switcher"] = ChatSwitcher(tabs)
found = {}
for name, w in screens.items():
    w.resize(412 if os.environ.get("PROMETHEUS_PHONE_LAYOUT") else 1000, 800)
    w.show()
    app.processEvents()
    for b in w.findChildren(QWidget):
        if not b.isVisibleTo(w):
            continue
        if isinstance(b, QPushButton) or (isinstance(b, QToolButton) and b.objectName() == "quickBtn"):
            found.setdefault(name, []).append([b.text() or b.toolTip() or b.objectName(), b.height()])
        elif isinstance(b, QLineEdit) and b.objectName() in ("chatSearch", "wikiSearch"):
            found.setdefault(name, []).append(["search box", b.height()])
print(json.dumps(found))
'''


def _measure(phone: bool, look: str) -> dict:
    import json
    import tempfile
    env = dict(os.environ)
    env.pop("PROMETHEUS_PHONE_LAYOUT", None)
    if phone:
        env["PROMETHEUS_PHONE_LAYOUT"] = "1"
    with tempfile.TemporaryDirectory() as work:
        os.makedirs(os.path.join(work, "memory"))
        out = subprocess.run([sys.executable, "-c", MEASURE, APP, work, look], env=env,
                             capture_output=True, text=True, timeout=180)
    if out.returncode != 0:
        raise AssertionError(out.stderr[-3000:])
    return json.loads(out.stdout.strip().splitlines()[-1])


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "needs PySide6")
class TestRenderedSizes(unittest.TestCase):
    def check(self, phone: bool, look: str):
        from ui import theme
        allowed = set((theme.PHONE_HEIGHTS if phone else theme.HEIGHTS).values())
        found = _measure(phone, look)
        for screen in ("nav", "composer", "review", "quick_help", "search", "situation_check", "settings",
                       "mind_map"):
            self.assertIn(screen, found)
        wrong = [(screen, label, h) for screen, buttons in found.items()
                 for label, h in buttons if h not in allowed]
        self.assertEqual(wrong, [], f"buttons off the fixed heights {sorted(allowed)}")
        if phone:
            small = [(s, l, h) for s, b in found.items() for l, h in b if h < 48]
            self.assertEqual(small, [], "phone touch targets under 48")

    def test_desktop_dark(self):
        self.check(False, "dark")

    def test_desktop_light(self):
        self.check(False, "light")

    def test_phone(self):
        self.check(True, "dark")


if __name__ == "__main__":
    unittest.main()


class TestWireframeIcons(unittest.TestCase):
    """Owner, 2026-12-11: the retro and sci-fi themes get wireframe icons; Dark, Light and the
    two high-contrast themes keep the plain ones."""

    def test_which_themes(self):
        from ui import theme
        old = theme.state.name
        try:
            for name in theme.THEME_INFO:
                theme.state.name = name
                want = "plain" if name in ("dark", "light", "contrast_dark", "contrast_light") else \
                    ("wire" if theme.THEME_INFO[name]["base"] == "light" else "wire_glow")
                self.assertEqual(theme.icon_style(), want, name)
        finally:
            theme.state.name = old

    def test_the_wireframe_itself(self):
        from ui.icons import _svg, wireframe
        w = wireframe(_svg("radio"))
        self.assertIn('stroke-width="1.25"', w)
        self.assertIn('stroke-linecap="square"', w)
        self.assertIn('stroke-linejoin="miter"', w)
        self.assertNotIn("<circle", w)                # circles become polygons
        self.assertIn("<polygon", w)
        self.assertNotIn(' rx="', wireframe(_svg("calculator")))   # no rounded corners

    def test_each_style_is_drawn_and_cached_apart(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui import icons, theme
        try:
            theme.apply(app, "dark", 100, False)
            plain = icons.pixmap("radio", 20, "text").toImage()
            theme.apply(app, "terminal", 100, False)
            wire = icons.pixmap("radio", 20, "text").toImage()
            self.assertNotEqual(plain, wire)
        finally:
            theme.apply(app, "dark", 100, False)
