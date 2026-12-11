"""
Apps Prometheus writes (owner, 2026-12-10): checked before they run (static check,
a test run, the librarian's review), run in the sandbox in their own folder, drawn
in the right bar, kept as tools when installed. A crash only closes the app.
"""
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from core import apps

TALLY = '''
def start(app):
    app.data.setdefault("count", 0)
    app.label(f"Count: {app.data['count']}", id="count")
    app.button("add", "Add one")

def on_event(app, name, values):
    if name == "add":
        app.data["count"] += 1
    app.set("count", f"Count: {app.data['count']}")
'''

GAME = '''
W, H = 8, 4

def draw(app):
    app.set("board", ["".join("@" if (x, y) == app.dot else "." for x in range(W)) for y in range(H)])

def start(app):
    app.dot = (0, 0)
    app.tick = 0.05
    app.screen("board", W, H)
    draw(app)

def on_event(app, name, values):
    if name == "key" and values.get("key") == "right":
        app.dot = ((app.dot[0] + 1) % W, app.dot[1])
    draw(app)
'''


class TestCheck(unittest.TestCase):
    def test_good_apps_pass(self):
        self.assertEqual(apps.check_code(TALLY), [])
        self.assertEqual(apps.check_code(GAME), [])

    def test_what_it_may_not_do(self):
        cases = {
            "import os\ndef start(app):\n    os.remove('x')": "imports os",
            "import subprocess\ndef start(app): pass": "imports subprocess",
            "from core.ai import llm\ndef start(app): pass": "Prometheus's own code",
            "import tkinter\ndef start(app): pass": "windows of its own",
            "def start(app):\n    eval('1')": "eval()",
            "def start(app):\n    ().__class__.__bases__[0].__subclasses__()": "insides",
            "def start(app):\n    open('../../config.json', 'w')": "plain file names",
            "def start(app):\n    open(app.data['f'])": "worked out while running",
            "def start(app):\n    x = 'core/ai/llm.py'": "Prometheus's own files",
            "def start(app):\n    app._widgets = []": "the app's insides",
            "def start(app): pass\nwhile True:\n    pass": "top level",
            "def begin(app): pass": "no start(app)",
            "def start(app)\n    pass": "doesn't read as Python",
        }
        for code, words in cases.items():
            problems = " | ".join(apps.check_code(code))
            self.assertIn(words, problems, code)

    def test_asked_for_an_app(self):
        for text in ("Make a script to to make a very simple snake game", "make a simple game of snake",
                     "can you build me an app to track our food", "write a tic tac toe game",
                     "I need a tool to track our water"):
            self.assertTrue(apps.wants_app(text), text)
        for text in ("how do I make soap", "make a list of edible plants", "what's a good game to play outside?",
                     "write a script to calculate the area"):
            self.assertFalse(apps.wants_app(text), text)


