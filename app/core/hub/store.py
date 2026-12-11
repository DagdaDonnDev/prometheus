"""
What the Hub keeps: the walkie-talkie messages (memory/walkie.json) and a log of
everything the phone did (memory/hub_logs.json). Both shared by the server thread and
the window, so every change is under a lock and written whole (.saving → replace).
"""

import json
import os
import threading
import time
from pathlib import Path
from typing import Dict, List

MEMORY = Path("memory")
KEEP_MESSAGES = 2000
KEEP_LOG = 2000


def _write(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".saving")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0)
    os.replace(tmp, path)


def _read(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class Walkie:
    """Texts between the Hub's user and the phone's — no AI. Each: {id, from, text, time}."""

    def __init__(self, path: Path = None):
        self.path = Path(path or MEMORY / "walkie.json")
        self._lock = threading.Lock()
        self._items = _read(self.path, [])

    def add(self, sender: str, text: str, name: str = "") -> Dict:
        """sender: "hub" or "phone"; name: who typed it, as shown ("[name]> …")."""
        text = (text or "").strip()
        if not text:
            raise ValueError("empty message")
        with self._lock:
            last = self._items[-1]["id"] if self._items else 0
            item = {"id": last + 1, "from": sender, "name": (name or sender).strip()[:40],
                    "text": text[:4000], "time": time.time()}
            self._items.append(item)
            self._items = self._items[-KEEP_MESSAGES:]
            _write(self.path, self._items)
            return dict(item)

    def after(self, after_id: int = 0) -> List[Dict]:
        with self._lock:
            return [dict(m) for m in self._items if m["id"] > after_id]

    def last_id(self) -> int:
        with self._lock:
            return self._items[-1]["id"] if self._items else 0


class HubLog:
    """memory/hub_logs.json: every chat, message, connect and disconnect, newest last."""

    def __init__(self, path: Path = None, echo=None):
        self.path = Path(path or MEMORY / "hub_logs.json")
        self._lock = threading.Lock()
        self.echo = echo                   # headless: print each line too

    def add(self, kind: str, **fields):
        entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, **fields}
        with self._lock:
            items = _read(self.path, [])
            items.append(entry)
            _write(self.path, items[-KEEP_LOG:])
        if self.echo:
            try:
                self.echo(entry)
            except Exception:
                pass
        return entry

    def all(self) -> List[Dict]:
        with self._lock:
            return _read(self.path, [])
