"""
The phone finding the Hub when the laptop's address has changed (a phone's hotspot,
another router), and the laptop saying when Windows calls its network Public.
Hubs here listen on different loopback addresses (127.0.0.x) of one test port.
"""

import base64
import http.server
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "tests"))

from core.hub import net  # noqa: E402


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


class TestWhereToLook(unittest.TestCase):
    def test_wifi_and_hotspot_yes_mobile_data_and_vpn_no(self):
        hosts = net.look_on([("192.168.43.1", 24, "swlan0"),          # the phone's own hotspot
                             ("10.120.4.7", 8, "rmnet_data0"),        # mobile data
                             ("100.70.1.2", 10, "tun0"),              # Tailscale
                             ("127.0.0.1", 8, "lo")])
        self.assertEqual(len(hosts), 253)
        self.assertEqual(hosts[0], "192.168.43.2")                  # nearest first
        self.assertNotIn("192.168.43.1", hosts)                      # not itself
        self.assertTrue(all(h.startswith("192.168.43.") for h in hosts))

    def test_big_networks_only_around_us_and_small_ones_whole(self):
        hosts = net.look_on([("10.0.5.20", 16, "wlan0")])
        self.assertEqual(len(hosts), 253)
        self.assertTrue(all(h.startswith("10.0.5.") for h in hosts))
        self.assertEqual(len(net.look_on([("192.168.1.5", 28, "wlan0")])), 13)
        self.assertEqual(net.look_on([("8.8.8.8", 24, "wlan0")]), [])           # not a private network
        many = [(f"192.168.{i}.5", 24, "wlan0") for i in range(6)]
        self.assertEqual(len(net.look_on(many)), 253 * net.MAX_NETWORKS)


class _NotAHub(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404)
        self.end_headers()

    def log_message(self, *a):
        pass


class Hubs(unittest.TestCase):
    """A port shared by: a real Hub (127.0.0.1), a Hub with another token (127.0.0.4),
    a second real Hub named differently (127.0.0.5), and a web server that isn't a Hub
    (127.0.0.2)."""

    def setUp(self):
        from test_hub import FakeBrain, _free_port
        from core.hub.server import HubServer, HubState
        from core.hub.store import HubLog, Walkie
        self.app = _app()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.port = _free_port()

        def hub(address, token, name):
            state = HubState(token, FakeBrain(), name=name, walkie=Walkie(self.tmp / f"w{address}.json"),
                             log=HubLog(self.tmp / f"l{address}.json"))
            server = HubServer(state, address, self.port)
            self.assertTrue(server.start(), server.error)
            self.addCleanup(server.stop)
        hub("127.0.0.1", "secret-token", "Laptop")
        hub("127.0.0.4", "someone-elses", "Laptop")
        hub("127.0.0.5", "secret-token", "Pi")
        web = http.server.HTTPServer(("127.0.0.2", self.port), _NotAHub)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.shutdown)


class TestFindHub(Hubs):
    def test_finds_the_one_that_takes_our_token_and_prefers_its_name(self):
        candidates = ["127.0.0.2", "127.0.0.3", "127.0.0.4", "127.0.0.5", "127.0.0.1"]
        self.assertEqual(net.find_hub(candidates, self.port, "secret-token", "Laptop"), "127.0.0.1")
        self.assertEqual(net.find_hub(candidates, self.port, "secret-token", "Pi"), "127.0.0.5")
        self.assertIn(net.find_hub(candidates, self.port, "secret-token", "Gone"), ("127.0.0.5", "127.0.0.1"))
        self.assertIsNone(net.find_hub(candidates[:4], self.port, "wrong"))
        self.assertIsNone(net.find_hub(candidates, self.port, ""))           # no token, no looking

    def test_the_phone_finds_the_laptop_at_its_new_address(self):
        from phone.bridge import PhoneBridge
        phone = PhoneBridge(folder=self.tmp / "phone")
        self.addCleanup(phone._poll_timer.stop)
        with mock.patch.object(PhoneBridge, "_search_candidates",
                               lambda self: ["127.0.0.2", "127.0.0.4", "127.0.0.1"]):
            # scanned at home: an address that doesn't exist on this network
            phone.useLink(net.hub_link(["home-laptop.invalid"], self.port, "secret-token", "Laptop"))
            self.assertTrue(_pump(self.app, 15, lambda: phone.connected), phone.status)
        self.assertEqual(phone.host, "127.0.0.1")
        self.assertEqual(phone.addresses[0], "127.0.0.1")
        self.assertIn("home-laptop.invalid", phone.addresses)                 # kept for when it's home
        self.assertIn("Found the Hub", phone.scanWords)

    def test_not_found_backs_off_and_find_button_needs_a_token(self):
        from phone.bridge import SEARCH_EVERY, PhoneBridge
        phone = PhoneBridge(folder=self.tmp / "phone2")
        self.addCleanup(phone._poll_timer.stop)
        phone.findHub()
        self.assertIn("Scan the Hub's code first", phone.scanWords)
        with mock.patch.object(PhoneBridge, "_search_candidates", lambda self: ["127.0.0.3"]):
            phone.save("gone.invalid", self.port, "secret-token", "sam")
            self.assertTrue(_pump(self.app, 10, lambda: phone._search_gap > SEARCH_EVERY))
            self.assertGreater(phone._next_search, time.time())
            self.assertFalse(phone.connected)
            # only the token (no address): Find the Hub still looks
            phone._settings["host"] = ""
            with mock.patch.object(PhoneBridge, "_search_candidates", lambda self: ["127.0.0.1"]):
                phone.findHub()
                self.assertTrue(_pump(self.app, 10, lambda: phone.connected), phone.status)


