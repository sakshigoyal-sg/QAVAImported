"""
Outbound URL validation for server-side requests to user-supplied URLs
(job-completion webhooks, Slack/Jira plugin config, Jira export).

The previous check (app.py::_validate_webhook_url) only rejected literal
private IPs and was applied on one route of seven. A hostname that resolves
to 127.0.0.1, 169.254.169.254 (cloud metadata) or a 10.x address passed. This
module resolves the hostname and rejects the URL if ANY resolved address is
non-public.

Known limitation: the check happens before the request, so a DNS record that
changes between the check and the connection (DNS rebinding) is not covered.
Redirects are not followed by the callers (httpx's default), so a public URL
can't bounce the request to an internal one.
"""
import ipaddress
import socket
from typing import Optional
from urllib.parse import urlparse

_ALLOWED_SCHEMES = {"https", "http"}
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal",
                      "metadata", "instance-data"}


class UnsafeURLError(ValueError):
    pass


def _is_public(addr: ipaddress._BaseAddress) -> bool:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return not (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_multicast or addr.is_reserved or addr.is_unspecified)


def validate_outbound_url(url: str, *, resolve: bool = True, label: str = "URL") -> str:
    """Return the URL unchanged if it is safe to request, else raise
    UnsafeURLError with a user-facing message."""
    url = (url or "").strip()
    try:
        parsed = urlparse(url)
    except Exception:
        raise UnsafeURLError(f"Invalid {label}.")
    if parsed.scheme not in _ALLOWED_SCHEMES:
        raise UnsafeURLError(f"{label} must use http or https.")
    if parsed.username or parsed.password:
        raise UnsafeURLError(f"{label} must not contain credentials.")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURLError(f"Invalid {label}.")
    if host in _BLOCKED_HOSTNAMES or host.endswith(".localhost") or host.endswith(".internal"):
        raise UnsafeURLError(f"{label} cannot target an internal host.")

    literal: Optional[ipaddress._BaseAddress] = None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        pass
    if literal is not None:
        if not _is_public(literal):
            raise UnsafeURLError(f"{label} targets a private or internal address.")
        return url
    if not resolve:
        return url
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, ValueError):
        raise UnsafeURLError(f"{label} host could not be resolved.")
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            raise UnsafeURLError(f"{label} resolved to an unrecognised address.")
        if not _is_public(addr):
            raise UnsafeURLError(f"{label} resolves to a private or internal address.")
    return url
