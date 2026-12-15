"""
This computer's addresses (what the phone needs), and the Hub link the QR code carries.

Two ways to reach the Hub:
  - the same WiFi: a private address such as 192.168.1.23
  - over the internet: Tailscale (a free app on both devices that joins them into one
    private, encrypted network). Its addresses are 100.64.0.0–100.127.255.255; the Hub
    finds its own one with the same no-packets trick as the WiFi one.
The phone keeps every address from the code and uses whichever answers.
"""

import ipaddress
import socket
from typing import Dict, List, Optional
from urllib.parse import parse_qs, quote, urlsplit

# 100.100.100.100 is Tailscale's own address inside its network: a route to it exists
# only while Tailscale is running, so "connecting" to it shows our Tailscale address.
TAILSCALE_PROBE = "100.100.100.100"
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
SCHEME = "prometheus"


def local_addresses() -> List[str]:
    """
    The IPv4 addresses other devices on the network can reach, best first.
    Step 1: the one the computer would route out on (a UDP "connect" sends nothing,
            so it works with no internet at all).
    Step 2: any others the host name resolves to (not loopback).
    """
    found = []
    for probe in ("10.255.255.255", "192.168.255.255", "8.8.8.8", TAILSCALE_PROBE):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((probe, 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127.") and ip not in found:
                found.append(ip)
        except OSError:
            pass
        finally:
            s.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in found:
                found.append(ip)
    except OSError:
        pass
    # WiFi first, Tailscale after (the phone tries them in this order)
    return sorted(found, key=lambda ip: kind(ip) == "internet")


def kind(ip: str) -> str:
    """"wifi" (a private address), "internet" (Tailscale) or "other"."""
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return "other"                       # a host name: whatever it points at
    if addr in TAILSCALE_NET:
        return "internet"
    return "wifi" if addr.is_private else "other"


def hub_link(addresses: List[str], port: int, token: str, name: str = "") -> str:
    """
    What the QR code says: prometheus://hub?a=<addresses>&p=<port>&t=<token>[&n=<name>].
    Plain characters only, so any phone camera app can show it and copy it too.
    """
    link = f"{SCHEME}://hub?a={','.join(addresses)}&p={int(port)}&t={quote(token, safe='')}"
    return link + (f"&n={quote(name, safe='')}" if name else "")


def parse_hub_link(text: str) -> Optional[Dict]:
    """The Hub link from a QR code (or pasted) → {addresses, port, token, name}, or None."""
    text = (text or "").strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() != SCHEME or parts.netloc.lower() != "hub":
        return None
    q = parse_qs(parts.query)
    addresses = [a.strip() for a in ",".join(q.get("a", [])).split(",") if a.strip()]
    token = (q.get("t") or [""])[0]
    try:
        port = int((q.get("p") or ["8080"])[0])
    except ValueError:
        return None
    if not addresses or not token or not 0 < port < 65536:
        return None
    return {"addresses": addresses, "port": port, "token": token, "name": (q.get("n") or [""])[0]}


def best_address() -> str:
    found = local_addresses()
    return found[0] if found else "127.0.0.1"


# ── The phone finding the Hub on the network it's on ─────────────────────────────────
#
# The laptop's address changes with the network: a phone's hotspot, a friend's router, the
# router handing out a new one. When none of the saved addresses answer, the phone looks
# on its own networks (WiFi it joined, or the hotspot it is hosting) for a Prometheus Hub
# that takes its token. Only WiFi / hotspot / USB networks are looked on — never mobile
# data (that's the carrier's network) or a VPN.

NOT_LOOKED_ON = ("lo", "rmnet", "ccmni", "pdp", "v4-", "clat", "tun", "ppp", "wwan", "ipsec",
                 "dummy", "docker", "veth", "br-", "virbr", "tailscale", "utun", "zt")
MAX_NETWORKS = 3            # networks looked on at once
CONNECT_TIMEOUT = 0.4       # seconds for each address to take a connection
LOOK_WORKERS = 64


def own_networks() -> List[tuple]:
    """
    (address, prefix length, interface name) for this device's IPv4 networks — standard
    library only: Linux/Android ask each interface (ioctl); elsewhere the routed address
    (prefix 24, no name). The phone adds what Qt's QNetworkInterface sees.
    """
    found = []
    try:
        import fcntl
        import struct
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            for _index, name in socket.if_nameindex():
                packed = struct.pack("256s", name.encode()[:15])
                try:
                    ip = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, packed)[20:24])       # SIOCGIFADDR
                    mask = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x891B, packed)[20:24])     # SIOCGIFNETMASK
                except OSError:
                    continue
                found.append((ip, ipaddress.ip_network(f"0.0.0.0/{mask}").prefixlen, name))
        finally:
            s.close()
    except (ImportError, AttributeError, OSError):
        pass
    if not found:
        found = [(ip, 24, "") for ip in local_addresses()]
    return found


