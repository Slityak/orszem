from collections.abc import Callable

import pytest

from orszem.domain.allowlist import TargetNotAllowedError, validate_target

ALLOWLIST = r"^(demo-target|webhook-sink)$"


def resolver(mapping: dict[str, list[str]]) -> Callable[[str], list[str]]:
    return lambda host: mapping.get(host, [])


NO_DNS = resolver({})


@pytest.mark.parametrize(
    "url",
    [
        "http://10.0.0.5/",
        "http://192.168.1.1:8080/admin",
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fd00::1]/",
        "http://0.0.0.0/",
    ],
)
def test_private_and_local_ip_literals_are_blocked(url: str) -> None:
    with pytest.raises(TargetNotAllowedError):
        validate_target(url, ALLOWLIST, NO_DNS)


def test_hostname_resolving_to_private_address_is_blocked() -> None:
    resolve = resolver({"intranet.example.com": ["10.1.2.3"]})
    with pytest.raises(TargetNotAllowedError):
        validate_target("http://intranet.example.com/", ALLOWLIST, resolve)


def test_hostname_with_any_private_address_is_blocked() -> None:
    resolve = resolver({"mixed.example.com": ["93.184.216.34", "127.0.0.1"]})
    with pytest.raises(TargetNotAllowedError):
        validate_target("http://mixed.example.com/", ALLOWLIST, resolve)


def test_allowlisted_host_is_allowed_even_on_private_address() -> None:
    resolve = resolver({"demo-target": ["172.18.0.5"]})
    validate_target("http://demo-target:8000/", ALLOWLIST, resolve)


def test_allowlist_requires_full_match() -> None:
    resolve = resolver({"demo-target.evil.example": ["10.0.0.1"]})
    with pytest.raises(TargetNotAllowedError):
        validate_target("http://demo-target.evil.example/", ALLOWLIST, resolve)


def test_public_address_is_allowed_without_allowlist() -> None:
    validate_target("https://93.184.216.34/", "", NO_DNS)
    validate_target("https://example.com/", "", resolver({"example.com": ["93.184.216.34"]}))


def test_empty_allowlist_does_not_allow_private_hosts() -> None:
    with pytest.raises(TargetNotAllowedError):
        validate_target("http://demo-target/", "", resolver({"demo-target": ["172.18.0.5"]}))


@pytest.mark.parametrize("url", ["ftp://example.com/", "file:///etc/passwd", "gopher://x/", "x"])
def test_non_http_schemes_are_blocked(url: str) -> None:
    with pytest.raises(TargetNotAllowedError, match="séma"):
        validate_target(url, ALLOWLIST, NO_DNS)


def test_missing_host_is_blocked() -> None:
    with pytest.raises(TargetNotAllowedError, match="host"):
        validate_target("http:///path", ALLOWLIST, NO_DNS)
