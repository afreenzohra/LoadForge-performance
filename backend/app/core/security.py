"""Input hardening: URL validation, SSRF protection and secret redaction."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

SENSITIVE_HEADERS = {"authorization", "proxy-authorization", "cookie", "set-cookie", "x-api-key", "x-auth-token", "api-key"}
SENSITIVE_HINTS = ("token", "secret", "password", "apikey", "api-key", "api_key")
FORBIDDEN_HEADERS = {"host", "content-length", "connection", "transfer-encoding"}

BLOCKED_NETWORKS = [
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
    "100.64.0.0/10", "0.0.0.0/8", "::1/128", "fc00::/7", "fe80::/10", "::/128",
]


class TargetNotAllowed(ValueError):
    """Raised when a URL fails validation or SSRF checks."""


def is_sensitive_header(name: str) -> bool:
    n = name.lower()
    return n in SENSITIVE_HEADERS or any(h in n for h in SENSITIVE_HINTS)


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: ("***" if is_sensitive_header(k) else v) for k, v in headers.items()}


def _is_blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified)


def resolve_host(host: str) -> list[ipaddress._BaseAddress]:
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise TargetNotAllowed(f"Cannot resolve host '{host}'") from exc
    return list({ipaddress.ip_address(i[4][0]) for i in infos})


def validate_target_url(url: str, *, allowed_schemes: tuple[str, ...], allow_private: bool) -> dict:
    """Validate a target URL and return {'host', 'is_private'}.

    Rejects non-http(s)/ws(s) schemes, embedded credentials and (by default) any host
    that resolves to a loopback/private/link-local/reserved address.
    """
    if not url or len(url) > 2048:
        raise TargetNotAllowed("URL is empty or too long")
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in allowed_schemes:
        raise TargetNotAllowed(f"URL scheme must be one of: {', '.join(allowed_schemes)}")
    if not parsed.hostname:
        raise TargetNotAllowed("URL has no host")
    if parsed.username or parsed.password:
        raise TargetNotAllowed("Credentials inside the URL are not allowed; use the Authentication section")
    host = parsed.hostname
    is_private = host.lower() in {"localhost", "localhost.localdomain"} or host.lower().endswith(".localhost")
    if not is_private:
        ips = resolve_host(host)
        is_private = any(_is_blocked_ip(ip) for ip in ips)
    if is_private and not allow_private:
        raise TargetNotAllowed(
            "Target resolves to localhost/private network, which is blocked by default (SSRF protection). "
            "Set ALLOW_PRIVATE_TARGETS=true on the server to test internal systems."
        )
    return {"host": host, "is_private": is_private}


def validate_headers(headers: dict[str, str]) -> None:
    for k, v in headers.items():
        if not k or any(c in k for c in " :\r\n\t") or "\r" in v or "\n" in v:
            raise ValueError(f"Invalid header name/value: {k!r}")
        if k.lower() in FORBIDDEN_HEADERS:
            raise ValueError(f"Header '{k}' cannot be set manually")
