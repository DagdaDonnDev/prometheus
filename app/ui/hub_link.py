"""
The window's side of Phone and Hub (core/hub) — the laptop: HubHost runs the server,
answers the phone with the window's own pipeline and chats (so a phone conversation shows
up here too) and hears the walkie-talkie. (The phone's side is core/hub/client.py.)

Everything from another thread comes back through Qt signals (never touch widgets there).
"""

from PySide6.QtCore import QObject, QTimer, Qt, Signal


class _OnUiThread(QObject):
    """Run a function on the window's thread and wait for its result (the Brain's chats)."""
    run = Signal(object)

    def __init__(self):
        super().__init__()
        self.run.connect(self._do, Qt.BlockingQueuedConnection)
        self._result = None

    def _do(self, box):
        try:
            box["result"] = box["fn"]()
        except Exception as e:                  # handed back to the caller's thread
            box["error"] = e

    def call(self, fn):
        from PySide6.QtCore import QThread as _T
        if _T.currentThread() is self.thread():
            return fn()
        box = {"fn": fn}
        self.run.emit(box)
        if "error" in box:
            raise box["error"]
        return box.get("result")


class _Watch(QObject):
    """The Brain's progress, as signals (the window shows the phone's question live)."""
    asked = Signal(str, str, str)               # section, chat id, text
    tokened = Signal(str)
    noted = Signal(str)
    finished = Signal(object)

    # (the Brain calls these from its own thread; the signals cross to the window's)
    def question(self, section, chat_id, text):
        self.asked.emit(section, chat_id, text)

    def token(self, t):
        self.tokened.emit(t)

    def note(self, t):
        self.noted.emit(t)

    def done(self, answer):
        self.finished.emit(answer)


class HubHost(QObject):
    """This computer as the Hub (Settings › Phone and Hub › Let a phone use this computer)."""
    message = Signal(dict)                      # a walkie-talkie message from the phone
    presence = Signal(bool, str)                # the phone came / went (address)
    typing = Signal(str)                        # the phone's person is typing (their name)
    asked = Signal(str, str, str)               # section, chat id, the phone's question
    token = Signal(str)
    note = Signal(str)
    answered = Signal(object)                   # core.hub.brain.Answer

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.server = None
        self.state = None
        self._ui = _OnUiThread()
        self._gone = QTimer(self)
        self._gone.setInterval(5000)
        self._gone.timeout.connect(lambda: self.state and self.state.check_gone())

    @property
    def running(self) -> bool:
        return bool(self.server and self.server.running)

    @property
    def phone_here(self) -> bool:
        return bool(self.state and self.state.connected)

    def start(self, config) -> str:
        """Start (or restart) the server. Returns "" or why it didn't start."""
        from core.hub.brain import Brain
        from core.hub.server import HubServer, HubState, new_token
        self.stop()
        if not config.hub_token:
            config.hub_token = new_token()
            config.save()
        w = self.window
        brain = None
        if config.hub_ai:
            brain = Brain(config, w.memory, w.knowledge, w.llm, w.pipeline, w.context_mgr, w.tab_manager,
                          getattr(w, "training_engine", None), app_context=w._app_context)
            brain.call = self._ui.call
            brain.idle = lambda: not getattr(w, "_generating", False)
            watch = _Watch()
            watch.asked.connect(self.asked)
            watch.tokened.connect(self.token)
            watch.noted.connect(self.note)
            watch.finished.connect(self.answered)
            brain.watch = watch
            self._watch = watch
        self.state = HubState(config.hub_token, brain, ai=config.hub_ai,
                              name=config.assistant_name or "Prometheus")
        # (from the server's thread → signals → the window's thread)
        self.state.on_message = lambda m: self.message.emit(dict(m))
        self.state.on_presence = lambda on, who: self.presence.emit(bool(on), str(who))
        self.state.on_typing = lambda name: self.typing.emit(str(name))
        self.server = HubServer(self.state, "0.0.0.0", int(config.hub_port or 8080))
        if not self.server.start():
            why = self.server.error or "it didn't start"
            self.server = None
            return why
        self._gone.start()
        return ""

    def stop(self):
        self._gone.stop()
        if self.server is not None:
            self.server.stop()
        self.server = None

    def busy(self) -> bool:
        brain = self.state.brain if self.state else None
        return bool(brain and brain.busy())

    def i_am_typing(self, name: str = ""):
        """The person on the laptop pressed a key (the phone shows the spinner)."""
        if self.state is not None:
            import time
            self.state.hub_name = name or "hub"
            self.state.hub_typing_at = time.time()

    def send(self, text: str, name: str = "") -> dict:
        """Walkie-talkie from the laptop to the phone."""
        self.state.hub_typing_at = 0.0             # sent: not typing any more
        item = self.state.walkie.add("hub", text, name)
        self.state.log.add("message", sender="hub", name=item["name"], text=item["text"])
        return item

    def messages(self):
        return self.state.walkie.after(0) if self.state else []
