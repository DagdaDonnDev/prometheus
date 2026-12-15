"""
The Hub's server (FastAPI over the WiFi). Every request but /ping carries
`Authorization: Bearer <token>`; a wrong one gets 401.

  GET  /ping                 is this a Prometheus Hub? (no token needed)
  GET  /status               name, AI on/off, the chat sections, busy
  POST /chat                 {message, section, chat_id} → the answer, streamed as JSON lines:
                             {"type": "start"} {"type": "note", "text"} {"type": "token", "text"}
                             {"type": "done", "reply", "chat_id", "section", "sources", "path"}
                             {"type": "error", "text"}
  POST /message              {text, name?} → walkie-talkie (no AI): kept, shown on the Hub → {"ok", "id"}
  GET  /messages?after=N     the walkie-talkie messages after id N, and whether the Hub's person
                             is typing (the phone asks every few seconds — that's also how the
                             Hub knows the phone is there)
  POST /typing               {name?} → the phone's person is typing (the Hub shows | / - \\)
"""

import hmac
import json
import queue
import secrets
import threading
import time
from typing import Callable, Dict, Optional

from core.hub.store import HubLog, Walkie

PHONE_GONE_AFTER = 20          # seconds without a request → "Spoke disconnected"
TYPING_FOR = 4                 # seconds "typing" lasts after the last key


WRONG_TOKENS = 10                       # per address per minute, then it waits


def new_token() -> str:
    return secrets.token_urlsafe(12)


class HubState:
    """What the server works with — shared with the window (or the headless loop)."""

    def __init__(self, token: str, brain=None, ai: bool = True, name: str = "Prometheus",
                 walkie: Walkie = None, log: HubLog = None):
        self.token = token
        self.brain = brain                      # core.hub.brain.Brain (None = no AI here)
        self.ai = ai and brain is not None
        self.name = name
        self.walkie = walkie or Walkie()
        self.log = log or HubLog()
        self.last_seen = 0.0                     # the phone's last request
        self.phone_address = ""
        self.connected = False
        self.on_message: Callable[[dict], None] = lambda m: None     # a walkie message came in
        self.on_presence: Callable[[bool, str], None] = lambda on, who: None
        self.on_typing: Callable[[str], None] = lambda name: None              # the phone is typing
        self.hub_typing_at = 0.0                 # the Hub's person pressed a key (the phone sees it)
        self.hub_name = "hub"
        self._lock = threading.Lock()
        self._wrong: Dict[str, list] = {}       # address → times of wrong tokens (last minute)

    def too_many_wrong(self, address: str) -> bool:
        """WRONG_TOKENS wrong tokens from one address within a minute → it waits a minute.
        (Guessing a 16-character token is hopeless anyway; this keeps the log quiet.)"""
        now = time.time()
        with self._lock:
            times = [t for t in self._wrong.get(address, []) if now - t < 60]
            self._wrong[address] = times
            return len(times) >= WRONG_TOKENS

    def wrong_token(self, address: str):
        with self._lock:
            self._wrong.setdefault(address, []).append(time.time())

    def seen(self, address: str):
        with self._lock:
            self.last_seen = time.time()
            self.phone_address = address or self.phone_address
            came = not self.connected
            self.connected = True
        if came:
            self.log.add("connected", address=address)
            self.on_presence(True, address)

    def check_gone(self):
        """Called every few seconds: a phone that stopped asking has gone."""
        with self._lock:
            gone = self.connected and time.time() - self.last_seen > PHONE_GONE_AFTER
            if gone:
                self.connected = False
        if gone:
            self.log.add("disconnected", address=self.phone_address)
            self.on_presence(False, self.phone_address)
        return gone


