"""The AI using the app's tools by itself (core/ai/tool_calls + LLMEngine.stream's tool loop)."""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.ai import tool_calls
from core.ai.app_tools import AppContext
from core.app.config import Config
from core.ai.llm import LLMEngine


class _Loc:
    def __init__(self, name, lat, lon):
        self.name, self.lat, self.lon, self.feature, self.elevation = name, lat, lon, "LK", 0


class _Map:
    def search_locations(self, name, limit=1, near=None):
        return [_Loc("Llyn Padarn", 53.13, -4.13)] if "padarn" in name.lower() else []

    def describe_result(self, loc, near=None):
        return f"{loc.name} — lake"

    def nearby_landmarks(self, lat, lon, km, limit):
        return [{"kind": "water", "name": "Afon Arddu", "what": "stream", "km": 0.6, "toward": "south-west"}]


def _ctx(d: Path):
    from core.you.journal import Journal
    from core.you.people import People
    from core.app.waypoints import Waypoints
    j = Journal(d / "j.sqlite")
    j.add("Found a spring below the crag.", day=3, place="Llanberis", when=datetime(2026, 12, 8, 10, 0))
    people = People(d / "people")
    people.add("Mary")
    people.set_field("Mary", "allergies", "penicillin")
    return AppContext(where=lambda: (53.105, -4.11), map_engine=_Map(), people=people, journal=j,
                      waypoints=Waypoints(d / "w.sqlite"), day=lambda: 5, place=lambda: "Llanberis",
                      now=lambda: datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc))


class TestTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.ctx = _ctx(self.d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reading_tools(self):
        run = lambda name, args=None: tool_calls.run(name, args or {}, self.ctx).text
        self.assertEqual(run("calculate", {"expression": "17.5 / 3 / 4"}), "17.5 / 3 / 4 = 1.4583333333")
        self.assertIn("km", run("convert_units", {"amount": 5, "from_unit": "miles", "to_unit": "km"}))
        walk = run("distance_to", {"place": "Llyn Padarn"})
        self.assertIn("min walking", walk)
        self.assertIn("Daylight left", walk)                       # walking answers carry the daylight
        self.assertIn("sunset 15:59", walk)
        self.assertIn("Afon Arddu", run("nearest_water"))
        self.assertIn("isn't on the map", run("find_place", {"name": "Atlantis"}))
        self.assertIn("spring below the crag", run("search_journal", {"query": "water"}))   # asked: no gate
        self.assertIn("penicillin", run("person_card", {"name": "mary"}))
        self.assertIn("No card for Bob", run("person_card", {"name": "Bob"}))
        self.assertIn("Frost", run("what_to_plant"))
        self.assertIn("lit", run("moon"))
        # JSON text arguments (some models), unknown tools and failures come back as words
        self.assertIn("= 4", tool_calls.run("calculate", '{"expression": "2+2"}', self.ctx).text)
        self.assertIn("no tool called", run("launch_rockets"))
        self.assertIn("switched off", tool_calls.run("run_python", {"code": "print(1)"}, self.ctx).text)

    def test_writing_tools_can_be_undone(self):
        o = tool_calls.run("note_on_person", {"name": "Tom", "field": "carrying capacity", "value": "25 kg"},
                           self.ctx)
        self.assertIsNotNone(o.write)
        self.assertIn("25 kg", self.ctx.people.get("Tom").to_text())
        o.write.undo()
        self.assertIsNone(self.ctx.people.get("Tom"))               # a card it made goes again
        o = tool_calls.run("add_journal_entry", {"text": "the stream is running clear"}, self.ctx)
        self.assertEqual(self.ctx.journal.count(), 2)
        o.write.undo()
        self.assertEqual(self.ctx.journal.count(), 1)
        o = tool_calls.run("save_waypoint", {"name": "camp"}, self.ctx)
        self.assertEqual([w.name for w in self.ctx.waypoints.all()], ["Camp"])
        self.assertIn("Not allowed", tool_calls.run("save_waypoint", {"name": "x"}, self.ctx,
                                                     allow_write=False).text)

    def test_specs(self):
        names = tool_calls.tool_names(tool_calls.specs(allow_write=False))
        self.assertIn("distance_to", names)
        self.assertNotIn("note_on_person", names)
        self.assertNotIn("run_python", names)
        self.assertIn("run_python", tool_calls.tool_names(tool_calls.specs(allow_python=True)))
        note = tool_calls.tools_note([{"name": "distance_to", "args": {"place": "Llyn Padarn"},
                                       "result": "3.1 km"}])
        self.assertIn("distance_to(place=Llyn Padarn) → 3.1 km", note)


class _Response:
    def __init__(self, lines, status=200, text=""):
        self.lines, self.status_code, self.text = lines, status, text

    def iter_lines(self):
        for line in self.lines:
            yield json.dumps(line).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _chunks(text, calls=None):
    out = [{"message": {"content": w}, "done": False} for w in text.split("|")]
    if calls:
        out.append({"message": {"content": "", "tool_calls": calls}, "done": False})
    out.append({"message": {"content": ""}, "done": True, "done_reason": "stop", "eval_count": 5})
    return out


class TestStreamLoop(unittest.TestCase):
    def setUp(self):
        self.llm = LLMEngine(Config())
        self.llm.base_url = "http://127.0.0.1:1"
        self.sent = []

    def _stream(self, responses, tools=True):
        def post(url, json=None, stream=False, timeout=0):
            self.sent.append(json)
            return responses.pop(0)
        tokens, done, ran = [], [], []

        def run_tools(calls):
            ran.append(calls)
            return [{"role": "tool", "tool_name": "distance_to", "content": "3.1 km, 37 min walking"}]
        with mock.patch("core.ai.llm.requests.post", side_effect=post):
            self.llm.stream([{"role": "user", "content": "how far?"}], "sys", tokens.append, done.append,
                            lambda e: done.append("ERROR " + e), model="qwen3:4b-instruct",
                            tools=[{"type": "function", "function": {"name": "distance_to"}}] if tools else None,
                            run_tools=run_tools)
        return "".join(tokens), done, ran

    def test_tool_round_then_answer(self):
        call = [{"function": {"name": "distance_to", "arguments": {"place": "Llyn Padarn"}}}]
        shown, done, ran = self._stream([
            _Response(_chunks("I'll| check| the map| for you.", call)),
            _Response(_chunks("It's| 3.1 km| — about| 37 minutes.")),
        ])
        self.assertEqual(ran, [call])
        self.assertEqual(shown, "It's 3.1 km — about 37 minutes.")     # the "I'll check…" was held back
        self.assertEqual(done, ["It's 3.1 km — about 37 minutes."])
        second = self.sent[1]["messages"]
        self.assertEqual(second[-2]["tool_calls"], call)
        self.assertEqual(second[-1]["role"], "tool")

    def test_no_tool_after_all_says_everything(self):
        shown, done, ran = self._stream([_Response(_chunks("I'll| walk you| through it.| First, find| dry wood."))])
        self.assertEqual(ran, [])
        self.assertEqual(done, ["I'll walk you through it. First, find dry wood."])
        self.assertEqual(shown, done[0])

    def test_stops_offering_tools_after_max_rounds(self):
        call = [{"function": {"name": "distance_to", "arguments": {}}}]
        responses = [_Response(_chunks("", call)) for _ in range(3)] + [_Response(_chunks("Done."))]
        shown, done, ran = self._stream(responses)
        self.assertEqual(len(ran), 3)
        self.assertNotIn("tools", self.sent[3])                       # the last ask must answer
        self.assertEqual(done, ["Done."])

    def test_model_without_tools(self):
        shown, done, ran = self._stream([
            _Response([], status=400, text='{"error":"registry.ollama.ai/x does not support tools"}'),
            _Response(_chunks("Paris.")),
        ])
        self.assertEqual(done, ["Paris."])
        self.assertNotIn("tools", self.sent[1])
        self.assertIn("qwen3:4b-instruct", self.llm._no_tools)


class TestToolRunnerThreads(unittest.TestCase):
    """The worker thread asks; the tool runs on the UI thread (the app's data lives there)."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_runs_on_the_ui_thread(self):
        from PySide6.QtCore import QThread
        from ui.workers import ToolRunner
        tmp = tempfile.TemporaryDirectory()
        ctx = _ctx(Path(tmp.name))
        seen = []

        def context():
            seen.append(QThread.currentThread() is self.app.thread())
            return ctx
        runner = ToolRunner(context)
        used = []
        runner.used.connect(lambda o: used.append(o.label))
        result = {}

        class Worker(QThread):
            def run(self):
                result["out"] = runner.run_from_thread(
                    [{"function": {"name": "calculate", "arguments": {"expression": "6*7"}}},
                     {"function": {"name": "person_card", "arguments": {"name": "Mary"}}}])
        w = Worker()
        w.start()
        deadline = time.time() + 10
        while w.isRunning() and time.time() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertFalse(w.isRunning())
        self.assertEqual(seen, [True, True])
        self.assertEqual([m["content"][:10] for m in result["out"]], ["6*7 = 42", "---\nname: "])
        self.assertEqual(used, ["Worked it out", "Read a card"])
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