def look_on(networks: List[tuple]) -> List[str]:
    """
    The addresses to try: every other address on each WiFi / hotspot network, at most
    the /24 around this device's own address (a /16 would be 65,000 knocks).
    """
    hosts, seen_nets = [], []
    for ip, prefix, name in networks:
        if name and name.lower().startswith(NOT_LOOKED_ON):
            continue
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if not addr.is_private or addr.is_loopback or addr.is_link_local or addr in TAILSCALE_NET:
            continue
        prefix = prefix if isinstance(prefix, int) and 24 <= prefix <= 30 else 24
        net = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
        if net in seen_nets or len(seen_nets) >= MAX_NETWORKS:
            continue
        seen_nets.append(net)
        # nearest addresses first: a hotspot's own address is usually .1, its guests close by
        mine = int(addr)
        for h in sorted(net.hosts(), key=lambda h: abs(int(h) - mine)):
            if h != addr:
                hosts.append(str(h))
    return hosts


def _answers(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def find_hub(candidates: List[str], port: int, token: str, name: str = "",
             stop=None) -> Optional[str]:
    """
    Step 1: knock on every candidate's port at once (CONNECT_TIMEOUT each)
    Step 2: each that answers: is it Prometheus (/ping)? does it take our token (/status)?
    A Hub with the saved name wins; else the first that takes the token. None if none.
    """
    from concurrent.futures import ThreadPoolExecutor
    from core.hub.client import HubClient, HubError
    if not candidates or not token:
        return None
    with ThreadPoolExecutor(max_workers=LOOK_WORKERS) as pool:
        open_ = [h for h, ok in zip(candidates, pool.map(lambda h: _answers(h, port, CONNECT_TIMEOUT),
                                                          candidates)) if ok]
    best = None
    for host in open_:
        if stop is not None and stop():
            return None
        client = HubClient(host, port, token, timeout=2.0)
        try:
            if client.ping().get("app") != "prometheus":
                continue
            status = client.status()
        except (HubError, ValueError, AttributeError):
            continue
        if not name or status.get("name", "") == name:
            return host
        best = best or host
    return best


# ── Windows: a "Public" network keeps the phone out ──────────────────────────────────
#
# Windows' firewall treats networks it calls Public (a hotspot, a café) more strictly; if
# Prometheus was only allowed on Private networks the phone's requests are dropped without
# a word. The laptop says so, and can switch the network to Private (Windows asks first).

def parse_profiles(text: str) -> List[Dict]:
    """Get-NetConnectionProfile as JSON → [{name, alias, category}] (one object or a list;
    the category as a word, or Windows' number 0 Public / 1 Private / 2 Domain)."""
    import json
    try:
        data = json.loads(text or "null")
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    words = {0: "Public", 1: "Private", 2: "DomainAuthenticated"}
    out = []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        cat = item.get("Category", item.get("NetworkCategory"))
        cat = words.get(cat, cat) if isinstance(cat, int) else str(cat or "")
        out.append({"name": str(item.get("Name") or ""), "alias": str(item.get("InterfaceAlias") or ""),
                    "category": cat})
    return out


def public_networks() -> List[Dict]:
    """The networks this Windows PC is on that it calls Public ([] elsewhere or unknown)."""
    import os
    import subprocess
    if os.name != "nt":
        return []
    from core.app import quiet
    script = ("Get-NetConnectionProfile | Select-Object Name,InterfaceAlias,"
              "@{n='Category';e={[string]$_.NetworkCategory}} | ConvertTo-Json -Compress")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=15, **quiet.tool())
    except (OSError, subprocess.SubprocessError):
        return []
    return [p for p in parse_profiles(done.stdout) if p["category"].lower() == "public"]


