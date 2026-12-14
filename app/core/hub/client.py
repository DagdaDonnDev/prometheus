"""
The phone's side (the Spoke): talks to a Hub on the same WiFi. Standard library only, no
proxy (a phone or PC proxy would swallow addresses on the local network).
"""

import json
import urllib.error
import urllib.request
from typing import Callable, Dict, Optional


class HubError(Exception):
    """kind: offline (can't reach it) | auth (wrong token) | ai_off | busy | error."""

    def __init__(self, kind: str, words: str):
        super().__init__(words)
        self.kind, self.words = kind, words


WORDS = {
    "offline": "Hub offline. Working locally.",
    "auth": "Auth failed. Check the token in Settings.",
    "ai_off": "The AI is off on the Hub — use walkie-talkie.",
}


class HubClient:
    def __init__(self, host: str, port: int = 8080, token: str = "", timeout: float = 4.0):
        host = (host or "").strip()
        for lead in ("http://", "https://"):
            if host.startswith(lead):
                host = host[len(lead):]
        host = host.rstrip("/")
        if ":" in host and host.rsplit(":", 1)[1].isdigit():         # "192.168.1.100:8080" typed in
            host, port = host.rsplit(":", 1)[0], int(host.rsplit(":", 1)[1])
        self.host, self.port, self.token, self.timeout = host, int(port or 8080), token or "", timeout
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}" if self.port != 8080 else self.host

    def _request(self, method: str, path: str, body: Optional[Dict] = None, timeout: float = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"http://{self.host}:{self.port}{path}", data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            return self._open(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8")).get("detail", "")
            except Exception:
                detail = ""
            kind = {401: "auth", 429: "auth", 503: "ai_off", 409: "busy"}.get(e.code, "error")
            raise HubError(kind, detail or WORDS.get(kind, f"The Hub said {e.code}."))
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise HubError("offline", WORDS["offline"]) from e

    def _json(self, method: str, path: str, body: Optional[Dict] = None) -> Dict:
        with self._request(method, path, body) as r:
            return json.loads(r.read().decode("utf-8") or "{}")

    # ── What the phone does ─────────────────────────────────────────────────

    def ping(self) -> Dict:
        return self._json("GET", "/ping")

    def status(self) -> Dict:
        return self._json("GET", "/status")

    def send(self, text: str, name: str = "") -> Dict:
        """Walkie-talkie: a text to the Hub (no AI) → {"ok", "id"}. `name` shows as "[name]>"."""
        return self._json("POST", "/message", {"text": text, **({"name": name} if name else {})})

    def typing(self, name: str = "") -> Dict:
        """Walkie-talkie: tell the Hub this person is typing (it shows a turning | / - \\)."""
        return self._json("POST", "/typing", {"name": name} if name else {})

    def messages(self, after: int = 0) -> Dict:
        return self._json("GET", f"/messages?after={int(after)}")

    def chat(self, message: str, section: str = "prometheus", chat_id: str = "",
             on_event: Callable[[Dict], None] = None, stopped: Callable[[], bool] = None) -> Dict:
        """
        A question to the Hub's AI; its answer comes back piece by piece (on_event gets
        each {"type": ...}). Returns the "done" event. Raises HubError.
        """
        on_event = on_event or (lambda e: None)
        stopped = stopped or (lambda: False)
        done = None
        # A long answer on a slow Hub: no time limit between pieces beyond 10 minutes
        with self._request("POST", "/chat", {"message": message, "section": section, "chat_id": chat_id},
                           timeout=600) as r:
            for raw in r:
                if stopped():
                    break
                line = raw.decode("utf-8").strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "error":
                    raise HubError("error", event.get("text", "The Hub couldn't answer."))
                if event.get("type") == "done":
                    done = event
                on_event(event)
        if done is None and not stopped():
            raise HubError("offline", "The Hub stopped answering part way through.")
        return done or {}
