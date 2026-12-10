"""
Background worker threads.
Keeps UI responsive during LLM generation and initialization.
"""

from PySide6.QtCore import QObject, Qt, QThread, Signal

from core.ai.llm import LLMEngine
from core.library.rag import KnowledgeBase
from core.voice.stt import STTEngine
from core.app.config import Config
from core.answers.pipeline import QueryPipeline


class LLMWorker(QThread):
    """Runs LLM generation in background thread, emits tokens as they arrive."""
    token_received = Signal(str)
    response_done  = Signal(str)
    error_occurred = Signal(str)
    thinking       = Signal()          # the speaker is reasoning first (think_hard)

    def __init__(self, llm: LLMEngine, messages: list,
                 system_prompt: str, tab_id: str = "", intent: str = "",
                 tools: list = None, tool_runner=None):
        super().__init__()
        self.llm           = llm
        self.messages      = messages
        self.system_prompt = system_prompt
        self.tab_id        = tab_id
        self.intent        = intent
        self.tools         = tools              # core/ai/tool_calls.specs(), or None
        self.tool_runner   = tool_runner        # ToolRunner (lives on the UI thread)

    def run(self):
        self.llm.stream(
            messages=self.messages,
            system_prompt=self.system_prompt,
            on_token=self.token_received.emit,
            on_done=self.response_done.emit,
            on_error=self.error_occurred.emit,
            tab_id=self.tab_id,
            intent=self.intent,
            on_thinking=self.thinking.emit,
            tools=self.tools,
            run_tools=self.tool_runner.run_from_thread if self.tool_runner is not None else None,
        )


class ToolRunner(QObject):
    """
    Runs the tools the speaker asks for (core/ai/tool_calls) for LLMWorker.
    The app's data (map, people cards, journal, waypoints) belongs to the UI
    thread, so each call is handed over and the worker waits for it; a Python
    program runs on the worker's own thread instead (it can take seconds).
    used(outcome) fires on the UI thread for each tool run (the chat says so;
    a saved thing gets Undo).
    """
    used = Signal(object)              # tool_calls.Outcome
    _ask = Signal(object)

    def __init__(self, context, allow_write: bool = True, allow_python: bool = False, parent=None):
        super().__init__(parent)
        self._context = context        # () -> app_tools.AppContext
        self.allow_write, self.allow_python = allow_write, allow_python
        self.outcomes = []
        self._ask.connect(self._run_here, Qt.BlockingQueuedConnection)

    def run_from_thread(self, calls: list) -> list:
        """[tool call] → the "tool" messages to hand back to the model, in order."""
        out = []
        for call in calls:
            fn = (call or {}).get("function", {}) or {}
            box = {"name": fn.get("name", ""), "args": fn.get("arguments", {}), "outcome": None}
            if box["name"] == "run_python" or QThread.currentThread() is self.thread():
                self._run(box)
            else:
                self._ask.emit(box)           # runs on the UI thread; this one waits
            o = box["outcome"]
            out.append({"role": "tool", "tool_name": box["name"], "content": o.text if o else "No result."})
        return out

    def _run_here(self, box):
        self._run(box)

    def _run(self, box):
        from core.ai import tool_calls
        box["outcome"] = tool_calls.run(box["name"], box["args"], self._context(),
                                        self.allow_write, self.allow_python)
        box["outcome"].name = box["name"]
        box["outcome"].args = box["args"] if isinstance(box["args"], dict) else {}
        self.outcomes.append(box["outcome"])
        self.used.emit(box["outcome"])        # (from the worker thread it's queued to the UI)


class PrepareWorker(QThread):
    """
    Everything before the speaker talks (core/pipeline.prepare_knowledge),
    off the UI thread: with two models it asks the speaker for a library
    request and the librarian for the facts — each a short model call.
    """
    prepared = Signal(object)      # PreparedAnswer
    progress = Signal(str)
    failed   = Signal(str)

    def __init__(self, pipeline, tab, user_input, routing_plan, trace):
        super().__init__()
        self.args = (pipeline, tab, user_input, routing_plan, trace)

    def run(self):
        pipeline, tab, user_input, routing_plan, trace = self.args
        try:
            result = pipeline.prepare_knowledge(tab, user_input, routing_plan, trace,
                                                progress=self.progress.emit)
        except Exception as e:
            self.failed.emit(str(e))
            return
        self.prepared.emit(result)


class TrainingWorker(QThread):
    """
    Runs the Training Path (first-principles derivation) off the UI thread.
    The derivation call can take up to 90 seconds on slow hardware —
    doing it on the Qt main thread froze the app (the v22 fix).

    Signals:
      derivation_done(dict)     DERIVED or NEEDS_DATA — show it
      fallback_requested(dict)  use the Knowledge Path instead (result has the reason)
      derivation_error(str)     engine or Ollama failed — also falls back
      progress(str)             "Researching <topic>" as each step starts
    """
    progress           = Signal(str)
    derivation_done    = Signal(dict)
    fallback_requested = Signal(dict)
    derivation_error   = Signal(str)

    def __init__(self, engine, query: str, tab_id: str):
        super().__init__()
        self.engine = engine
        self.query  = query
        self.tab_id = tab_id

    def run(self):
        try:
            result = self.engine.run(self.query, self.tab_id, progress=self.progress.emit)
        except Exception as e:
            self.derivation_error.emit(str(e))
            return

        if QueryPipeline.training_should_show(result):
            self.derivation_done.emit(result)
        else:
            self.fallback_requested.emit(result)


