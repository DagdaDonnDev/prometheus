"""
Pairing the phone with the Hub by QR code (core/hub/qr.py, core/hub/net.py), and reaching
it over the internet (Tailscale addresses in the code; the phone switches between them).

The QR reader is checked on pictures drawn like camera shots: turned, seen at an angle,
in uneven light, blurred and noisy. The camera itself is checked by pushing those pictures
into the real Scanner.qml's video feed (there's no camera here).
"""

import os
import random
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "tests"))

from core.hub import net, qr  # noqa: E402

LINK = net.hub_link(["192.168.1.23", "100.101.102.103"], 8080, "Zk3n9xQ_2pLm7VtR", "Prometheus")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _pump(app, seconds, until):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.02)
    return False


def camera_shot(grid, size=300, angle=0.0, tilt=0.0, blur=1, noise=0, seed=0, w=640, h=480):
    """The code as a camera might see it → (grey QImage, its bytes, w, h, stride)."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPolygonF, QTransform
    rnd = random.Random(seed)
    px, quiet = 6, 4
    side = (len(grid) + 2 * quiet) * px
    code = QImage(side, side, QImage.Format_RGB32)
    code.fill(QColor("white"))
    p = QPainter(code)
    for r, row in enumerate(grid):
        for c, v in enumerate(row):
            if v:
                p.fillRect((c + quiet) * px, (r + quiet) * px, px, px, QColor("black"))
    p.end()
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(110, 110, 120))
    p = QPainter(img)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    cx, cy, s = w / 2 + rnd.uniform(-40, 40), h / 2 + rnd.uniform(-30, 30), size / 2
    quad = [QPointF(-s, -s), QPointF(s * (1 - tilt * 0.1), -s * (1 - tilt)),
            QPointF(s * (1 - tilt * 0.1), s * (1 - tilt)), QPointF(-s, s)]
    turn = QTransform().rotate(angle)
    to = QPolygonF([turn.map(q) + QPointF(cx, cy) for q in quad])
    src = QPolygonF([QPointF(0, 0), QPointF(side, 0), QPointF(side, side), QPointF(0, side)])
    t = QTransform()
    QTransform.quadToQuad(src, to, t)
    p.setTransform(t)
    p.drawImage(0, 0, code)
    p.resetTransform()
    light = QLinearGradient(0, 0, w, h)                 # a shadow one side, glare the other
    light.setColorAt(0, QColor(0, 0, 0, 90))
    light.setColorAt(1, QColor(255, 255, 255, 60))
    p.fillRect(0, 0, w, h, QBrush(light))
    p.end()
    if blur > 1:
        img = img.scaled(w // blur, h // blur, Qt.IgnoreAspectRatio, Qt.SmoothTransformation) \
                 .scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    grey = img.convertToFormat(QImage.Format_Grayscale8)
    raw = bytearray(bytes(grey.constBits())[:grey.bytesPerLine() * grey.height()])
    for i in range(0, len(raw), 3):
        raw[i] = max(0, min(255, raw[i] + rnd.randint(-noise, noise)))
    return grey, bytes(raw), grey.width(), grey.height(), grey.bytesPerLine()


class TestCode(unittest.TestCase):
    def test_round_trip_every_size_and_level(self):
        rnd = random.Random(4)
        for v in (1, 2, 6, 7, 10, 14, 20, 27, 40):
            for level in "LMQH":
                room = qr.data_capacity(v, level) - 3
                text = "".join(rnd.choice("abcXYZ019 :/é?&=") for _ in range(max(1, room // 3)))
                grid = qr.encode(text, level, version=v)
                self.assertEqual(len(grid), qr.size_of(v))
                self.assertEqual(qr.decode_matrix(grid), text, (v, level))

    def test_error_correction_mends_damage(self):
        grid = qr.encode(LINK, "M")
        n = len(grid)
        rnd = random.Random(1)
        for _ in range(6):                                  # a few smudged modules
            r, c = rnd.randrange(9, n - 9), rnd.randrange(9, n - 9)
            grid[r][c] = not grid[r][c]
        self.assertEqual(qr.decode_matrix(grid), LINK)
        msg = list(range(1, 20))
        coded = msg + qr.rs_encode(msg, 10)
        coded[3] ^= 0x55
        coded[17] ^= 0x01
        coded[25] ^= 0xFF
        self.assertEqual(qr.rs_correct(coded, 10)[:19], msg)

    def test_alignment_positions_and_capacity_match_the_standard(self):
        self.assertEqual(qr.alignment_positions(2), [6, 18])
        self.assertEqual(qr.alignment_positions(7), [6, 22, 38])
        self.assertEqual(qr.alignment_positions(32), [6, 34, 60, 86, 112, 138])
        self.assertEqual(qr.alignment_positions(40), [6, 30, 58, 86, 114, 142, 170])
        self.assertEqual(qr.data_capacity(1, "L"), 19)
        self.assertEqual(qr.data_capacity(40, "H"), 1276)

    def test_reads_codes_made_elsewhere(self):
        try:
            import segno
        except ImportError:
            self.skipTest("segno not installed (an independent QR maker, used only for this check)")
        rnd = random.Random(2)
        for _ in range(60):
            mode = rnd.choice(["byte", "numeric", "alphanumeric"])
            chars = {"byte": "abc XYZ:/é0", "numeric": "0123456789", "alphanumeric": qr.ALNUM}[mode]
            text = "".join(rnd.choice(chars) for _ in range(rnd.randint(1, 250)))
            made = segno.make_qr(text, error=rnd.choice("LMQH"), mode=mode, mask=rnd.randint(0, 7),
                                 boost_error=False)
            self.assertEqual(qr.decode_matrix([[bool(x) for x in row] for row in made.matrix]), text)
        # same version and mask → our fixed patterns and format bits are the standard's
        made = segno.make_qr(LINK, error="Q", mask=5, mode="byte", boost_error=False)
        ours = qr.encode(LINK, "Q", version=made.version, mask=5)
        fixed = qr.function_map(made.version)
        n = len(ours)
        self.assertTrue(all(ours[r][c] == bool(made.matrix[r][c])
                            for r in range(n) for c in range(n) if fixed[r][c]))

    def test_console_drawing_has_every_row(self):
        grid = qr.encode(LINK)
        text = qr.to_text(grid)
        self.assertEqual(len(text.splitlines()), (len(grid) + 4 + 1) // 2)


class TestReadingPictures(unittest.TestCase):
    def setUp(self):
        self.app = _app()
        self.grid = qr.encode(LINK, "M")

    def test_camera_like_pictures(self):
        cases = [dict(size=300), dict(size=220, angle=30), dict(size=300, angle=-40, noise=12),
                 dict(size=300, tilt=0.3, angle=10), dict(size=380, tilt=0.2, angle=-20, blur=2),
                 dict(size=300, angle=90), dict(size=260, angle=180, tilt=0.1)]
        for i, case in enumerate(cases):
            _img, raw, w, h, stride = camera_shot(self.grid, seed=i, **case)
            started = time.time()
            self.assertEqual(qr.decode_gray(raw, w, h, stride), LINK, case)
            self.assertLess(time.time() - started, 1.5, case)

    def test_nothing_there_and_light_on_dark(self):
        _img, raw, w, h, stride = camera_shot([[False] * 21 for _ in range(21)], size=0)
        self.assertIsNone(qr.decode_gray(raw, w, h, stride, thorough=True))
        _img, raw, w, h, stride = camera_shot(self.grid, size=300, seed=3)
        inverted = bytes(255 - b for b in raw)              # light modules on a dark screen
        self.assertIsNone(qr.decode_gray(inverted, w, h, stride))        # the quick way doesn't try
        self.assertEqual(qr.decode_gray(inverted, w, h, stride, thorough=True), LINK)


class TestLink(unittest.TestCase):
    def test_link_round_trip_and_refusals(self):
        found = net.parse_hub_link(LINK)
        self.assertEqual(found["addresses"], ["192.168.1.23", "100.101.102.103"])
        self.assertEqual((found["port"], found["token"], found["name"]), (8080, "Zk3n9xQ_2pLm7VtR", "Prometheus"))
        odd = net.hub_link(["10.0.0.2"], 9000, "a&b=c/d", "Hub & co")
        self.assertEqual(net.parse_hub_link(odd)["token"], "a&b=c/d")
        for bad in ("", "hello", "https://example.com", "prometheus://hub?a=1.2.3.4",
                    "prometheus://hub?t=x", "prometheus://other?a=1.2.3.4&t=x", "prometheus://hub?a=1&t=x&p=99999"):
            self.assertIsNone(net.parse_hub_link(bad), bad)

    def test_tailscale_addresses_count_as_over_the_internet(self):
        self.assertEqual(net.kind("100.101.102.103"), "internet")
        self.assertEqual(net.kind("100.64.0.1"), "internet")
        self.assertEqual(net.kind("100.128.0.1"), "other")          # just outside Tailscale's range
        self.assertEqual(net.kind("192.168.1.2"), "wifi")
        self.assertEqual(net.kind("10.1.2.3"), "wifi")
        self.assertTrue(all(isinstance(a, str) for a in net.local_addresses()))


class TestPhoneScans(unittest.TestCase):
    def setUp(self):
        from test_hub import FakeBrain, _free_port
        from core.hub.server import HubServer, HubState
        from core.hub.store import HubLog, Walkie
        self.app = _app()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.state = HubState("secret-token", FakeBrain(), walkie=Walkie(self.tmp / "w.json"),
                              log=HubLog(self.tmp / "l.json"))
        self.port = _free_port()
        self.server = HubServer(self.state, "127.0.0.1", self.port)
        self.assertTrue(self.server.start(), self.server.error)
        self.addCleanup(self.server.stop)
        from phone.bridge import PhoneBridge
        self.phone = PhoneBridge(folder=self.tmp / "phone")
        self.addCleanup(self.phone._poll_timer.stop)

    def link(self, addresses):
        return net.hub_link(addresses, self.port, "secret-token", "Prometheus")

    def test_a_dead_address_falls_through_to_the_next_one(self):
        # the first address can't be reached (as the WiFi one away from home)
        self.assertTrue(self.phone.useLink(self.link(["nohub.invalid", "127.0.0.1"])))
        self.assertTrue(_pump(self.app, 10, lambda: self.phone.connected), self.phone.status)
        self.assertEqual(self.phone.host, "127.0.0.1")                 # remembered for next time
        self.assertEqual(self.phone.addresses, ["nohub.invalid", "127.0.0.1"])
        self.assertFalse(self.phone.useLink("not a hub link"))

    def test_a_photo_and_a_pasted_link(self):
        from PySide6.QtGui import QGuiApplication
        img, *_ = camera_shot(qr.encode(self.link(["127.0.0.1"])), size=320, angle=15, seed=5)
        photo = self.tmp / "code.png"
        img.save(str(photo))
        self.phone.scanFile(str(photo))
        self.assertTrue(_pump(self.app, 10, lambda: self.phone.connected), self.phone.scanWords)
        self.assertEqual(self.phone.token, "secret-token")
        # a 12-megapixel photo with the code small in it: read at a bigger size
        big, *_ = camera_shot(qr.encode(self.link(["127.0.0.1"])), size=220, angle=-6, seed=8, w=4000, h=3000)
        photo_big = self.tmp / "big.jpg"
        big.save(str(photo_big), "JPG", 85)
        self.phone._scan_words = ""
        self.phone.scanFile(str(photo_big))
        self.assertTrue(_pump(self.app, 30, lambda: self.phone.scanWords.startswith(("Found", "No code"))))
        self.assertTrue(self.phone.scanWords.startswith("Found"), self.phone.scanWords)
        # a photo with no code says so
        blank = self.tmp / "blank.png"
        camera_shot([[False] * 21 for _ in range(21)], size=0)[0].save(str(blank))
        self.phone.scanFile(str(blank))
        self.assertTrue(_pump(self.app, 10, lambda: "No code" in self.phone.scanWords))
        # copied from another camera app
        QGuiApplication.clipboard().setText("hello")
        self.assertFalse(self.phone.pasteLink())
        self.assertIn("isn't the Hub link", self.phone.scanWords)
        QGuiApplication.clipboard().setText(self.link(["127.0.0.1"]).replace("8080", "8080"))
        self.assertTrue(self.phone.pasteLink())

    def test_the_camera_page_reads_its_video_feed(self):
        try:
            from PySide6.QtMultimedia import QVideoFrame
        except ImportError:
            self.skipTest("Qt Multimedia isn't installed here")
        from PySide6.QtGui import QImage
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QUrl
        engine = QQmlApplicationEngine()
        engine.load(QUrl.fromLocalFile(str(APP / "phone" / "qml" / "App.qml")))
        root = engine.rootObjects()[0]
        self.addCleanup(engine.deleteLater)
        root.setProperty("bridge", self.phone)
        root.openScanner()
        scanner = root.findChild(object, "scanner")
        loader = root.findChild(object, "cameraLoader")
        self.assertTrue(_pump(self.app, 5, lambda: loader.property("item") is not None))
        grey, *_ = camera_shot(qr.encode(self.link(["127.0.0.1"])), size=320, angle=-12, tilt=0.15, seed=6)
        frame = QVideoFrame(grey.convertToFormat(QImage.Format_RGB32))
        sink = loader.property("item").property("videoSink")
        end = time.time() + 10
        while scanner.property("visible") and time.time() < end:
            sink.setVideoFrame(frame)                     # what the camera would deliver
            self.app.processEvents()
            time.sleep(0.03)
        self.assertFalse(scanner.property("visible"))     # found: the scanner closes itself
        self.assertTrue(_pump(self.app, 10, lambda: self.phone.connected), self.phone.status)


class TestLaptopShowsTheCode(unittest.TestCase):
    def test_the_drawn_code_reads_back(self):
        from PySide6.QtGui import QImage
        from ui.qr_view import QrView
        _app()
        view = QrView(220)
        view.set_text(LINK)
        shot = view.grab().toImage().convertToFormat(QImage.Format_Grayscale8)
        raw = bytes(shot.constBits())[:shot.bytesPerLine() * shot.height()]
        self.assertEqual(qr.decode_gray(raw, shot.width(), shot.height(), shot.bytesPerLine()), LINK)

    def test_wrong_tokens_from_one_address_are_held_off(self):
        from core.hub.server import WRONG_TOKENS, HubState
        state = HubState("t")
        for _ in range(WRONG_TOKENS):
            self.assertFalse(state.too_many_wrong("1.2.3.4"))
            state.wrong_token("1.2.3.4")
        self.assertTrue(state.too_many_wrong("1.2.3.4"))
        self.assertFalse(state.too_many_wrong("1.2.3.5"))


if __name__ == "__main__":
    unittest.main()