class TestRunning(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_test_run(self):
        self.assertEqual(apps.test_run(TALLY), "")
        self.assertEqual(apps.test_run(GAME), "")
        crash = "def start(app):\n    app.button('go', 'Go')\ndef on_event(app, n, v):\n    1 / 0\n"
        self.assertIn("ZeroDivisionError", apps.test_run(crash))
        # A cursor that's never drawn: the arrow keys change nothing on the screen
        hidden = ("def start(app):\n    app.x = 0\n    app.screen('b', 4, 2)\n    app.set('b', ['....', '....'])\n"
                  "def on_event(app, n, v):\n    if n == 'key' and v['key'] == 'right':\n        app.x += 1\n")
        self.assertIn("the arrow keys change x but the screen isn't drawn again", apps.test_run(hidden))
        self.assertIn("arrow keys don't change anything",
                      apps.test_run("def start(app):\n    app.screen('b', 2, 1)\n    app.set('b', ['..'])\n"))
        # A set in app.data comes back as something else after closing
        kept = ("def start(app):\n    app.data['seen'] = {1, 2}\n    app.label('x')\n")
        self.assertIn("can't be saved", apps.test_run(kept))
        # "R restarts" — every letter is pressed, so a broken restart shows
        restart = ("def start(app):\n    app.label('x')\ndef on_event(app, n, v):\n    if v.get('key') == 'r':\n"
                   "        start(app, 1)\n")
        self.assertIn("TypeError", apps.test_run(restart))
        # A record-keeper: Add must show in the table, Remove must take the row picked, dates kept as text
        STORE = '''
def show(app):
    app.set("t", [[i["name"], i["when"]] for i in app.data["items"]])

def start(app):
    app.data.setdefault("items", [])
    app.picked = 0
    app.input("name", "Name")
    app.input("when", "Date")
    app.button("add", "Add")
    app.button("remove", "Remove")
    app.table("t", ["Name", "Date"])
    show(app)

def on_event(app, name, values):
    if name == "select":
        app.picked = values["index"]
    elif name == "add":
        app.data["items"].append({"name": app.get("name"), "when": app.get("when")})
    elif name == "remove" and 0 <= app.picked < len(app.data["items"]):
        app.data["items"].pop(app.picked)
        app.picked = 0
    show(app)
'''
        self.assertEqual(apps.test_run(STORE), "")
        self.assertIn("nothing on the screen", apps.test_run(STORE.replace("    show(app)\n'''", "'''")
                                                             .replace("app.picked = 0\n    show(app)", "app.picked = 0")))
        self.assertIn("took the first one", apps.test_run(STORE.replace("pop(app.picked)", "pop(0)")))
        dated = STORE.replace('"when": app.get("when")', '"when": __import__("x")') \
            .replace("def show", "import datetime\ndef show").replace(
            '"when": __import__("x")', '"when": datetime.date.fromisoformat(app.get("when"))')
        self.assertIn("can't be saved", apps.test_run(dated))
        loop = "def start(app):\n    app.button('go', 'Go')\ndef on_event(app, n, v):\n    while True:\n        pass\n"
        self.assertIn("loops forever", apps.test_run(loop, time_limit=3))

    def _run(self, code, events=(), wait=1.2, slug=""):
        tool = apps.save("Test app", "", code, root=self.root, slug=slug)
        tool_folder = self.root / tool.slug
        tool = apps.Tool(tool.slug, "Test app")
        tool.__class__ = type("T", (apps.Tool,), {"folder": property(lambda s: tool_folder)})
        msgs, ends = [], []
        p = apps.AppProcess(tool, msgs.append, ends.append)
        self.assertTrue(p.start())
        time.sleep(wait)
        for e, v in events:
            p.send(e, v)
            time.sleep(0.3)
        time.sleep(0.4)
        p.stop()
        time.sleep(0.3)
        return msgs, ends, tool_folder

    def test_runs_keeps_its_data_and_cleans_up(self):
        msgs, ends, folder = self._run(TALLY, [("add", {}), ("add", {})])
        self.assertEqual(msgs[0]["ui"][0]["value"], "Count: 0")
        self.assertEqual(msgs[-1]["set"]["count"], "Count: 2")
        self.assertEqual((folder / "data.json").read_text(), '{"count": 2}')
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ["data.json", "meta.json", "tool.py"])
        self.assertEqual(ends, [""])
        msgs, _, _ = self._run(TALLY, slug=folder.name)                   # next time: the count is kept
        self.assertEqual(msgs[0]["ui"][0]["value"], "Count: 2")

    def test_a_game_hears_keys_and_ticks(self):
        msgs, ends, _ = self._run(GAME, [("key", {"key": "right"})])
        screens = [m["set"]["board"] for m in msgs if "set" in m and "board" in m["set"]]
        self.assertTrue(any(row.startswith(".@") for s in screens for row in s[:1]), screens[-1:])

    def test_runtime_guard_holds_without_the_static_check(self):
        # Even if a bad app got past the checks, the sandbox stops it at run time
        bad = "def start(app):\n    open('../escape.txt', 'w').write('x')\n"
        msgs, ends, folder = self._run(bad, wait=1.5)
        self.assertFalse((folder.parent / "escape.txt").exists())
        self.assertTrue(any(m.get("fatal") for m in msgs), msgs)
        self.assertTrue(ends and "stopped" in ends[0], ends)

    def test_store(self):
        t = apps.save("Snake", "Arrow keys", GAME, asked="make snake", root=self.root)
        self.assertEqual(apps.tools(installed_only=True, root=self.root), [])
        apps.install(t.slug, True, root=self.root)
        self.assertEqual([x.title for x in apps.tools(installed_only=True, root=self.root)], ["Snake"])
        t2 = apps.save("Snake", "", GAME, root=self.root)
        self.assertNotEqual(t2.slug, t.slug)                                # a second snake, its own folder
        same = apps.save("Snake faster", "", GAME, slug=t.slug, root=self.root)
        self.assertTrue(apps.get(same.slug, root=self.root).installed)       # a change keeps it installed
        self.assertTrue(apps.remove(t.slug, root=self.root))


