"""
Prometheus on a phone — the pieces the Android build needs from this folder.

The phone app is its own small Qt Quick app (phone/), the "Spoke": the AI, the
library and the chats stay on the laptop (the "Hub", Settings › Phone and Hub),
and the phone asks it over WiFi. It is built with buildozer + python-for-android
from WSL by packaging/android/clean_build_android.sh, which calls this:

    python tools/build_apk.py --stage DIR   copy what the phone needs into DIR
                                            (standard library only: the build's
                                            Python 3.11 needs nothing else)
    python tools/build_apk.py --themes      write phone/themes.json from ui/theme.py
    python tools/build_apk.py --icons       draw the launcher icons from assets/icon.png
                                            and ui/app_icon.py (one per retro theme)
    python tools/build_apk.py --check       say what's there and what's missing

Run --themes / --icons here on a computer with PySide6 after changing a theme or
the icon; their output is committed. (pyside6-android-deploy is NOT used: on WSL
/mnt/c paths it fails to read its own spec and builds a Kivy app that crashes.)
"""

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent           # tools/ → app/
PHONE = ROOT / "phone"
ANDROID = ROOT / "packaging" / "android"

# Step 1: exactly what the phone runs — the phone app, and the few pure-Python
# parts of core/ it imports (each checked to import only the standard library)
STAGE_FILES = [
    "core/__init__.py",
    "core/hub/__init__.py", "core/hub/client.py", "core/hub/spinners.py",
    "core/hub/net.py", "core/hub/qr.py",
    "core/app/__init__.py", "core/app/calc.py",
    "core/ai/__init__.py", "core/ai/app_tools.py",
]
PHONE_SKIP = {"__pycache__", "bin", ".buildozer", "build", ".gradle"}
PHONE_SKIP_FILES = {"buildozer.spec"}

MAIN_PY = '''"""Started by python-for-android: the phone app (phone/main.py)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from phone.main import main

sys.exit(main())
'''

# The colours the phone uses from each theme (ui/theme.py THEMES)
THEME_KEYS = ["bg", "surface", "card", "raised", "line", "line_strong", "text", "text_muted",
              "accent", "accent_fill", "on_accent", "confirm", "warning", "danger"]

# Android launcher icon sizes: the old-style icon, and the two adaptive layers (108 dp at 4×;
# the artwork stays inside the middle 66 dp, so Android's round/square masks never cut it)
ICON_PX = 192
LAYER_PX = 432
ART = 0.82          # of the layer the artwork fills: the hand and flame inside Android's mask,
                    # the arm running out of its edge as it runs out of the icon's own frame


def stage(dest: Path) -> int:
    """Copy the phone app into dest (emptied first). Returns the number of files."""
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    count = 0
    for rel in STAGE_FILES:
        src = ROOT / rel
        if not src.exists():
            raise SystemExit(f"missing: {rel}")
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest / rel)
        count += 1
    for src in PHONE.rglob("*"):
        rel = src.relative_to(ROOT)
        if any(part in PHONE_SKIP for part in rel.parts) or not src.is_file():
            continue
        if src.name in PHONE_SKIP_FILES or src.suffix in (".pyc", ".pyo"):
            continue
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest / rel)
        count += 1
    (dest / "main.py").write_text(MAIN_PY, encoding="utf-8")
    return count + 1


