"""
How much battery is left (for the status screen) — no extra packages: the OS's
own call on Windows, /sys on Linux and a Raspberry Pi with a UPS hat that
reports one, pmset on a Mac.

    read() → Battery(percent, charging, plugged, minutes_left)  or None (no battery found)
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

SYS_POWER = Path("/sys/class/power_supply")


@dataclass
class Battery:
    percent: Optional[int]
    charging: bool = False
    plugged: bool = False
    minutes_left: Optional[int] = None

    def words(self) -> str:
        if self.percent is None:
            return "Battery level unknown"
        state = ("charging" if self.charging else "plugged in" if self.plugged else
                 "on battery" + (f", about {self.minutes_left // 60} h {self.minutes_left % 60:02d} min left"
                                 if self.minutes_left else ""))
        return f"{self.percent}% · {state}"


def _windows() -> Optional[Battery]:
    import ctypes

    class _Status(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    s = _Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return None
    if s.BatteryFlag & 128 or s.BatteryFlag == 255 and s.BatteryLifePercent == 255:
        return None                                             # no battery
    pct = None if s.BatteryLifePercent == 255 else int(s.BatteryLifePercent)
    left = None if s.BatteryLifeTime in (0xFFFFFFFF, -1) else int(s.BatteryLifeTime) // 60
    return Battery(pct, charging=bool(s.BatteryFlag & 8), plugged=s.ACLineStatus == 1, minutes_left=left)


def _linux(root: Path = SYS_POWER) -> Optional[Battery]:
    if not root.is_dir():
        return None
    bats = [d for d in sorted(root.iterdir()) if (d / "type").exists()
            and (d / "type").read_text().strip() == "Battery" and (d / "capacity").exists()]
    if not bats:
        return None
    d = bats[0]
    pct = int((d / "capacity").read_text().strip())
    status = (d / "status").read_text().strip().lower() if (d / "status").exists() else ""
    plugged = any((m / "online").exists() and (m / "online").read_text().strip() == "1"
                  for m in root.iterdir() if (m / "type").exists() and (m / "type").read_text().strip() == "Mains")
    left = None
    try:
        now = int((d / "energy_now").read_text())
        rate = int((d / "power_now").read_text())
        if rate > 0 and status == "discharging":
            left = int(now / rate * 60)
    except (OSError, ValueError):
        pass
    return Battery(pct, charging=status == "charging", plugged=plugged or status in ("charging", "full"),
                   minutes_left=left)


def _mac() -> Optional[Battery]:
    from core.app import quiet
    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5, **quiet.tool()).stdout
    m = re.search(r"(\d+)%;\s*([a-z ]+);\s*(?:(\d+):(\d+))?", out)
    if not m:
        return None
    state = m.group(2).strip()
    left = int(m.group(3)) * 60 + int(m.group(4)) if m.group(3) and state == "discharging" else None
    return Battery(int(m.group(1)), charging=state == "charging", plugged="AC" in out, minutes_left=left)


def read() -> Optional[Battery]:
    try:
        if os.name == "nt":
            return _windows()
        if sys.platform == "darwin":
            return _mac()
        return _linux()
    except Exception:
        return None


# ── Battery saver (roadmap item 9) ─────────────────────────────────────────

def saver_level(b: Optional[Battery], low_at: int, off_at: int, current: str = "normal",
                enabled: bool = True) -> str:
    """
    What the battery saver wants now: "normal" | "low" (low-power mode) | "ai_off"
    (guides, map and tools only — the AI's model is unloaded).

    Step 1: off, no battery, unknown level, or plugged in → normal
    Step 2: at or under off_at → ai_off; at or under low_at → low
    Step 3: on the way back up (a battery can read a point higher a minute later)
            it stays where it is until 5 points over the line, so it doesn't flap
    """
    if not enabled or b is None or b.percent is None or b.charging or b.plugged:
        return "normal"
    p = b.percent
    if p <= off_at:
        return "ai_off"
    if p <= low_at:
        return "ai_off" if current == "ai_off" and p <= off_at + 5 else "low"
    if current in ("low", "ai_off") and p <= low_at + 5:
        return "low"
    return "normal"
