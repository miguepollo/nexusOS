from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlparse

from app.core.errors import ApiError

LOCAL_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)
BLOCKED_DIAGNOSTIC_IPS = {"169.254.169.254"}
HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")


def _network(value: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    try:
        return ipaddress.ip_network(value, strict=False)
    except ValueError as exc:
        raise ApiError(400, "invalid_network", "Enter a valid CIDR range.") from exc


def network_is_local(network: ipaddress.IPv4Network | ipaddress.IPv6Network) -> bool:
    return any(network.subnet_of(local) for local in LOCAL_NETWORKS if network.version == local.version)


def is_local_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return any(address in network for network in LOCAL_NETWORKS)


def validate_allow_cidr(value: str) -> str:
    network = _network(value.strip())
    if not network_is_local(network):
        raise ApiError(
            400,
            "out_of_scope",
            "Allowlists can contain only private, loopback, or link-local ranges.",
        )
    return str(network)


def assert_discover_cidr(cidr: str, allowlist: list[str]) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    network = _network(cidr.strip())
    if not network_is_local(network):
        raise ApiError(
            400,
            "out_of_scope",
            "Discovery is limited to private, loopback, and link-local ranges.",
        )
    minimum = 24 if network.version == 4 else 120
    if network.prefixlen < minimum or network.num_addresses > 256:
        raise ApiError(
            400,
            "range_too_large",
            "Discovery is limited to 256 addresses (/24 IPv4 or /120 IPv6).",
        )
    if not allowlist:
        raise ApiError(400, "allowlist_empty", "Configure a private allowlist before discovery.")
    allowed = [_network(item) for item in allowlist]
    if not any(network.subnet_of(item) for item in allowed):
        raise ApiError(400, "out_of_scope", "That range is outside the configured allowlist.")
    return network


def assert_diagnose_ip(value: str, allowlist: list[str]) -> str:
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError as exc:
        raise ApiError(
            400,
            "invalid_address",
            "Diagnostics accept an IP address, not a hostname.",
        ) from exc
    if str(address) in BLOCKED_DIAGNOSTIC_IPS or not is_local_ip(str(address)):
        raise ApiError(
            400,
            "out_of_scope",
            "Diagnostics accept only private, loopback, or link-local addresses.",
        )
    if not allowlist:
        raise ApiError(400, "allowlist_empty", "Configure a private allowlist before running a diagnostic.")
    allowed = [_network(item) for item in allowlist]
    if not any(address in network for network in allowed):
        raise ApiError(400, "out_of_scope", "That address is outside the configured allowlist.")
    return str(address)


def validate_target_host(host: str) -> str:
    value = host.strip()
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        if not HOSTNAME_RE.fullmatch(value):
            raise ApiError(400, "invalid_target", "Enter a hostname or IP address.")
        return value
    if (
        address.is_multicast
        or address.is_unspecified
        or address.is_link_local
        or address.is_reserved
        or str(address) in BLOCKED_DIAGNOSTIC_IPS
    ):
        raise ApiError(400, "invalid_target", "That address cannot be used as a connectivity target.")
    return str(address)


def assert_local_http_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ApiError(400, "invalid_url", "Enter an http:// or https:// URL.")
    host = parsed.hostname
    if host in {"localhost"}:
        return url.rstrip("/")
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ApiError(
            400,
            "invalid_url",
            "This URL must use localhost or a private IP address.",
        ) from exc
    if not is_local_ip(str(address)) or str(address) in BLOCKED_DIAGNOSTIC_IPS:
        raise ApiError(400, "invalid_url", "This URL must use localhost or a private IP address.")
    return url.rstrip("/")