def _free_udp() -> int:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class TestTheHubSaysWhereItIs(Hubs):
    """The phone hosting the hotspot can't list its own networks: the Hub announces itself."""

    def test_heard_on_the_network(self):
        port = _free_udp()
        ear = net.Listener(port).start()
        self.addCleanup(ear.stop)
        time.sleep(0.2)
        mouth = net.Announcer("Laptop", 8080, targets=[("", "127.0.0.1")], every=0.1, to=port).start()
        self.addCleanup(mouth.stop)
        self.assertTrue(_pump(self.app, 5, lambda: ear.heard()))
        self.assertEqual(ear.heard()[0], ("127.0.0.1", 8080, "Laptop"))
        self.assertIsNone(net.read_announcement(b"not json"))
        self.assertIsNone(net.read_announcement(b'{"app": "other", "port": 1}'))
        self.assertEqual(net.broadcast_targets(["192.168.43.17", "100.70.1.2"]),
                         [("192.168.43.17", "192.168.43.255"), ("", "255.255.255.255")])

    def test_the_phone_connects_to_what_it_hears_with_nothing_to_knock_on(self):
        from phone.bridge import PhoneBridge
        port = _free_udp()
        with mock.patch.object(net, "ANNOUNCE_PORT", port), \
                mock.patch.object(PhoneBridge, "_search_candidates", lambda self: []):   # Android saw no networks
            phone = PhoneBridge(folder=self.tmp / "phone3")
            self.addCleanup(phone._poll_timer.stop)
            phone.start()
            self.addCleanup(lambda: phone._listener and phone._listener.stop())
            time.sleep(0.2)
            # scanned at home; now the laptop is on this phone's hotspot with a new address
            phone.useLink(net.hub_link(["home-laptop.invalid"], 9, "secret-token", "Laptop"))
            self.assertTrue(_pump(self.app, 6, lambda: "doesn't answer yet" in phone.scanWords or phone.connected),
                            phone.status)
            self.assertFalse(phone.connected)                           # nothing heard yet, nothing to knock on
            phone.findHub()                                             # Settings › Find the Hub on this network
            self.assertTrue(_pump(self.app, 6, lambda: "No Hub found" in phone.scanWords))   # (was stuck on "Looking…")
            mouth = net.Announcer("Laptop", self.port, targets=[("", "127.0.0.1")], every=0.2, to=port).start()
            self.addCleanup(mouth.stop)
            self.assertTrue(_pump(self.app, 10, lambda: phone.connected), phone.status)
        self.assertEqual((phone.host, phone.port), ("127.0.0.1", self.port))      # its port came with it


class TestPublicNetwork(unittest.TestCase):
    def test_profiles_and_the_private_command(self):
        one = net.parse_profiles('{"Name":"Sam\'s Pixel","InterfaceAlias":"Wi-Fi","Category":"Public"}')
        self.assertEqual(one, [{"name": "Sam's Pixel", "alias": "Wi-Fi", "category": "Public"}])
        many = net.parse_profiles('[{"Name":"Home","InterfaceAlias":"Ethernet","NetworkCategory":1},'
                                  '{"Name":"Hotspot","InterfaceAlias":"Wi-Fi 2","NetworkCategory":0}]')
        self.assertEqual([p["category"] for p in many], ["Private", "Public"])
        self.assertEqual(net.parse_profiles("not json"), [])
        cmd = net.make_private_command("Wi-Fi 'odd' name")
        encoded = cmd[-1].split("'-EncodedCommand','")[1].rstrip("'")
        inner = base64.b64decode(encoded).decode("utf-16-le")
        self.assertEqual(inner, "Set-NetConnectionProfile -InterfaceAlias 'Wi-Fi ''odd'' name' "
                                "-NetworkCategory Private")
        self.assertIn("-Verb RunAs", cmd[-1])
        if os.name != "nt":
            self.assertEqual(net.public_networks(), [])

    def test_settings_shows_the_warning_and_the_fix(self):
        from core.app.config import Config
        from core.you.memory import Memory
        from ui.dialogs.settings_dialog import SettingsDialog
        app = _app()
        public = [{"name": "Sam's Pixel", "alias": "Wi-Fi", "category": "Public"}]
        with mock.patch.object(net, "public_networks", return_value=public), \
                mock.patch.object(net, "make_private", return_value="") as made:
            dialog = SettingsDialog(Config(), Memory())
            self.assertTrue(_pump(app, 5, lambda: not dialog._hub_public.isHidden()))
            self.assertIn("Sam's Pixel", dialog._hub_public_words.text())
            net.public_networks.return_value = []                 # after the change: none Public
            dialog._hub_private_btn.click()
            self.assertTrue(_pump(app, 5, lambda: dialog._hub_public.isHidden()))
            made.assert_called_once_with("Wi-Fi")


if __name__ == "__main__":
    unittest.main()
