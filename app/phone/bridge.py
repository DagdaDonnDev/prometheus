"""
The phone app's link to the Hub (the laptop running Prometheus), for the QML
screens in phone/qml/. Qt Core only — no widgets — so it runs on Android.

What the phone shows:
  Chat     — questions to the Hub's AI; the answer arrives piece by piece. The
             chat lives on the Hub too (it shows up there), so the phone keeps
             the Hub's chat id per section and carries on the same chat.
  Walkie   — texting the person at the laptop, AI off: "[name]> text" lines,
             a turning | / - \\ while they type, their messages typed out.
  Settings — scan the Hub's QR code (camera, a photo, or its link copied from
             another camera app), or type its address, port and token; your
             name; the theme.

The code carries every way to reach the Hub (its WiFi address, and its Tailscale
address for over the internet — core/hub/net.py). The phone keeps them all and,
when the one it was using stops answering, tries the others.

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

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication, QImage

from core.hub import net, qr, spinners
from core.hub.client import HubClient, HubError

POLL_MS = 3000             # how often the Hub is asked for news
CHAR_MS = 28               # the walkie-talkie's typewriter: a letter every 28 ms…
TYPE_MAX_MS = 2500         # …but never longer than this for one message
TYPING_FOR = 4.0           # their spinner stays this long after the last "typing" news
KEEP_MESSAGES = 200        # per section, on the phone
SCAN_WIDTH = 800           # camera frames are read at most this wide (pure Python decoding)
PHOTO_WIDTHS = (1000, 2000, 3200)   # a picked photo: tried at these widths, smallest first
FRAME_GAP = 0.3           # seconds between camera frames read
SEARCH_EVERY = 30          # seconds between looking for the Hub on this network (when it's lost)…
SEARCH_MAX = 300           # …doubling after each miss up to this (the laptop may just be off)
LIVE_MS = 80              # the answer being written is redrawn at most this often
OTHER_TIMEOUT = 2.5        # seconds each other address gets when the usual one is quiet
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
    _read = Signal(str, bool)              # decoded text ("" = no code), from a photo?
    _looking = Signal()                    # the poll thread started looking on this network
    scanChanged = Signal()                 # the scanner's words
    linked = Signal()                      # a Hub code was read and saved: close the scanner
    liveChanged = Signal()                 # the answer being written (not the whole chat list)
    toast = Signal(str)                    # a short line at the bottom ("Copied")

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
        self._read.connect(self._on_read)
        self._looking.connect(lambda: self._set_status(False, "Looking for the Hub on this network…"))
        self._next_search = 0.0            # when the poll may look on the network again
        self._search_now = False           # Settings › Find the Hub asked for it
        self._search_gap = SEARCH_EVERY
        self._listener = None              # net.Listener, from start()
        self._reading = False              # a camera frame is being decoded
        self._frames_seen = self._frames_read = 0
        self._scan_words = ""
        # The answer as it's written: its own property, drawn at most every LIVE_MS — the
        # chat list itself only changes when a message is added or finished (re-reading the
        # whole list for every word jumped it back to the top and stuttered on a phone)
        self._live = ""
        self._live_section = ""            # the section the answer being written belongs to
        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(LIVE_MS)
        self._live_timer.timeout.connect(self.liveChanged.emit)
        self._walkie_open = False          # the Walkie page is on screen
        self._walkie_unread = 0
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
    addresses = Property("QVariantList", lambda self: self._get("addresses", []) or [], notify=changed)
    hubName = Property(str, lambda self: self._get("hub_name", ""), notify=changed)

    @Slot(str, int, str, str)
    def save(self, host: str, port: int, token: str, name: str):
        """Settings › Save: kept on the phone, then the Hub is asked straight away.
        A typed address that was one of the code's goes first; any other replaces them."""
        host = host.strip()
        others = [a for a in self._settings.get("addresses", []) if a != host]
        keep = host in self._settings.get("addresses", [])
        self._settings.update(host=host, port=int(port or 8080), token=token.strip(),
                              name=(name.strip() or "phone").lower(),
                              addresses=([host] + others) if keep else ([host] if host else []))
        self._save_settings()
        self.changed.emit()
        self.check()

    @Slot(str)
    def setName(self, name: str):
        """Your name in the walkie-talkie ("[name]>")."""
        name = (name or "").strip().lower() or "phone"
        if name != self._get("name", "phone"):
            self._settings["name"] = name
            self._save_settings()
            self.changed.emit()

    @Slot(str)
    def copy(self, text: str):
        """Long-press a message: it goes on the clipboard."""
        if QGuiApplication.instance() and text:
            QGuiApplication.clipboard().setText(text)
            self.toast.emit("Copied")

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
        """Begin asking the Hub for news (after the screens are up), and listen for a Hub
        saying where it is on this network (core/hub/net.py Listener)."""
        if self._listener is None:
            self._listener = net.Listener().start()
            log("look: listening for a Hub on this network")
            QTimer.singleShot(1500, lambda: self._listener is not None and self._listener.error
                              and log(f"look: can't listen for the Hub ({self._listener.error}) — "
                                      "only knocking on addresses will find it"))
        self._poll_timer.start()
        self.check()

    @Slot()
    def check(self):
        if self._polling:
            self._again = True                   # settings changed mid-check: ask again after it
            return
        client = self._client()
        port, token = int(self._get("port", 8080) or 8080), self._get("token", "")
        if client is None and not (token and self._search_now):
            self._set_status(False, "Hub not set up yet — Settings.")
            return
        self._polling = True
        after = self._walkie_after

        others = [a for a in self._get("addresses", []) or [] if client is None or a != client.host]
        # Step 4 below: when nothing saved answers, look on this network (not too often)
        search = bool(token) and (self._search_now or time.time() >= self._next_search)
        candidates = self._search_candidates() if search else []
        # Hubs heard on this network lately: tried first, every time (one knock each)
        heard = self._listener.heard() if self._listener is not None and token else []
        known_name = self._get("hub_name", "")
        self._search_now = False

        def ask(c):
            news = {"address": c.address, "host": c.host}
            news["status"] = c.status()
            news["walkie"] = c.messages(after)
            return news

        def work():
            try:
                if client is None:                     # no address yet, only the token: just look
                    raise HubError("offline", "Hub offline. Working locally.")
                news = ask(client)
            except HubError as e:
                news = {"address": client.address if client else "", "error": e.words, "kind": e.kind}
                # the usual address is quiet: the Hub's other ones (WiFi ↔ over the internet)
                if e.kind == "offline":
                    for other in others:
                        try:
                            news = ask(HubClient(other, port, token, timeout=OTHER_TIMEOUT))
                            break
                        except HubError:
                            continue
                        except Exception:
                            continue
            except Exception as e:                 # never let the poll thread die
                news = {"address": client.address if client else "", "error": str(e), "kind": "error"}
            # Step 4: still nothing — the laptop may have a new address on this network
            # (a phone's hotspot, another router). First a Hub heard saying where it is…
            if news.get("kind") == "offline":
                for ip, hub_port, name in sorted(heard, key=lambda h: h[2] != known_name):
                    try:
                        news = ask(HubClient(ip, hub_port, token, timeout=OTHER_TIMEOUT))
                        news.update(found=True, port=hub_port, how="heard")
                        break
                    except Exception:
                        continue
            # …then knocking on every address of this phone's WiFi / hotspot networks
            if news.get("kind") == "offline" and search:
                news["searched"] = True
                log(f"look: nothing heard; {len(candidates)} addresses to knock on")
                if candidates:
                    try:
                        self._looking.emit()
                        found = net.find_hub(candidates, port, token, known_name)
                        if found:
                            news = ask(HubClient(found, port, token, timeout=OTHER_TIMEOUT))
                            news.update(found=True, how="looked")
                    except Exception as e:
                        log(f"look: {e!r}")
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
        # a search that found nothing waits longer each time (the laptop may just be off)
        if news.get("searched") and not news.get("found"):
            self._next_search = time.time() + self._search_gap
            self._search_gap = min(SEARCH_MAX, self._search_gap * 2)
        elif "error" not in news:
            self._search_gap = SEARCH_EVERY
        if "error" in news:
            words = ("Hub offline. Working locally." if news.get("kind") == "offline" else news["error"])
            self._set_status(False, words)
            if news.get("searched") and self._scan_words.startswith("Looking"):
                self._say_scan("No Hub found on this network. Check the laptop is on it (or on this phone's "
                               "hotspot) with Settings › Phone and Hub switched on — and if Windows calls that "
                               "network Public, press Make it Private there.")
            if self._scan_words.startswith("Found the Hub"):
                self._say_scan("Found the Hub's code, but it doesn't answer yet. Is Settings › Phone and Hub "
                               "switched on there, and is this phone on its WiFi (or Tailscale)?")
            return
        if self._scan_words.startswith("Found the Hub"):
            self._say_scan("")
        if news.get("host") and news["host"] != self._get("host"):
            self._settings["host"] = news["host"]           # answered on another of its addresses
        if news.get("found"):                                # found on this network: keep it too
            kept = [a for a in self._get("addresses", []) or [] if a != news["host"]]
            self._settings["addresses"] = ([news["host"]] + kept)[:6]
            if news.get("port"):
                self._settings["port"] = news["port"]
            log(f"look: found the Hub at {news['host']} ({news.get('how', '')})")
            self._next_search = 0.0
            self._say_scan(f"Found the Hub on this network at {news['host']}.")
        st = news["status"]
        self._hub_name, self._ai = st.get("name", ""), bool(st.get("ai", True))
        if st.get("sections"):
            self._sections = [{"id": s.get("id"), "name": s.get("name", s.get("id"))}
                              for s in st["sections"] if s.get("id")] or self._sections
        far = " · over the internet" if net.kind(news.get("host", "")) == "internet" else ""
        self._set_status(True, f"Connected to Hub ({news['address']}{far})" +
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

    # ── Finding the Hub on this network ────────────────────────────────────

    def _search_candidates(self):
        """Every other address on this phone's WiFi / hotspot networks (core/hub/net.py)."""
        networks = []
        try:
            # Qt sees Android's interfaces (the hotspot's too) where the ioctl may not
            from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
            for iface in QNetworkInterface.allInterfaces():
                flags = iface.flags()
                if not flags & QNetworkInterface.InterfaceFlag.IsUp or flags & QNetworkInterface.InterfaceFlag.IsLoopBack:
                    continue
                for entry in iface.addressEntries():
                    ip = entry.ip()
                    if ip.protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol:
                        networks.append((ip.toString(), entry.prefixLength(), iface.name()))
        except Exception:
            pass
        known = {n[0] for n in networks}
        networks += [n for n in net.own_networks() if n[0] not in known]
        hosts = net.look_on(networks)
        log("look: this phone's networks: " + (", ".join(f"{ip}/{p} {name}" for ip, p, name in networks) or "none seen"))
        return hosts

    @Slot()
    def findHub(self):
        """Settings › Find the Hub on this network: look now (needs the token from a scan)."""
        if not self._get("token"):
            self._say_scan("Scan the Hub's code first — the phone needs its token to find it.")
            return
        self._say_scan("Looking for the Hub on this network…")
        self._search_now = True
        self.check()

    # ── The Hub's QR code ───────────────────────────────────────────────────

    scanWords = Property(str, lambda self: self._scan_words, notify=scanChanged)

    def _say_scan(self, words: str):
        if words != self._scan_words:
            self._scan_words = words
            self.scanChanged.emit()

    @Slot(str, result=bool)
    def useLink(self, text: str) -> bool:
        """
        A Hub link (from the code, or pasted): every address, the port, the token.
        Saved, then the Hub is asked straight away. False if it isn't one.
        """
        found = net.parse_hub_link(text)
        if not found:
            return False
        addresses = found["addresses"]
        self._settings.update(host=addresses[0], addresses=addresses, port=found["port"],
                              token=found["token"], hub_name=found.get("name", ""))
        self._save_settings()
        self.changed.emit()
        self._say_scan("Found the Hub" + (f" ({found['name']})" if found.get("name") else "") + " — connecting…")
        self.linked.emit()
        self.check()
        return True

    @Slot(result=bool)
    def pasteLink(self) -> bool:
        """The link copied from another camera app (it shows the code's text)."""
        text = QGuiApplication.clipboard().text() if QGuiApplication.instance() else ""
        if self.useLink(text):
            return True
        self._say_scan("Nothing copied yet. On the laptop: Settings › Phone and Hub › Copy the Hub link, "
                       "send it to yourself in any app, copy it there, then Paste the Hub link here."
                       if not text.strip() else
                       "What's copied isn't the Hub link (that starts prometheus://hub) — the laptop's "
                       "Settings › Phone and Hub › Copy the Hub link gives you it.")
        return False

    @Slot()
    def startScan(self):
        self._reading = False
        self._say_scan("Point the camera at the code on the laptop: Settings › Phone and Hub.")

    @Slot(QObject)
    def watchSink(self, sink):
        """The camera page's video sink: its frames come to _on_frame (on this thread)."""
        self.stopScan()
        try:
            from PySide6.QtMultimedia import QVideoSink     # noqa: F401 (the frames' types)
        except ImportError as e:
            log(f"scan: PySide6.QtMultimedia didn't load: {e}")
            self._say_scan("This copy can't read the camera — use a photo or a screenshot of the code instead.")
            return
        if sink is None:
            log("scan: the camera page has no video sink")
            return
        log("scan: watching the camera")
        self._sink = sink
        self._last_frame = 0.0
        sink.videoFrameChanged.connect(self._on_frame)

    @Slot(str)
    def note(self, words: str):
        """A line from the QML side (the camera's errors) into the log."""
        log(f"scan: {words}")

    @Slot()
    def stopScan(self):
        if getattr(self, "_sink", None) is not None:
            log(f"scan: closed after {self._frames_seen} frames, {self._frames_read} read")
        self._frames_seen = self._frames_read = 0
        sink, self._sink = getattr(self, "_sink", None), None
        if sink is not None:
            try:
                sink.videoFrameChanged.disconnect(self._on_frame)
            except (RuntimeError, TypeError):
                pass

    def _on_frame(self, frame):
        """
        A viewfinder frame. One is read at a time, at most every FRAME_GAP s; the rest are
        skipped — the next one comes soon enough.
        """
        now = time.time()
        self._frames_seen += 1
        if self._frames_seen == 1:
            log("scan: the camera's first frame came in")
        if self._reading or now - getattr(self, "_last_frame", 0.0) < FRAME_GAP:
            return
        self._last_frame = now
        try:
            image = frame.toImage()
        except Exception as e:
            log(f"scan: couldn't turn a camera frame into a picture: {e!r}")
            return
        if self._frames_read == 0:
            log(f"scan: reading frames {image.width()}×{image.height()} (format {image.format()})")
        if not image.isNull():
            self._read_image(image, thorough=False)

    @Slot(str)
    def scanFile(self, url: str):
        """
        A photo or screenshot picked on the phone (a file, or Android's content:// address).
        Step 1: open it (QImageReader turns it the right way up; a content:// address the
                reader can't open is read through QFile)
        Step 2: read it at PHOTO_WIDTHS, smallest first — in a 12-megapixel photo the code
                may be a small part, too small to read once the photo is shrunk to 1,000 wide
        """
        image, how = _open_picture(url)
        log(f"scan: photo {url[:80]} → {image.width()}×{image.height()} ({how})")
        if image.isNull():
            self._say_scan(f"Couldn't open that picture ({how}). Try a screenshot of the code instead.")
            return
        self._say_scan("Looking for the code…")
        self._read_image(image, thorough=True)

    def _read_image(self, image: QImage, thorough: bool):
        # Step 1: grey, at each size to try (Qt shrinks it in C++, quickly, on this thread)
        widths = PHOTO_WIDTHS if thorough else (SCAN_WIDTH,)
        tries = []
        for width in widths:
            if tries and image.width() <= tries[-1][0]:
                break                                   # already tried it at full size
            sized = image.scaledToWidth(width, Qt.SmoothTransformation) if image.width() > width else image
            grey = sized.convertToFormat(QImage.Format_Grayscale8)
            stride = grey.bytesPerLine()
            tries.append((grey.width(), grey.height(), stride, bytes(grey.constBits())[:stride * grey.height()]))
        self._reading = True

        # Step 2: find and read the code (pure Python, on a thread)
        def work():
            text = ""
            for w, h, stride, pixels in tries:
                started = time.time()
                try:
                    text = qr.decode_gray(pixels, w, h, stride, thorough=thorough) or ""
                except Exception as e:                 # a bad picture must not stop the scanner
                    log(f"scan: reading failed: {e!r}")
                if thorough or text:
                    log(f"scan: {w}×{h} read in {time.time() - started:.2f} s → "
                        + ("a code" if text else "no code"))
                if text:
                    break
            try:
                self._read.emit(text, thorough)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name="qr-read").start()

    def _on_read(self, text: str, from_photo: bool):
        self._reading = False
        self._frames_read += 1
        if text:
            log(f"scan: the code says {text[:40]}…")
        if not text:
            if from_photo:
                self._say_scan("No code found in that picture — try a closer, sharper one.")
            return
        if not self.useLink(text):
            self._say_scan("That's a QR code, but not the Hub's. On the laptop: Settings › Phone and Hub.")

    @Slot(result=str)
    def cameraAllowed(self) -> str:
        """"granted", "denied" or "ask" — Android asks the person the first time."""
        try:
            from PySide6.QtCore import QCameraPermission, QCoreApplication
            status = QCoreApplication.instance().checkPermission(QCameraPermission())
            return {Qt.PermissionStatus.Granted: "granted",
                    Qt.PermissionStatus.Denied: "denied"}.get(status, "ask")
        except Exception:
            return "granted"                   # no permission system here (a desktop try-out)

    cameraAnswered = Signal(bool)

    @Slot()
    def askCamera(self):
        """Android's "Allow Prometheus to take pictures?" → cameraAnswered(yes)."""
        try:
            from PySide6.QtCore import QCameraPermission, QCoreApplication
            QCoreApplication.instance().requestPermission(
                QCameraPermission(), self,
                lambda p: self.cameraAnswered.emit(p.status() == Qt.PermissionStatus.Granted))
        except Exception as e:
            print(f"[Prometheus] camera permission: {e}", file=sys.stderr)
            self.cameraAnswered.emit(True)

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
    liveText = Property(str, lambda self: self._live, notify=liveChanged)
    liveSection = Property(str, lambda self: self._live_section, notify=liveChanged)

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
        self._live, self._live_section = "", section
        self._stop.clear()
        self.changed.emit()
        self.chatChanged.emit()
        self.liveChanged.emit()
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
        self._live += piece
        if section == self._section and not self._live_timer.isActive():
            self._live_timer.start()

    def _on_answered(self, section: str, done: dict):
        chat = self._chat(section)
        if chat["messages"] and chat["messages"][-1]["role"] == "assistant":
            if "error" in done:
                chat["messages"][-1]["text"] = done["error"]
                chat["messages"][-1]["note"] = True
            else:                       # the whole reply; stopped part way → what had come
                chat["messages"][-1]["text"] = done.get("reply") or self._live or "(stopped)"
        if done.get("chat_id"):
            chat["chat_id"] = done["chat_id"]
        self._busy = False
        self._live = ""
        self._live_timer.stop()
        self.liveChanged.emit()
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
    walkieUnread = Property(int, lambda self: self._walkie_unread, notify=walkieChanged)

    @Slot(bool)
    def setWalkieOpen(self, shown: bool):
        """The Walkie page came on screen (its messages read) or went."""
        self._walkie_open = shown
        if shown and self._walkie_unread:
            self._walkie_unread = 0
            self.walkieChanged.emit()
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
            if not self._walkie_open:
                self._walkie_unread += 1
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


def log(words: str):
    """One line in the phone's log (adb logcat shows it: grep -i prometheus)."""
    print(f"[Prometheus] {words}", file=sys.stderr, flush=True)


def _open_picture(url: str):
    """(QImage, how it was opened): a file path, a file:// or content:// address."""
    from PySide6.QtCore import QFile, QIODevice
    from PySide6.QtGui import QImageReader
    q = QUrl(url)
    path = q.toLocalFile() if q.isLocalFile() else url
    reader = QImageReader(path)
    reader.setAutoTransform(True)                  # a phone photo's "this way up" note
    image = reader.read()
    if not image.isNull():
        return image, "reader"
    problem = reader.errorString()
    f = QFile(path)                                # Android opens content:// addresses through QFile
    if f.open(QIODevice.ReadOnly):
        data = f.readAll()
        f.close()
        image = QImage.fromData(data)
        if not image.isNull():
            return image, "file"
        problem = f"{data.size()} bytes, not a picture Qt can read"
    return QImage(), problem