def write_themes() -> Path:
    """phone/themes.json: each theme's colours, its name, and whether it has its own launcher icon."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT))
    from ui import theme
    out = {}
    for key, colours in theme.THEMES.items():
        out[key] = {name: colours[name] for name in THEME_KEYS if name in colours}
        out[key]["label"] = theme.THEME_INFO.get(key, {}).get("label", key)
        out[key]["icon"] = key not in theme.PLAIN_ICONS          # a launcher icon of its own
    path = PHONE / "themes.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return path


def _square(img, size: int):
    from PySide6.QtCore import Qt
    return img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def _layers(icon, background_colour):
    """(foreground, background) 432 px adaptive layers: the artwork in the safe middle."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    fg = QImage(LAYER_PX, LAYER_PX, QImage.Format_ARGB32_Premultiplied)
    fg.fill(Qt.transparent)
    inner = int(LAYER_PX * ART)
    art = _square(icon, inner)
    p = QPainter(fg)
    p.drawImage((LAYER_PX - art.width()) // 2, (LAYER_PX - art.height()) // 2, art)
    p.end()
    bg = QImage(LAYER_PX, LAYER_PX, QImage.Format_ARGB32_Premultiplied)
    bg.fill(QColor(background_colour))
    return fg, bg


def write_icons() -> list:
    """packaging/android/icon*.png (the icon as drawn) and theme_icons/<theme>/ for every
    theme whose app icon is redrawn (ui/app_icon.py) — the phone switches between them."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT))
    from PySide6.QtGui import QGuiApplication, QImage
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 (QImage/QPainter need it)
    from ui import theme, app_icon
    written = []
    source = QImage(str(ROOT / "assets" / "icon.png"))
    corner = source.pixelColor(20, 20).name()               # the icon's own navy (its corners are clear)
    _square(source, ICON_PX).save(str(ANDROID / "icon.png"))
    fg, bg = _layers(source, corner)
    fg.save(str(ANDROID / "icon_foreground.png"))
    bg.save(str(ANDROID / "icon_background.png"))
    written += ["icon.png", "icon_foreground.png", "icon_background.png"]
    out = ANDROID / "theme_icons"
    if out.exists():
        shutil.rmtree(out)
    for key in theme.THEMES:
        if key in theme.PLAIN_ICONS:
            continue
        img = _theme_icon(key, app_icon, theme)
        folder = out / key
        folder.mkdir(parents=True)
        _square(img, ICON_PX).save(str(folder / "icon.png"))
        fg, bg = _layers(img, theme.THEMES[key]["bg"])
        fg.save(str(folder / "icon_foreground.png"))
        bg.save(str(folder / "icon_background.png"))
        written.append(f"theme_icons/{key}")
    return written


def _theme_icon(key, app_icon, theme):
    """The app icon as that theme draws it (ui/app_icon.wire_image, the source's size),
    with lines thick enough to stay visible at launcher size (as app_icon.pixmap does)."""
    colours = dict(theme.THEMES[key])
    colours["line_strong"] = colours["bg"]                  # no frame: Android's mask is the frame
    glow = theme.THEME_INFO.get(key, {}).get("base") == "dark"
    edge = max(app_icon.EDGE, int(round(app_icon.LINE_PX * 1.6 * 435 / ICON_PX)))
    return app_icon.wire_image(colours, glow, edge)


def check() -> int:
    """What the Android build has, and what it still needs (on the build computer)."""
    problems = 0
    for rel in STAGE_FILES + ["phone/main.py", "phone/bridge.py", "phone/qml/App.qml", "phone/themes.json",
                              "phone/buildozer.spec"]:
        ok = (ROOT / rel).exists()
        problems += not ok
        print(("[OK] " if ok else "[X]  ") + rel)
    for rel in ["icon.png", "icon_foreground.png", "icon_background.png", "p4a_hook.py",
                "recipes/PySide6/__init__.py", "recipes/shiboken6/__init__.py"]:
        ok = (ANDROID / rel).exists()
        problems += not ok
        print(("[OK] " if ok else "[X]  ") + f"packaging/android/{rel}")
    wheels = sorted(p.name for p in (ANDROID / "wheels").glob("*.whl"))
    print(f"[..] wheels: {', '.join(wheels) or 'none yet (setup_buildozer_spec.sh downloads them)'}")
    icons = sorted(p.name for p in (ANDROID / "theme_icons").glob("*")) if (ANDROID / "theme_icons").exists() else []
    print(f"[..] theme launcher icons: {len(icons)}")
    return 1 if problems else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--stage":
        if len(argv) < 2:
            print("usage: build_apk.py --stage DIR")
            return 2
        n = stage(Path(argv[1]))
        print(f"staged {n} files into {argv[1]}")
        return 0
    if argv[0] == "--themes":
        print(f"wrote {write_themes()}")
        return 0
    if argv[0] == "--icons":
        for name in write_icons():
            print(f"wrote packaging/android/{name}")
        return 0
    if argv[0] == "--check":
        return check()
    print(f"unknown option {argv[0]} — see --help")
    return 2


if __name__ == "__main__":
    sys.exit(main())
