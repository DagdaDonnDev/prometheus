"""This computer's addresses on the WiFi (what the phone types in)."""

import socket
from typing import List


def local_addresses() -> List[str]:
    """
    The IPv4 addresses other devices on the network can reach, best first.
    Step 1: the one the computer would route out on (a UDP "connect" sends nothing,
            so it works with no internet at all).
    Step 2: any others the host name resolves to (not loopback).
    """
    found = []
    for probe in ("10.255.255.255", "192.168.255.255", "8.8.8.8"):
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
    return found


def best_address() -> str:
    found = local_addresses()
    return found[0] if found else "127.0.0.1"
