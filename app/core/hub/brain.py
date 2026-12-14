"""
The Hub's answering (owner's spec 2026-12-11, "Headless Prometheus (Hub & Spoke)"): one
message from the phone, answered the way the window answers it — no Qt.

  Step 1: the section and the chat the phone is in (the phone's chat id; a new one is
          made with that id, so the phone and the Hub talk about the same chat)
  Step 2: a plain command for the app ("how far is…", "log that…") — at once, no model
  Step 3: the Training Path, when the router picks it (deriving it), else …
  Step 4: the Knowledge Path: library → gates → librarian → the speaker, streamed
  Step 5: the reply saved in that chat (the Hub's own chats list shows it)

One answer at a time (`lock`): the Hub's window waits for it, and it waits for the window.
"""

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

# What the window doesn't do for a phone (they need the Hub's screen): said instead
NOT_FROM_PHONE = ("Writing apps and running code need the Hub's own screen — ask there. Here's what "
                  "the library says instead.")


@dataclass
class Answer:
    reply: str
    chat_id: str
    section: str
    path: str = "knowledge"                 # knowledge | training | tool | error
    sources: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    seconds: float = 0.0


class Brain:
    """
    The Hub's pipeline. Built from the same parts the window has; in the window they
    ARE the window's (so a phone chat shows up there), headless they're made here.
    """

    def __init__(self, config, memory, knowledge, llm, pipeline, context_mgr, tab_manager,
                 training_engine=None, app_context: Callable = None, after: Callable = None):
        self.config, self.memory, self.knowledge, self.llm = config, memory, knowledge, llm
        self.pipeline, self.context_mgr, self.tabs = pipeline, context_mgr, tab_manager
        self.training = training_engine
        self.app_context = app_context or (lambda: None)
        self.after = after or (lambda answer: None)    # the window: show it; headless: nothing
        self.lock = threading.RLock()
        self._busy = False
        # Set by the window (ui/hub_link.py); headless they stay as they are:
        self.call = lambda fn: fn()          # run fn where the chats live (the window's thread)
        self.idle = lambda: True             # the window isn't answering something itself
        self.watch = None                    # .question(section, chat_id, text) .token(t) .note(t) .done(answer)

    def busy(self) -> bool:
        return self._busy

    @classmethod
    def headless(cls, config, say=print):
        """Everything made here, the way tools/bench.py does — for `main.py --headless`."""
        from core.ai import ollama_local
        from core.ai.context_manager import ContextManager
        from core.ai.llm import LLMEngine
        from core.answers.pipeline import QueryPipeline
        from core.library.rag import KnowledgeBase
        from core.training import DerivationEngine, TrainingGraph
        from core.you.memory import Memory
        from core.you.tabs import TabManager
        say("Starting the models…")
        try:
            ollama_local.start(wait=20)
        except Exception as e:
            say(f"  (couldn't start our own Ollama: {e})")
        llm = LLMEngine(config)
        if not llm.is_available():
            say(f"  Ollama isn't answering yet: {getattr(llm, 'last_error', '')} — answers will fail until it is")
        else:
            try:
                llm.warm_up()
            except Exception:
                pass
        say("Loading the library…")
        kb = KnowledgeBase()
        try:
            kb.initialize_vector_db(status_callback=lambda m: say("  " + m))
            kb.ensure_index(status_callback=lambda m: say("  " + m))
        except Exception as e:
            say(f"  (library: {e})")
        memory = Memory()
        map_engine = None
        try:
            from core.app.map_engine import MapEngine
            map_engine = MapEngine()
        except Exception:
            pass
        pipeline = QueryPipeline(memory, kb, llm, map_engine)
        tabs = TabManager()
        engine = DerivationEngine(TrainingGraph(), kb, llm)

        def context():
            from core.ai.app_tools import AppContext
            from core.app.waypoints import Waypoints
            from core.you.journal import Journal
            from core.you.people import People
            u = memory.data["user"]
            point = u.get("location_point")
            where = (lambda: (float(point[0]), float(point[1]))) if point and len(point) == 2 else (lambda: None)
            return AppContext(where=where, map_engine=map_engine, people=People(), journal=Journal(),
                              waypoints=Waypoints(), day=lambda: u.get("day_count", 0),
                              place=lambda: u.get("location_estimate") or "")
        return cls(config, memory, kb, llm, pipeline, ContextManager(llm), tabs, engine, context)

    # ── Step 1 ───────────────────────────────────────────────────────────────

    def sections(self) -> List[Dict]:
        """The chat sections the phone can pick (id, name, icon)."""
        hidden = {"wikipedia", "review", "messages"}
        return [{"id": t.id, "name": t.name, "icon": getattr(t, "icon", "")}
                for t in self.tabs.tabs if t.id not in hidden]

    def _chat(self, section: str, chat_id: str):
        """
        The phone's chat in that section → (the Tab to answer with, the section's Tab).
        The chat the Hub has open is answered in place (so its screen follows along);
        any other is worked on as a copy and put back afterwards — the Hub's screen never
        jumps to another chat under someone using it.
        """
        import copy
        from datetime import datetime
        from core.you.tabs import _new_chat_id
        tab = self.tabs.get_tab(section) or self.tabs.get_tab("prometheus")
        if chat_id and chat_id == tab.chat_id:
            return tab, tab
        record = next((c for c in tab.chats if c.get("id") == chat_id), None) if chat_id else None
        work = copy.copy(tab)
        work.chats = []
        work._load_record(copy.deepcopy(record) if record else {})
        if record is None:
            work.chat_id = chat_id or _new_chat_id()
            work.chat_created = datetime.now().isoformat()
        return work, tab

    @staticmethod
    def _put_back(work, tab):
        """A copy's chat goes back into the section's list (newest last, as saved)."""
        if work is tab:
            return
        record = work._current_as_record()
        tab.chats = [c for c in tab.chats if c.get("id") != record["id"]] + [record]

    # ── Steps 2–5 ────────────────────────────────────────────────────────────

    def answer(self, message: str, section: str = "prometheus", chat_id: str = "",
               on_token: Callable[[str], None] = None, on_note: Callable[[str], None] = None) -> Answer:
        on_token = on_token or (lambda t: None)
        on_note = on_note or (lambda t: None)
        started = time.time()
        with self.lock:
            self._busy = True
            try:
                return self._answer_locked(message, section, chat_id, on_token, on_note, started)
            finally:
                self._busy = False

    def _answer_locked(self, message, section, chat_id, on_token, on_note, started) -> Answer:
        # Step 1a: the Hub's own window answering something? Wait for it (one at a time)
        waited, told = time.time(), False
        while not self.idle() and time.time() - waited < 300:
            if not told:
                on_note("Waiting for the Hub to finish what it's doing")
                told = True
            time.sleep(0.3)
        # Step 1b: the chat, and the question in it (where the chats live: the window's thread)
        work, tab = self.call(lambda: self._chat(section, chat_id))

        def ask():
            work.add_message("user", message)
            work.history[-1]["from"] = "phone"
        self.call(ask)
        watch = self.watch
        if watch:
            watch.question(work.id, work.chat_id, message)

        def token(t):
            on_token(t)
            if watch:
                watch.token(t)

        def note(t):
            on_note(t)
            if watch:
                watch.note(t)
        try:
            answer = self._answer(work, message, token, note)
        except Exception as e:
            answer = Answer(f"Something went wrong preparing the answer: {e}", work.chat_id, work.id, "error")
            token(answer.reply)
        answer.chat_id, answer.section = work.chat_id, work.id
        answer.seconds = round(time.time() - started, 2)

        # Step 5: the reply into the chat, the chat back in its section, saved
        def keep():
            work.add_message("assistant", answer.reply)
            work.history[-1]["from"] = "phone"
            if answer.sources:
                work.history[-1]["sources"] = answer.sources
            self._put_back(work, tab)
            try:
                self.tabs.save()
            except Exception:
                pass
        self.call(keep)
        if watch:
            watch.done(answer)
        try:
            self.after(answer)
        except Exception:
            pass
        return answer

    def _answer(self, tab, message: str, on_token, on_note) -> Answer:
        from core.answers.tracer import tracer
        trace = tracer.start(message, tab.id)
        plan = self.pipeline.route(message, tab.id, trace, tab=tab)
        # Step 2: a plain command for the app
        if not plan.is_crisis:
            try:
                from core.ai import app_tools
                done = app_tools.handle(message, self.app_context())
            except Exception:
                done = None
            if done is not None:
                on_token(done.reply)
                return Answer(done.reply, tab.chat_id, tab.id, "tool")
        notes = []
        # Step 3: the Training Path
        if getattr(plan, "use_training_path", False) and self.training is not None:
            from core.answers.pipeline import QueryPipeline
            result = self.training.run(message, tab.id, progress=on_note)
            if QueryPipeline.training_should_show(result):
                text = result.get("text", "")
                on_token(text)
                return Answer(text, tab.chat_id, tab.id, "training")
            note = self.pipeline.training_fallback_note(result)
            if note:
                notes.append(note)
                on_note(note)
        # Step 4: the Knowledge Path (as tools/bench.py and the window do it)
        from core.answers.pipeline import with_turn_context
        prepared = self.pipeline.prepare_knowledge(tab, message, plan, trace, progress=on_note)
        if prepared.clarify_text:
            on_token(prepared.clarify_text)
            return Answer(prepared.clarify_text, tab.chat_id, tab.id, "knowledge",
                          list(prepared.sources or []), notes)
        reserve = len(prepared.system_prompt or "") + len(prepared.turn_context or "")
        room = self.llm.reply_room(prepared.intent, self.llm.config.model_for_tab(tab.id))
        history = self.context_mgr.messages_for(tab, reserve, room)
        recall = self.context_mgr.recall(tab, prepared.topic or message)
        turn_context = prepared.turn_context
        if recall:
            turn_context = (turn_context + "\n\n" + recall).strip()
            history = self.context_mgr.messages_for(tab, reserve + len(recall), room)
        out, final, errors = [], [], []

        def token(t):
            out.append(t)
            on_token(t)
        self.llm.stream(with_turn_context(history, turn_context), prepared.system_prompt, token,
                        final.append, errors.append, tab_id=tab.id, intent=prepared.intent)
        if not out:
            reply = "I couldn't answer: " + ("; ".join(errors) or "the model said nothing")
            on_token(reply)
            return Answer(reply, tab.chat_id, tab.id, "error", [], notes)
        reply = final[0] if final and final[0] else "".join(out)
        from core.ai.llm_bounds import drop_stock_ending
        from core.ai.reply_format import tame_caps
        reply = drop_stock_ending(tame_caps(reply))   # as on the laptop: no "What do you think?", no all-caps
        return Answer(reply, tab.chat_id, tab.id, "knowledge", list(prepared.sources or []), notes)