class TestMake(unittest.TestCase):
    def test_writes_fixes_and_is_reviewed(self):
        replies = ["TITLE: Counter\nHOW: Press Add.\n```python\nimport os\n" + TALLY + "```",
                   "TITLE: Counter\nHOW: Press Add.\n```python\n" + TALLY + "```"]
        asked = []

        def write(system, prompt):
            if system == apps.PLAN_SYSTEM:
                return ""                                                  # (no plan: in one go)
            asked.append(prompt)
            return replies[len(asked) - 1]
        made = apps.make("make a tally counter app", write, lambda s, p: "SAFE")
        self.assertTrue(made.ok, made.steps)
        self.assertEqual(made.attempts, 2)
        self.assertIn("imports os", asked[1])                              # told why the first was refused
        self.assertEqual((made.title, made.review), ("Counter", "safe"))

    def test_the_failing_line_is_quoted_back(self):
        code = "def start(app):\n    app.label('x')\n    draw(app)\n\ndef draw(app):\n    ' '.join('a', 'b')\n"
        told = apps.with_lines(apps.test_run(code), code)
        self.assertIn("line 6 is:  ' '.join('a', 'b')", told)
        self.assertIn("line 3 is:  draw(app)", told)

    def test_the_checker_can_refuse(self):
        reply = "TITLE: Counter\nHOW: x\n```python\n" + TALLY + "```"
        made = apps.make("make a counter app", lambda s, p: reply,
                         lambda s, p: "UNSAFE: line 3 writes over its own data on purpose")
        self.assertFalse(made.ok)
        self.assertIn("safety check said no", made.problem)


class TestPanel(unittest.TestCase):
    def test_panel_draws_and_clicks(self):
        from PySide6.QtWidgets import QApplication, QLabel, QPushButton
        app = QApplication.instance() or QApplication([])
        from ui.panels.app_panel import AppPanel
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        old = apps.TOOLS_DIR
        apps.TOOLS_DIR = root
        self.addCleanup(lambda: setattr(apps, "TOOLS_DIR", old))
        tool = apps.save("Counter", "Press Add one.", TALLY)
        panel = AppPanel()
        panel.open(tool)

        def wait(cond, s=5):
            end = time.time() + s
            while time.time() < end:
                app.processEvents()
                time.sleep(0.02)
                if cond():
                    return True
            return False
        self.assertTrue(wait(lambda: panel.findChildren(QPushButton, "") and
                             any(b.text() == "Add one" for b in panel.findChildren(QPushButton))))
        add = next(b for b in panel.findChildren(QPushButton) if b.text() == "Add one")
        add.click()
        add.click()
        self.assertTrue(wait(lambda: any(l.text() == "Count: 2" for l in panel.findChildren(QLabel))))
        panel._toggle_install()
        self.assertTrue(apps.get(tool.slug).installed)
        panel.close_app()
        self.assertFalse(panel.has_app())


