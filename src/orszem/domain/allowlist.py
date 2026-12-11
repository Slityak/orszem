"""SSRF-védelem (ADR-0005): milyen URL-t szabad a rendszernek megszólítania."""

import ipaddress
import re
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

Resolver = Callable[[str], Iterable[str]]


class TargetNotAllowedError(ValueError):
    """A cél URL nem monitorozható / nem hívható."""


def system_resolver(host: str) -> list[str]:
    """Az éles feloldó; a domain-függvény paraméterként kapja, így I/O nélkül tesztelhető."""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return []
    return [str(info[4][0]) for info in infos]


def _is_public(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def validate_target(url: str, allowlist_pattern: str, resolve: Resolver) -> None:
    """Kivételt dob, ha az URL nem engedélyezett.

    1. Csak http/https séma, hosttal.
    2. Ha a host teljesen illeszkedik az allowlist-regexre, engedélyezett (így érhetők el
       a clusteren belüli, privát IP-jű célok).
    3. Egyébként a host – vagy minden cím, amire feloldódik – publikus kell legyen:
       privát, loopback, link-local (pl. a 169.254.169.254 metaadat-végpont) tiltott.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise TargetNotAllowedError("csak http és https séma engedélyezett")
    host = parts.hostname
    if not host:
        raise TargetNotAllowedError("az URL-ből hiányzik a host")

    if allowlist_pattern and re.fullmatch(allowlist_pattern, host):
        return

    try:
        ipaddress.ip_address(host)
    except ValueError:
        addresses = list(resolve(host))
    else:
        addresses = [host]

    blocked = [address for address in addresses if not _is_public(address)]
    if blocked:
        raise TargetNotAllowedError(
            f"a(z) {host} host nem publikus címre mutat, és nincs az allowlistben"
        )
