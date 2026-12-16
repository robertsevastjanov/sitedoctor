"""What SiteDoctor is allowed to contact.

By default only public internet addresses. Private, loopback, link-local (incl. cloud metadata 169.254.169.254),
shared, reserved and multicast addresses are refused, for the target, for every redirect hop and for every link:
otherwise any public site could redirect the tool into the user's home or office network (SSRF).
Checking a local server needs an explicit choice: `--allow-private`.

Every connection is made to the address that was checked (pinned), not re-resolved, so a name cannot switch to a
private address between the check and the request (DNS rebinding of the target).
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_URL = 2000


class UnsafeTarget(OSError):
    """Refused by policy. An OSError on purpose: any code path that catches network errors also stops here."""


def normalise_url(raw: str) -> str:
    """Validate user input before any network traffic. Raises ValueError with a sentence a person can act on."""
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("enter one web address")
    if len(raw) > MAX_URL:
        raise ValueError(f"the address is longer than {MAX_URL} characters")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in raw):
        raise ValueError("the address contains spaces or control characters")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise ValueError("only http:// and https:// addresses can be checked")
    if parts.username is not None or parts.password is not None:
        raise ValueError("addresses with a user name or password are not accepted")
    if not parts.hostname:
        raise ValueError("the address has no host name")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("the port number is not valid") from None
    if port == 0:
        raise ValueError("the port number is not valid")
    return raw


def is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%", 1)[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


@dataclass(frozen=True)
class NetworkPolicy:
    allow_private: bool = False
    resolver: object = socket.getaddrinfo

    def blocked(self, addresses) -> list[str]:
        return [] if self.allow_private else [a for a in addresses if not is_public(a)]

    def resolve(self, host: str, port: int) -> list[str]:
        """All addresses of host, every one approved, or raise UnsafeTarget / socket.gaierror."""
        infos = self.resolver(host, port, proto=socket.IPPROTO_TCP)
        addresses = list(dict.fromkeys(i[4][0] for i in infos))
        bad = self.blocked(addresses)
        if bad:  # a name with any private address is refused as a whole (mixed answers are a rebinding trick)
            raise UnsafeTarget(f"{host} points to a private or local address ({bad[0]})")
        return addresses

    def connect(self, host: str, port: int, timeout: float) -> socket.socket:
        """Connect to the approved addresses only, in order (like the system does), never re-resolving."""
        last: OSError | None = None
        for ip in self.resolve(host, port):
            try:
                return socket.create_connection((ip, port), timeout=timeout)
            except OSError as exc:
                last = exc
        raise last or OSError(f"no address for {host}")


PUBLIC_ONLY = NetworkPolicy()
LOCAL_ALLOWED = NetworkPolicy(allow_private=True)
