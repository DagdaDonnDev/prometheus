"""
The phone app's link to the Hub (the laptop running Prometheus), for the QML
screens in phone/qml/. Qt Core only — no widgets — so it runs on Android.

What the phone shows:
  Chat     — questions to the Hub's AI; the answer arrives piece by piece. The
             chat lives on the Hub too (it shows up there), so the phone keeps
             the Hub's chat id per section and carries on the same chat.
  Walkie   — texting the person at the laptop, AI off: "[name]> text" lines,
             a turning | / - \\ while they type, their messages typed out.
  Settings — the Hub's address, port and token, your name, the theme.

Step 1: settings and chats are read from the phone's own folder
Step 2: every POLL_MS a background thread asks the Hub how it is and for new
        walkie-talkie messages → the status line ("Connected to Hub (ip)" or
        "Hub offline. Working locally.")
Step 3: questions and messages go out on their own threads; whatever comes
        back is handed to the UI thread through signals
Offline, only sums are worked out on the phone (core/app/calc).
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from core.hub import spinners
from core.hub.client import HubClient, HubError

POLL_MS = 3000             # how often the Hub is asked for news
CHAR_MS = 28               # the walkie-talkie's typewriter: a letter every 28 ms…
TYPE_MAX_MS = 2500         # …but never longer than this for one message
TYPING_FOR = 4.0           # their spinner stays this long after the last "typing" news
KEEP_MESSAGES = 200        # per section, on the phone
HERE = Path(__file__).resolve().parent

SECTIONS = [{"id": "prometheus", "name": "Companion"}, {"id": "survival", "name": "Survival"},
            {"id": "medical", "name": "Medical"}, {"id": "farming", "name": "Farming"},
            {"id": "build", "name": "Build"}, {"id": "navigation", "name": "Navigation"}]


def data_dir() -> Path:
    """The app's own folder: Android's private one, else a folder in your home."""
    base = os.environ.get("ANDROID_PRIVATE") or os.environ.get("PROMETHEUS_PHONE_DATA") or \
        str(Path.home() / ".prometheus_phone")
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_themes() -> dict:
    """{theme: {colour name: "#rrggbb"}} — written from ui/theme.py by tools/build_apk.py."""
    try:
        return json.loads((HERE / "themes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"dark": {"bg": "#11131a", "surface": "#161922", "card": "#1d212c", "raised": "#262b39",
                         "line": "#2b3040", "text": "#eceef3", "text_muted": "#aab0bd",
                         "accent": "#f0a500", "on_accent": "#10121a", "confirm": "#4cb36a",
                         "danger": "#f0565b", "label": "Dark"}}


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data):
    """Saved whole or not at all (.saving, then swapped in); a missing folder is made."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".saving")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        print(f"[Prometheus] couldn't save {path.name}: {e}", file=sys.stderr)