class OllamaCheckWorker(QThread):
    """
    Checks Ollama off the UI thread (each try can wait several seconds).
    Emits a dict: {"reachable": bool, "error": str, "missing": [model, …]}
    """
    checked = Signal(dict)

    def __init__(self, llm: LLMEngine):
        super().__init__()
        self.llm = llm

    def run(self):
        # Step 1: if the model lives in prometheus/models, start our own Ollama
        # for it (port 11435) and give it a few seconds to come up
        from core.ai import ollama_local
        ollama_local.start(wait=8)
        # Step 2: find whichever Ollama answers
        reachable = self.llm.is_available()
        self.checked.emit({
            "reachable": reachable,
            "error": getattr(self.llm, "last_error", ""),
            "missing": self.llm.missing_models() if reachable else [],
        })


class InitWorker(QThread):
    """Initializes heavy components (RAG, STT) in background."""
    status_update = Signal(str)
    finished = Signal()

    def __init__(self, knowledge: KnowledgeBase, stt: STTEngine, config: Config):
        super().__init__()
        self.knowledge = knowledge
        self.stt = stt
        self.config = config

    def run(self):
        # List Wikipedia's article titles now, in the background, so the first
        # chat message doesn't pay for it (can take seconds with ~200k files)
        try:
            from core.library import wiki_lookup
            n = wiki_lookup.article_count()
            if n:
                self.status_update.emit(f"Wikipedia: {n:,} articles ready")
        except Exception:
            pass

        # Initialize knowledge base
        self.knowledge.initialize_vector_db(
            status_callback=self.status_update.emit
        )
        # Word search over the whole library (built once, rebuilt when the
        # library changes)
        try:
            self.knowledge.ensure_index(status_callback=self.status_update.emit)
            # (personal documents' search, so the first question doesn't wait for it)
            self.knowledge.warm_personal()
        except Exception:
            pass
        # Their Obsidian notes, read and split into words once now — the first
        # Library search or answer that reads notes doesn't pay for it
        try:
            from core.library import obsidian
            obsidian._own_notes()
        except Exception:
            pass

        # Initialize STT if enabled
        if self.config.stt_enabled:
            self.stt.initialize(
                status_callback=self.status_update.emit
            )

        self.finished.emit()


class CodeWriter(QThread):
    """
    The sandbox, step 1: the speaker writes a short program for the question
    (core/sandbox.CODE_SYSTEM). error = the last run's error → it writes a fix.
    Emits written(reasoning, code); code "" when the reply had no program.
    """
    written = Signal(str, str)
    failed = Signal(str)

    def __init__(self, llm: LLMEngine, question: str, earlier: str = "", tab_id: str = "",
                 error: str = "", last_code: str = ""):
        super().__init__()
        self.llm, self.question, self.earlier, self.tab_id = llm, question, earlier, tab_id
        self.error, self.last_code = error, last_code
        # The style (core/code_styles): asked for in the message, else Settings
        from core import code_styles
        asked = code_styles.from_message(question)
        self.style_asked = asked is not None
        self.style_used = asked or getattr(llm.config, "code_style", "procedural") or "procedural"
        self.style_problems = []

    def run(self):
        from core import sandbox
        prompt = ""
        if self.earlier:
            prompt += f"Earlier in the chat:\n{self.earlier}\n\n"
        # What it learned in Study mode about this kind of problem (rules of
        # thumb, mistakes to avoid, an example) — "" when nothing fits
        try:
            from core.library.study import notes_for
            learned = notes_for(self.question)
        except Exception:
            learned = ""
        if learned:
            prompt += f"From your study notes (follow these):\n{learned}\n\n"
        prompt += f"Their question: {self.question}"
        if self.error:
            prompt += (f"\n\nYour last program:\n```python\n{self.last_code}\n```\n\n"
                       + sandbox.FIX_NOTE.format(error=self.error))
        from core import code_styles
        from core.ai.llm import strip_thinking
        system = sandbox.code_system(self.style_used)
        try:
            reply = self.llm.complete(system, prompt, tab_id=self.tab_id, temperature=0.1, max_tokens=900)
        except Exception as e:
            self.failed.emit(str(e))
            return
        reasoning, code = sandbox.parse_reply(strip_thinking(reply or ""))
        # Not in the style (read from the code itself)? One go at rewriting it;
        # the version with fewer slips is kept
        problems = code_styles.check(code, self.style_used) if code else []
        if problems:
            note = code_styles.FIX_NOTE.format(name=code_styles.get(self.style_used).name,
                                               problems="; ".join(problems))
            try:
                again = self.llm.complete(system, f"{prompt}\n\nYour program:\n```python\n{code}\n```\n\n{note}",
                                          tab_id=self.tab_id, temperature=0.1, max_tokens=900)
                why2, code2 = sandbox.parse_reply(strip_thinking(again or ""))
                left = code_styles.check(code2, self.style_used) if code2 else problems
                if code2 and len(left) < len(problems):
                    reasoning, code, problems = why2 or reasoning, code2, left
            except Exception:
                pass
        self.style_problems = problems
        self.written.emit(reasoning, code)


class SandboxWorker(QThread):
    """The sandbox, step 2: run the code (core/sandbox.run) off the UI thread."""
    done = Signal(object)

    def __init__(self, code: str, inputs=None):
        super().__init__()
        self.code, self.inputs = code, inputs or {}

    def run(self):
        from core import sandbox
        try:
            result = sandbox.run(self.code, self.inputs)
        except Exception as e:
            result = sandbox.Result(False, error=str(e), kind="error")
        self.done.emit(result)

