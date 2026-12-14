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
