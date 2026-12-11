"""
PROMETHEUS - Offline AI Survival Companion
Entry point
"""

import sys
import os
from pathlib import Path

# Ensure we're running from project root
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# The portable Python (app\runtime\python, on a USB stick): only its own
# packages. Python also reads a per-user package folder, which comes BEFORE
# its own in the search order — a PC's Python could stand in for, or clash
# with, what's on the stick (owner, 2026-12-04).
if os.path.normcase(sys.prefix).startswith(os.path.normcase(os.path.join(os.getcwd(), "runtime"))):
    import site
    _user = os.path.normcase(site.getusersitepackages())
    sys.path[:] = [p for p in sys.path if os.path.normcase(p) != _user]

# Offline app: if the search model is already downloaded, never ask Hugging Face
from core.ai.embedder import use_offline_cache_if_present
use_offline_cache_if_present()

# Headless Hub (core/hub): no window — answers a phone over WiFi from the command line
#   python main.py --headless [--host 0.0.0.0] [--port 8080] [--no-ai] [--token TOKEN]
if "--headless" in sys.argv:
    from core.hub.headless import main as _headless_main
    sys.exit(_headless_main([a for a in sys.argv[1:] if a != "--headless"]))

# Step 1: check the packages the window needs before importing it, so a
# missing install gives one clear instruction instead of a traceback
_missing = []
for _module, _package in (("PySide6", "PySide6"), ("requests", "requests")):
    try:
        __import__(_module)
    except ImportError:
        _missing.append(_package)
if _missing:
    print(
        "Prometheus can't start — missing Python packages: " + ", ".join(_missing) + "\n\n"
        "Install everything with the same Python you used to run this:\n\n"
        f'    "{sys.executable}" -m pip install -r requirements.txt\n'
    )
    sys.exit(1)

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QFontDatabase, QFont

from ui.main_window import MainWindow
from core.app.config import Config


RUNNING_FILE = os.path.join("logs", "running.pid")


def main():
    # Files rebuilt while the last run had them open (Windows won't replace an
    # open file) wait beside the old ones as ".next" — before anything opens
    # them, they take their place (core/app/swap.py)
    from core.app import swap
    swap.finish_pending([Path("memory"), Path("map"), Path("knowledge_base")])

    # This run's process id, for "Stop and eject.bat" (tools/stop_all.ps1): a
    # Python from elsewhere running main.py doesn't show this folder in its
    # command line, so the file is how it's found. Removed again on exit.
    try:
        os.makedirs("logs", exist_ok=True)
        with open(RUNNING_FILE, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    # High DPI support
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Prometheus")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("Prometheus")

    # App icon (assets/icon.png): window, taskbar, Alt+Tab. On Windows the
    # taskbar shows Python's icon unless the app has its own ID.
    if os.path.exists(APP_ICON):
        app.setWindowIcon(QIcon(APP_ICON))
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Prometheus.App")
        except Exception:
            pass

    # Load config
    config = Config.load()      # what was chosen in Settings last time

    # The look: dark or light (Settings → Appearance), text size, then the style sheet
    from ui import theme
    theme.apply(app, config.theme, config.text_scale, config.scanlines)

    # Create and show main window
    window = MainWindow(config)
    window.show()

    code = app.exec()
    # Leave now. Everything was saved when the window closed; Python's own
    # tidy-up would wait for every background thread (a model still loading,
    # the library index being built…) and that froze the close (owner,
    # 2026-12-03). The step times are in logs/close.log.
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.remove(RUNNING_FILE)
    except OSError:
        pass
    os._exit(code)


APP_ICON = os.path.join("assets", "icon.png")


if __name__ == "__main__":
    main()
