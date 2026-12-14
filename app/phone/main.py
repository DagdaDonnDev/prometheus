"""
Prometheus on the phone (the "Spoke"): a small Qt Quick app that asks the Hub —
the laptop running Prometheus, Settings › Phone and Hub — over WiFi. The AI,
the library and the chats stay on the Hub; the phone shows them.

Step 1: the project folder on sys.path (p4a starts the main.py at the root of
        the packaged folder, which calls main() here)
Step 2: the Material style BEFORE the app exists, and Qt's own messages to
        stderr (a QML error is otherwise a silent instant exit on Android)
Step 3: load qml/App.qml, hand it the bridge, check it really loaded

Desktop try-out:  python -m phone.main   (from the app folder)
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6.QtQuickControls2 import QQuickStyle

QQuickStyle.setStyle("Material")

from PySide6.QtCore import QUrl, QtMsgType, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

LEVELS = {QtMsgType.QtDebugMsg: "DEBUG", QtMsgType.QtInfoMsg: "INFO", QtMsgType.QtWarningMsg: "WARNING",
          QtMsgType.QtCriticalMsg: "CRITICAL", QtMsgType.QtFatalMsg: "FATAL"}


def _qt_message(kind, context, message):
    where = f" ({context.file}:{context.line})" if context.file else ""
    print(f"[Prometheus][QT-{LEVELS.get(kind, '?')}] {message}{where}", file=sys.stderr)


qInstallMessageHandler(_qt_message)


def main() -> int:
    app = QGuiApplication(sys.argv)
    app.setApplicationName("Prometheus")
    from phone.bridge import PhoneBridge
    bridge = PhoneBridge()
    engine = QQmlApplicationEngine()
    qml = os.path.join(HERE, "qml", "App.qml")
    print(f"[Prometheus] App.qml: {qml} (exists: {os.path.exists(qml)})", file=sys.stderr)
    engine.load(QUrl.fromLocalFile(qml))
    roots = engine.rootObjects()
    if not roots:
        print("[Prometheus] App.qml didn't load — see the QT- lines above", file=sys.stderr)
        return 1
    # A plain property set after loading (setContextProperty before load left screens
    # with a null bridge in the reference app)
    roots[0].setProperty("bridge", bridge)
    bridge.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