class PhoneBridge(QObject):
    changed = Signal()                     # settings, status, sections…
    chatChanged = Signal()                 # the open section's messages
    walkieChanged = Signal()               # the walkie-talkie log or its spinner
    # from the background threads (Qt hands these to the UI thread)
    _polled = Signal(object)
    _token = Signal(str, str)              # section, piece
    _answered = Signal(str, object)        # section, done event (or {"error": words})
    _sent = Signal(object)

    def __init__(self, folder: Path = None, parent=None):
        super().__init__(parent)
        # Step 1: what this phone remembers
        self._dir = Path(folder) if folder else data_dir()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._settings = _read(self._dir / "settings.json", {})
        self._chats = _read(self._dir / "chats.json", {})
        self._themes = load_themes()
        self._section = self._settings.get("section", "prometheus")
        self._connected, self._status, self._hub_name, self._ai = False, "Hub not set up yet.", "", True
        self._sections = list(SECTIONS)
        self._busy = False
        self._stop = threading.Event()
        self._walkie_lines = []            # finished "[name]> text" lines
        self._outbox = list(self._settings.get("outbox", []))   # typed while the Hub was away
        self._walkie_after = int(self._settings.get("walkie_after", 0))
        self._pending = []                 # (prefix, text) waiting to be typed out
        self._typing_line, self._typing_left = "", ""
        self._their_typing_at, self._their_name = 0.0, ""
        self._spin_i = 0
        self._last_typing_sent = 0.0
        self._polled.connect(self._on_polled)
        self._token.connect(self._on_token)
        self._answered.connect(self._on_answered)
        self._sent.connect(self._on_sent)
        self._type_timer = QTimer(self)
        self._type_timer.timeout.connect(self._type_tick)
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(spinners.STEP_MS)
        self._spin_timer.timeout.connect(self._spin_tick)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_MS)
        self._poll_timer.timeout.connect(self.check)
        self._polling = False
        self._remember_icon()

    # ── Settings ────────────────────────────────────────────────────────────

    def _client(self, timeout: float = 4.0):
        host = (self._settings.get("host") or "").strip()
        if not host:
            return None
        return HubClient(host, int(self._settings.get("port") or 8080), self._settings.get("token", ""),
                         timeout=timeout)

    def _get(self, key, default=""):
        return self._settings.get(key, default)

    host = Property(str, lambda self: self._get("host"), notify=changed)
    port = Property(int, lambda self: int(self._get("port", 8080) or 8080), notify=changed)
    token = Property(str, lambda self: self._get("token"), notify=changed)
    name = Property(str, lambda self: self._get("name", "phone") or "phone", notify=changed)
    theme = Property(str, lambda self: self._get("theme", "dark"), notify=changed)

    @Slot(str, int, str, str)
    def save(self, host: str, port: int, token: str, name: str):
        """Settings › Save: kept on the phone, then the Hub is asked straight away."""
        self._settings.update(host=host.strip(), port=int(port or 8080), token=token.strip(),
                              name=(name.strip() or "phone").lower())
        self._save_settings()
        self.changed.emit()
        self.check()

    @Slot(str)
    def setTheme(self, key: str):
        if key in self._themes:
            self._settings["theme"] = key
            self._save_settings()
            self._remember_icon()
            self.changed.emit()

    def _save_settings(self):
        self._settings["walkie_after"] = self._walkie_after
        self._settings["outbox"] = self._outbox
        self._settings["section"] = self._section
        _write(self._dir / "settings.json", self._settings)

    def _remember_icon(self):
        """Android: the launcher icon to switch to as the app goes to the background —
        the theme's own (packaging/android/theme_icons/<theme>/) or the icon as drawn.
        packaging/android/p4a_hook.py reads launcher_icon.txt."""
        private = os.environ.get("ANDROID_PRIVATE")
        if private:
            key = self._get("theme", "dark")
            own = bool(self._themes.get(key, {}).get("icon"))
            try:
                Path(private, "launcher_icon.txt").write_text(key if own else "default", encoding="utf-8")
            except OSError:
                pass

    def _colors(self):
        return self._themes.get(self._get("theme", "dark")) or next(iter(self._themes.values()))

    colors = Property("QVariantMap", _colors, notify=changed)
    themeKeys = Property("QVariantList", lambda self: list(self._themes), notify=changed)
    themeLabels = Property("QVariantList",
                           lambda self: [t.get("label", k) for k, t in self._themes.items()], notify=changed)

    # ── Step 2: how the Hub is ──────────────────────────────────────────────

    connected = Property(bool, lambda self: self._connected, notify=changed)
    status = Property(str, lambda self: self._status, notify=changed)
    aiOn = Property(bool, lambda self: self._ai, notify=changed)
    busy = Property(bool, lambda self: self._busy, notify=changed)

    @Slot()
    def start(self):
        """Begin asking the Hub for news (after the screens are up)."""
        self._poll_timer.start()
        self.check()

    @Slot()
    def check(self):
        if self._polling:
            self._again = True                   # settings changed mid-check: ask again after it
            return
        client = self._client()
        if client is None:
            self._set_status(False, "Hub not set up yet — Settings.")
            return
        self._polling = True
        after = self._walkie_after

        def work():
            news = {"address": client.address}
            try:
                news["status"] = client.status()
                news["walkie"] = client.messages(after)
            except HubError as e:
                news["error"], news["kind"] = e.words, e.kind
            except Exception as e:                 # never let the poll thread die
                news["error"], news["kind"] = str(e), "error"
            try:
                self._polled.emit(news)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name="hub-poll").start()

    def _on_polled(self, news: dict):
        self._polling = False
        if getattr(self, "_again", False):       # this answer is for the old settings
            self._again = False
            self.check()
            return
        if "error" in news:
            words = ("Hub offline. Working locally." if news.get("kind") == "offline" else news["error"])
            self._set_status(False, words)
            return
        st = news["status"]
        self._hub_name, self._ai = st.get("name", ""), bool(st.get("ai", True))
        if st.get("sections"):
            self._sections = [{"id": s.get("id"), "name": s.get("name", s.get("id"))}
                              for s in st["sections"] if s.get("id")] or self._sections
        self._set_status(True, f"Connected to Hub ({news['address']})" +
                         ("" if self._ai else " — AI off, walkie-talkie only"))
        walkie = news.get("walkie") or {}
        for item in walkie.get("messages", []):
            self._walkie_after = max(self._walkie_after, int(item.get("id", 0)))
            self._add_walkie(item, animate=item.get("sender") != "phone")
        self._save_settings()
        self._flush_outbox()                     # anything typed while the Hub was away
        if walkie.get("typing"):
            self._their_typing_at, self._their_name = time.time(), walkie["typing"]
            if not self._spin_timer.isActive():
                self._spin_timer.start()

    def _set_status(self, ok: bool, words: str):
        self._connected, self._status = ok, words
        self.changed.emit()

    # ── Chat ────────────────────────────────────────────────────────────────

    sections = Property("QVariantList", lambda self: self._sections, notify=changed)
    section = Property(str, lambda self: self._section, notify=changed)

    @Slot(str)
    def setSection(self, key: str):
        self._section = key
        self._save_settings()
        self.changed.emit()
        self.chatChanged.emit()

    def _chat(self, section: str) -> dict:
        return self._chats.setdefault(section, {"chat_id": "", "messages": []})

    messages = Property("QVariantList", lambda self: self._chat(self._section)["messages"], notify=chatChanged)

    @Slot()
    def newChat(self):
        self._chats[self._section] = {"chat_id": "", "messages": []}
        _write(self._dir / "chats.json", self._chats)
        self.chatChanged.emit()

    @Slot(str)
    def ask(self, text: str):
        """Step 3: a question to the Hub's AI; its answer fills in piece by piece."""
        text = (text or "").strip()
        if not text or self._busy:
            return
        section = self._section
        chat = self._chat(section)
        chat["messages"].append({"role": "user", "text": text})
        chat["messages"].append({"role": "assistant", "text": ""})
        del chat["messages"][:-KEEP_MESSAGES]
        self._busy = True
        self._stop.clear()
        self.changed.emit()
        self.chatChanged.emit()
        client = self._client(timeout=8.0)

        def work():
            try:
                if client is None:
                    raise HubError("offline", "Hub not set up yet — Settings.")
                done = client.chat(text, section, chat["chat_id"], lambda e: e.get("type") == "token"
                                   and self._token.emit(section, e.get("text", "")), self._stop.is_set)
            except HubError as e:
                done = {"error": self._offline_answer(text) if e.kind == "offline" else e.words}
            except Exception as e:
                done = {"error": f"Something went wrong: {e}"}
            try:
                self._answered.emit(section, done)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name="hub-ask").start()

    @staticmethod
    def _offline_answer(text: str) -> str:
        """No Hub: a sum is still worked out here (the laptop's own reader of "12 x 7",
        "15% of 200"); anything else needs the Hub."""
        try:
            from core.ai.app_tools import calculate
            done = calculate(text)
            if done is not None:
                return done.reply + "  (worked out on the phone — the Hub is offline)"
        except Exception:
            pass
        return ("Hub offline. Working locally — the AI is on the Hub, so questions need it. "
                "Sums still work here, and walkie-talkie messages send once it's back.")

    def _on_token(self, section: str, piece: str):
        msgs = self._chat(section)["messages"]
        if msgs and msgs[-1]["role"] == "assistant":
            msgs[-1]["text"] += piece
            if section == self._section:
                self.chatChanged.emit()

    def _on_answered(self, section: str, done: dict):
        chat = self._chat(section)
        if chat["messages"] and chat["messages"][-1]["role"] == "assistant":
            if "error" in done:
                chat["messages"][-1]["text"] = done["error"]
                chat["messages"][-1]["note"] = True
            elif done.get("reply"):
                chat["messages"][-1]["text"] = done["reply"]
        if done.get("chat_id"):
            chat["chat_id"] = done["chat_id"]
        self._busy = False
        _write(self._dir / "chats.json", self._chats)
        self.changed.emit()
        self.chatChanged.emit()

    @Slot()
    def stop(self):
        self._stop.set()

    # ── Walkie-talkie ───────────────────────────────────────────────────────

    def _walkie_text(self):
        lines = list(self._walkie_lines)
        if self._typing_line:
            lines.append(self._typing_line)
        return "\n".join(lines)

    walkieLog = Property(str, _walkie_text, notify=walkieChanged)
    spinner = Property(str, lambda self: (f"[{self._their_name}]> {spinners.frame(self._get('spinner', 'loop'), self._spin_i)}"
                                          if self._spin_timer.isActive() else ""), notify=walkieChanged)

    @Slot(str)
    def send(self, text: str):
        """A walkie-talkie message: sent now, or kept and sent once the Hub is back."""
        text = (text or "").strip()
        if not text:
            return
        if self._client() is None:
            self._walkie_lines.append("— Hub not set up yet — Settings.")
            self.walkieChanged.emit()
            return
        self._outbox.append({"text": text, "name": self._get("name", "phone") or "phone"})
        self._save_settings()
        self._flush_outbox()

    def _flush_outbox(self):
        """Step 3: send what's waiting, oldest first, on a thread; stop at the first failure."""
        client = self._client()
        if client is None or not self._outbox or getattr(self, "_sending", False):
            return
        self._sending = True
        waiting = list(self._outbox)

        def work():
            sent, problem = [], ""
            for item in waiting:
                try:
                    result = client.send(item["text"], item["name"])
                    sent.append({**item, "id": result.get("id", 0)})
                except HubError as e:
                    problem = e.words
                    break
            try:
                self._sent.emit({"sent": sent, "problem": problem})
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name="hub-send").start()

    def _on_sent(self, out: dict):
        self._sending = False
        for item in out.get("sent", []):
            if self._outbox and self._outbox[0]["text"] == item["text"]:
                self._outbox.pop(0)
            self._walkie_after = max(self._walkie_after, int(item.get("id", 0)))
            self._add_walkie({"sender": "phone", "name": item["name"], "text": item["text"]}, animate=False)
        if out.get("problem") and self._outbox:
            line = f"— waiting to send ({len(self._outbox)}): the Hub is offline"
            if not self._walkie_lines or self._walkie_lines[-1] != line:
                self._walkie_lines.append(line)
            self.walkieChanged.emit()
        self._save_settings()

    @Slot()
    def typingNow(self):
        """They're typing in the walkie-talkie box: tell the Hub (at most once a second)."""
        if time.time() - self._last_typing_sent < 1.0:
            return
        self._last_typing_sent = time.time()
        client = self._client(timeout=2.0)
        if client is None:
            return
        name = self._get("name", "phone") or "phone"
        threading.Thread(target=lambda: _quietly(lambda: client.typing(name)), daemon=True).start()

    def _add_walkie(self, item: dict, animate: bool):
        prefix = f"[{item.get('name') or item.get('sender', 'hub')}]> "
        text = item.get("text", "")
        if item.get("sender") == "phone" and prefix + text in self._walkie_lines[-5:]:
            return                                   # our own, already shown (a poll and the send crossed)
        if item.get("sender") != "phone":
            self._spin_timer.stop()                  # their message arrived: no more spinner
            self._their_typing_at = 0.0
        if animate:
            self._pending.append((prefix, text))
            if not self._type_timer.isActive():
                self._next_typed()
        else:
            self._finish_typing()
            self._walkie_lines.append(prefix + text)
            del self._walkie_lines[:-KEEP_MESSAGES]
            self.walkieChanged.emit()

    def _next_typed(self):
        if not self._pending:
            return
        prefix, text = self._pending.pop(0)
        self._typing_line, self._typing_left = prefix, text
        self._step = max(1, -(-len(text) * CHAR_MS // TYPE_MAX_MS))   # letters per tick, ≤ TYPE_MAX_MS in all
        self._type_timer.start(CHAR_MS)

    def _type_tick(self):
        self._typing_line += self._typing_left[:self._step]
        self._typing_left = self._typing_left[self._step:]
        if not self._typing_left:
            self._walkie_lines.append(self._typing_line)
            self._typing_line = ""
            self._type_timer.stop()
            self._next_typed()
        self.walkieChanged.emit()

    def _finish_typing(self):
        """Anything still being typed out is shown whole (keeps the order)."""
        if self._typing_line:
            self._walkie_lines.append(self._typing_line + self._typing_left)
            self._typing_line, self._typing_left = "", ""
        for prefix, text in self._pending:
            self._walkie_lines.append(prefix + text)
        self._pending.clear()
        self._type_timer.stop()

    def _spin_tick(self):
        if time.time() - self._their_typing_at > TYPING_FOR:
            self._spin_timer.stop()
        self._spin_i += 1
        self.walkieChanged.emit()


def _quietly(fn):
    try:
        fn()
    except Exception:
        pass