def make_app(state: HubState):
    from fastapi import Depends, FastAPI, HTTPException, Request
    from fastapi.responses import JSONResponse, StreamingResponse

    app = FastAPI(title="Prometheus Hub", docs_url=None, redoc_url=None, openapi_url=None)

    def authorised(request: Request):
        # Step 1: an address that kept getting the token wrong waits a minute
        address = request.client.host if request.client else ""
        if state.too_many_wrong(address):
            raise HTTPException(status_code=429, detail="Too many wrong tokens. Wait a minute.")
        # Step 2: the shared token, compared in constant time
        given = request.headers.get("authorization", "")
        given = given[7:] if given.lower().startswith("bearer ") else ""
        if not state.token or not hmac.compare_digest(given.encode(), state.token.encode()):
            state.wrong_token(address)
            state.log.add("refused", address=address, why="wrong token")
            raise HTTPException(status_code=401, detail="Auth failed. Check the token in Settings.")
        state.seen(address)
        return True

    @app.get("/ping")
    def ping():
        return {"app": "prometheus", "hub": True, "name": state.name}

    @app.get("/status")
    def status(ok=Depends(authorised)):
        brain = state.brain
        return {"name": state.name, "ai": state.ai,
                "sections": brain.sections() if brain else [],
                "busy": bool(brain and brain.busy())}

    @app.post("/message")
    async def message(request: Request, ok=Depends(authorised)):
        body = await request.json()
        try:
            item = state.walkie.add("phone", str(body.get("text", "")), str(body.get("name") or "phone"))
        except ValueError:
            raise HTTPException(status_code=400, detail="Nothing to send.")
        state.log.add("message", sender="phone", name=item["name"], text=item["text"])
        state.on_message(item)
        return {"ok": True, "id": item["id"]}

    @app.get("/messages")
    def messages(after: int = 0, ok=Depends(authorised)):
        typing = time.time() - state.hub_typing_at < TYPING_FOR
        return {"messages": state.walkie.after(after), "ai": state.ai, "name": state.name,
                "typing": state.hub_name if typing else ""}

    @app.post("/typing")
    async def typing(request: Request, ok=Depends(authorised)):
        try:
            body = await request.json()
        except Exception:
            body = {}
        state.on_typing(str((body or {}).get("name") or "phone"))
        return {"ok": True}

    @app.post("/chat")
    async def chat(request: Request, ok=Depends(authorised)):
        if not state.ai or state.brain is None:
            raise HTTPException(status_code=503, detail="The AI is off on the Hub — use walkie-talkie.")
        body = await request.json()
        text = str(body.get("message", "")).strip()
        if not text:
            raise HTTPException(status_code=400, detail="Nothing to answer.")
        section = str(body.get("section") or "prometheus")
        chat_id = str(body.get("chat_id") or "")
        events = queue.Queue()

        # Step 2: the answer on its own thread; its pieces come back through the queue
        def work():
            try:
                answer = state.brain.answer(text, section, chat_id,
                                            on_token=lambda t: events.put({"type": "token", "text": t}),
                                            on_note=lambda t: events.put({"type": "note", "text": t}))
                events.put({"type": "done", "reply": answer.reply, "chat_id": answer.chat_id,
                            "section": answer.section, "sources": answer.sources, "path": answer.path,
                            "seconds": answer.seconds})
                state.log.add("chat", section=answer.section, chat_id=answer.chat_id, question=text,
                              reply=answer.reply, path=answer.path, seconds=answer.seconds)
            except Exception as e:
                events.put({"type": "error", "text": f"The Hub couldn't answer: {e}"})
                state.log.add("chat error", question=text, error=str(e))
            events.put(None)
        threading.Thread(target=work, daemon=True, name="hub-answer").start()

        def stream():
            yield json.dumps({"type": "start"}) + "\n"
            while True:
                item = events.get()
                if item is None:
                    return
                yield json.dumps(item, ensure_ascii=False) + "\n"
        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.exception_handler(Exception)
    async def failed(request, exc):                 # never a bare 500 with a traceback page
        return JSONResponse({"detail": f"The Hub hit a problem: {exc}"}, status_code=500)

    return app


class HubServer:
    """The server on its own thread (the window keeps running), stopped cleanly."""

    def __init__(self, state: HubState, host: str = "0.0.0.0", port: int = 8080):
        self.state, self.host, self.port = state, host, port
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self.error = ""
        self.announcer = None                   # net.Announcer: tells phones on the network where this is
        self.announce = True

    def start(self, wait: float = 5.0) -> bool:
        try:
            import fastapi  # noqa: F401
            import uvicorn
        except ImportError:
            self.error = ("its parts aren't installed (fastapi, uvicorn) — Settings › Updates › This copy "
                          "installs them, or: pip install fastapi uvicorn")
            return False
        config = uvicorn.Config(make_app(self.state), host=self.host, port=self.port,
                                log_level="warning", access_log=False, lifespan="off")
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None      # (not the main thread)

        def run():
            try:
                self._server.run()
            except BaseException as e:           # e.g. the port is taken (SystemExit from uvicorn)
                self.error = str(e) or type(e).__name__
        self._thread = threading.Thread(target=run, daemon=True, name="hub-server")
        self._thread.start()
        end = time.time() + wait
        while time.time() < end:
            if getattr(self._server, "started", False):
                if self.announce and self.host not in ("127.0.0.1", "localhost"):
                    from core.hub import net
                    self.announcer = net.Announcer(self.state.name, self.port).start()
                return True
            if not self._thread.is_alive():
                self.error = self.error or f"port {self.port} may be in use"
                return False
            time.sleep(0.05)
        self.error = self.error or "it didn't start in time"
        return False

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and getattr(self._server, "started", False))

    def stop(self, wait: float = 3.0):
        if self.announcer is not None:
            self.announcer.stop()
            self.announcer = None
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(wait)
        self._server = self._thread = None