if __name__ == "__main__":
    unittest.main()


class TestBoard(unittest.TestCase):
    """app.board: Prometheus moves and draws the cursor; keys arrive with the cell."""

    CODE = '''
W, H = 4, 3

def draw(app):
    app.set("b", ["".join("X" if (x, y) in app.marks else "." for x in range(W)) for y in range(H)])

def start(app):
    app.marks = set()
    app.board("b", W, H)
    draw(app)

def on_event(app, name, values):
    if name == "space":
        app.marks.add((values["x"], values["y"]))
        app.marks.update(app.neighbours(values["x"], values["y"]))
    draw(app)
'''

    def test_passes_the_check_and_the_test(self):
        self.assertEqual(apps.check_code(self.CODE), [])
        self.assertEqual(apps.test_run(self.CODE), "")
        dead = self.CODE.replace("app.marks.add", "pass  # app.marks.add").replace(
            "        app.marks.update(app.neighbours(values[\"x\"], values[\"y\"]))\n", "")
        self.assertIn("the board starts finished", apps.test_run(dead))

    def test_cursor_keys_and_clicks_in_the_panel(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui.panels.app_panel import AppPanel, _Screen
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        old = apps.TOOLS_DIR
        apps.TOOLS_DIR = root
        self.addCleanup(lambda: setattr(apps, "TOOLS_DIR", old))
        panel = AppPanel()
        panel.open(apps.save("Marks", "", self.CODE))

        def wait(cond, s=5):
            end = time.time() + s
            while time.time() < end:
                app.processEvents()
                time.sleep(0.02)
                if cond():
                    return True
            return False
        self.assertTrue(wait(lambda: panel.findChildren(_Screen) and panel.findChildren(_Screen)[0].cell))
        screen = panel.findChildren(_Screen)[0]
        self.assertEqual(screen.cell, (2, 1))                       # starts in the middle
        self.assertEqual(len(screen.extraSelections()), 1)          # and is drawn
        screen.key.emit("left")
        self.assertTrue(wait(lambda: screen.cell == (1, 1)))
        screen.key.emit("space")
        self.assertTrue(wait(lambda: screen.toPlainText() == "XXX.\nXXX.\nXXX."))
        screen.clicked.emit(3, 0)
        self.assertTrue(wait(lambda: screen.cell == (3, 0)))
        panel.close_app()


class TestInstallOnlyWhenItWorks(unittest.TestCase):
    def test_an_error_while_running_blocks_install(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui.panels.app_panel import AppPanel
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        old = apps.TOOLS_DIR
        apps.TOOLS_DIR = root
        self.addCleanup(lambda: setattr(apps, "TOOLS_DIR", old))
        code = "def start(app):\n    app.button('go', 'Go')\ndef on_event(app, n, v):\n    1 / 0\n"
        panel = AppPanel()
        panel.open(apps.save("Broken", "", code))
        end = time.time() + 5
        while time.time() < end and not panel._widgets:
            app.processEvents()
            time.sleep(0.02)
        self.assertTrue(panel._install.isEnabled())
        panel._send("go")
        end = time.time() + 5
        while time.time() < end and panel._install.isEnabled():
            app.processEvents()
            time.sleep(0.02)
        self.assertFalse(panel._install.isEnabled())
        self.assertIn("ask for a fix", panel._install.toolTip())
        panel.close_app()


class TestInputs(unittest.TestCase):
    def test_reads_what_is_plugged_in(self):
        from core.app import hardware
        text = '''I: Bus=0011 Vendor=0001 Product=0001 Version=ab41
N: Name="AT Translated Set 2 keyboard"
H: Handlers=sysrq kbd event2 leds
B: EV=120013

I: Bus=0003 Vendor=046d Product=c52b Version=0111
N: Name="Logitech USB Receiver Mouse"
H: Handlers=mouse0 event5
B: EV=17

I: Bus=0019 Vendor=0000 Product=0001 Version=0000
N: Name="Power Button"
H: Handlers=kbd event0
B: EV=3
'''
        got = hardware.parse_linux_inputs(text)
        self.assertEqual((got.keyboard, got.mouse, got.touch, got.gamepad), (True, True, False, False))
        touch = hardware.parse_linux_inputs('N: Name="ELAN Touchscreen"\nH: Handlers=event7\nB: EV=b\n')
        self.assertEqual((touch.keyboard, touch.touch), (False, True))
        self.assertEqual(hardware.Inputs(keyboard=False, mouse=False, touch=True).words(), "a touch screen")
        self.assertIn("every action must be a button", apps.controls_line(touch))
        self.assertEqual(apps.controls_line(hardware.Inputs()), "")


class TestStaged(unittest.TestCase):
    """Big requests: plan → core → one feature at a time; a feature that won't go in is left out."""

    CORE = '''
def draw(app):
    app.set("b", ["".join("X" if (x, y) in app.marks else "." for x in range(3)) for y in range(3)])

def start(app):
    app.marks = set()
    app.board("b", 3, 3)
    draw(app)

def on_event(app, name, values):
    if name == "space":
        app.marks.add((values["x"], values["y"]))
    draw(app)
'''
    COUNTER = CORE.replace("    draw(app)\n'''", "").replace(
        "def start(app):\n    app.marks = set()", "def start(app):\n    app.marks = set()\n    app.label('', id='n')") \
        .replace("        app.marks.add((values[\"x\"], values[\"y\"]))",
                 "        app.marks.add((values[\"x\"], values[\"y\"]))\n    app.set('n', f'Marks: {len(app.marks)}')")

    def test_core_then_features(self):
        asked = ("make a marking game on a 3 by 3 board where space marks a cell, show how many are marked, "
                 "let R clear everything, and make the marks blink every second when the board is full")
        prompts = []

        def write(system, prompt):
            prompts.append(prompt)
            if system == apps.PLAN_SYSTEM:
                return "- a 3x3 board where space marks the cell\n- show how many are marked\n- blink when full"
            if "exactly as it is:\n- show how many" in prompt:
                return "TITLE: Marks\nHOW: Space marks.\n```python\n" + self.COUNTER + "```"
            if "exactly as it is:\n- blink" in prompt:
                return "TITLE: Marks\nHOW: x\n```python\ndef start(app):\n    1 / 0\n```"   # always broken
            return "TITLE: Marks\nHOW: Space marks.\n```python\n" + self.CORE + "```"
        made = apps.make(asked, write, lambda s, p: "SAFE", say=lambda s: None)
        self.assertTrue(made.ok, made.steps)
        self.assertEqual(len(made.plan), 3)
        self.assertIn("Build ONLY this first", prompts[1])
        self.assertIn("Marks: ", made.code)                       # the counter went in
        self.assertEqual(made.missing, ["blink when full"])       # the broken one was left out
        self.assertEqual(apps.test_run(made.code), "")            # and what's kept still works
        self.assertTrue(any("Adding: blink" in s for s in made.steps))

    def test_short_requests_go_in_one(self):
        made = apps.make("make a tally counter app",
                         lambda s, p: "TITLE: T\nHOW: x\n```python\n" + TALLY + "```", lambda s, p: "SAFE")
        self.assertTrue(made.ok)
        self.assertEqual(made.plan, [])


class TestFromTheOwnersTries(unittest.TestCase):
    """2026-12-11: a snake with no food, a complaint read as a library question, a
    minesweeper that opened finished, a board cut off at the bottom, no way back to a closed app."""

    def test_a_complaint_about_the_app_is_a_fix(self):
        last = {"slug": "snake-game", "title": "Snake Game"}
        self.assertTrue(apps.wants_change("Theres no apples or way to elongate the snake in the snake game", last))
        self.assertTrue(apps.wants_change("it doesn't move", last))
        self.assertTrue(apps.wants_change("the board is missing the score", last))
        self.assertFalse(apps.wants_change("what should I do if I can't find water?", last))
        self.assertFalse(apps.wants_change("Theres no apples in the snake game", {}))

    def test_a_short_request_gets_its_checklist(self):
        prompts, reviewed = [], []

        def write(system, prompt):
            if system == apps.PLAN_SYSTEM:
                return "- a counter on screen\n- Add one button raises it\n- Reset sets it to 0"
            prompts.append(prompt)
            return "TITLE: Counter\nHOW: Press Add.\n```python\n" + TALLY + "```"

        def check(system, prompt):
            reviewed.append(prompt)
            return "OK" if system == apps.LOGIC_SYSTEM else "SAFE"
        made = apps.make("make a counter app", write, check)
        self.assertTrue(made.ok, made.steps)
        self.assertIn("It must do ALL of these:\n- a counter on screen", prompts[0])
        self.assertIn("- Reset sets it to 0", reviewed[0])                 # the review reads it against the list

    def test_a_change_is_reviewed_against_what_they_said(self):
        reviewed = []

        def check(system, prompt):
            reviewed.append(prompt)
            return "OK" if system == apps.LOGIC_SYSTEM else "SAFE"
        made = apps.make("there's no reset button", lambda s, p: "TITLE: Counter\nHOW: x\n```python\n" + TALLY + "```",
                         check, earlier=TALLY)
        self.assertTrue(made.ok, made.steps)
        self.assertEqual(made.plan, ["there's no reset button"])
        self.assertIn("- there's no reset button", reviewed[0])

    def test_a_plan_that_is_code_is_no_plan(self):
        self.assertEqual(apps.plan("snake", lambda s, p: "```python\ndef start(app):\n    pass\n```"), [])

    FINISHED = TestBoard.CODE.replace("app.marks = set()", "app.marks = {(x, y) for x in range(W) for y in range(H)}")

    def test_a_board_that_opens_finished_fails(self):
        self.assertIn("the board starts finished", apps.test_run(self.FINISHED))
        won = TestBoard.CODE.replace("    draw(app)\n\ndef on_event",
                                     "    draw(app)\n    app.label('You win!')\n\ndef on_event")
        self.assertIn("'You win' as soon as it opens", apps.test_run(won))
        self.assertEqual(apps.test_run(TestBoard.CODE), "")

    def test_the_board_shows_every_row_in_the_themed_font(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QFontMetricsF
        app = QApplication.instance() or QApplication([])
        from ui import theme
        theme.apply(app, "terminal", 130)                                   # a bigger, styled font
        self.addCleanup(lambda: theme.apply(app, "dark", 100))
        from ui.panels.app_panel import _Screen
        s = _Screen(10, 10, board=True)
        s.show_lines(["1234567890"] * 10)
        s.show()
        app.processEvents()
        fm = QFontMetricsF(s.font())
        self.assertGreaterEqual(s.viewport().height(), fm.lineSpacing() * 10 + 2 * s.document().documentMargin() - 1)
        self.assertGreaterEqual(s.viewport().width(), fm.horizontalAdvance("M" * 10) + 2 * s.document().documentMargin() - 1)
        last = s.document().lastBlock()
        rect = s.blockBoundingGeometry(last).translated(s.contentOffset())
        self.assertLessEqual(rect.bottom(), s.viewport().height())          # the 10th row isn't cut
        s.close()

    def test_open_under_the_reply_brings_a_closed_app_back(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui.chat.chat_view import ChatView
        view = ChatView()
        got = []
        view.app_clicked.connect(got.append)
        n = view._place_sources({"role": "assistant", "app": {"slug": "snake-game", "title": "Snake Game"}}, 0)
        self.assertEqual(n, 1)
        from ui.chat.app_row import AppRow
        row = view.findChildren(AppRow)[0]
        self.assertEqual(row.button.text(), "Open Snake Game")
        row.button.click()
        self.assertEqual(got, ["snake-game"])