def make_private_command(alias: str) -> List[str]:
    """
    The command that asks Windows (its "allow changes?" box) to call this network Private:
    an elevated PowerShell running Set-NetConnectionProfile, its script passed encoded so
    no network name can break the quoting.
    """
    import base64
    inner = f"Set-NetConnectionProfile -InterfaceAlias '{alias.replace(chr(39), chr(39) * 2)}' -NetworkCategory Private"
    encoded = base64.b64encode(inner.encode("utf-16-le")).decode("ascii")
    outer = (f"Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden "
             f"-ArgumentList '-NoProfile','-EncodedCommand','{encoded}'")
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", outer]


def make_private(alias: str) -> str:
    """Run it (Windows asks the person). "" when done, else what went wrong."""
    import subprocess
    from core.app import quiet
    try:
        done = subprocess.run(make_private_command(alias), capture_output=True, text=True,
                              timeout=120, **quiet.tool())
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return (done.stderr or "").strip().splitlines()[-1] if done.returncode else ""


# ── The Hub saying where it is ───────────────────────────────────────────────────────
#
# The phone can't always list its own networks (Android, especially while it hosts the
# hotspot the laptop joined), so looking address by address finds nothing. Instead the Hub
# says where it is: every ANNOUNCE_EVERY seconds a small UDP broadcast on each of its
# networks — {"app": "prometheus", "name": …, "port": …}, no token in it — and the phone
# listens for it. The phone still checks the token over the normal connection, so hearing
# an announcement only says where to knock.

ANNOUNCE_PORT = 47811
ANNOUNCE_EVERY = 2.0
HEARD_FOR = 15.0            # seconds an announcement counts


def announcement(name: str, port: int) -> bytes:
    import json
    return json.dumps({"app": "prometheus", "name": name, "port": int(port)}).encode("utf-8")


def read_announcement(data: bytes) -> Optional[Dict]:
    import json
    try:
        got = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(got, dict) or got.get("app") != "prometheus" or not isinstance(got.get("port"), int):
        return None
    return {"name": str(got.get("name", ""))[:80], "port": got["port"]}


def broadcast_targets(addresses: List[str]) -> List[tuple]:
    """(send from, send to) for each network: its /24's broadcast address from that
    network's own address (Windows sends a plain 255.255.255.255 on one network only),
    then 255.255.255.255 once more for luck. Not over Tailscale (no broadcasts there)."""
    out = []
    for ip in addresses:
        if kind(ip) != "wifi":
            continue
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        out.append((ip, str(net.broadcast_address)))
    out.append(("", "255.255.255.255"))
    return out


class Announcer:
    """The Hub's side: a thread that announces until stopped."""

    def __init__(self, name: str, port: int, targets=None, every: float = ANNOUNCE_EVERY, to: int = None):
        import threading
        self.name, self.port, self.every = name, port, every
        self.to = to or ANNOUNCE_PORT
        self._targets = targets                 # tests: [(from, to), …] — else worked out each time
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="hub-announce")
        self.sent = 0

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    def _run(self):
        packet = announcement(self.name, self.port)
        while not self._stop.is_set():
            targets = self._targets if self._targets is not None else broadcast_targets(local_addresses())
            for source, dest in targets:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    if source:
                        s.bind((source, 0))
                    s.sendto(packet, (dest, self.to))
                    self.sent += 1
                except OSError:
                    pass
                finally:
                    s.close()
            self._stop.wait(self.every)


class Listener:
    """The phone's side: hears announcements; `heard()` = the Hubs heard lately."""

    def __init__(self, port: int = None):
        import threading
        self.port = port or ANNOUNCE_PORT
        self._heard: Dict[str, tuple] = {}         # address → (when, name, port)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.error = ""
        self._thread = threading.Thread(target=self._run, daemon=True, name="hub-listen")

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    def _run(self):
        import time
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            s.bind(("", self.port))
            s.settimeout(1.0)
        except OSError as e:
            self.error = str(e)
            s.close()
            return
        while not self._stop.is_set():
            try:
                data, (ip, _p) = s.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            got = read_announcement(data)
            if got:
                with self._lock:
                    self._heard[ip] = (time.time(), got["name"], got["port"])
        s.close()

    def heard(self, within: float = HEARD_FOR) -> List[tuple]:
        """[(address, port, name)], newest first."""
        import time
        now = time.time()
        with self._lock:
            fresh = [(t, ip, port, name) for ip, (t, name, port) in self._heard.items() if now - t <= within]
        return [(ip, port, name) for t, ip, port, name in sorted(fresh, reverse=True)]
