"""
Outbound URL validation for server-side requests to user-supplied URLs
(job-completion webhooks, Slack/Jira plugin config, Jira export).

The previous check (app.py::_validate_webhook_url) only rejected literal
private IPs and was applied on one route of seven. A hostname that resolves
to 127.0.0.1, 169.254.169.254 (cloud metadata) or a 10.x address passed. This
module resolves the hostname and rejects the URL if ANY resolved address is
non-public.

Redirects are not followed by the callers (httpx's default), so a public URL
can't bounce the request to an internal one.

DNS rebinding (2026-11-05): ``validate_outbound_url`` alone only proves the
hostname was safe *at check time* — nothing stops the hostname re-resolving
to a private/metadata address by the time the HTTP client itself connects.
``resolve_pinned_target`` closes that gap for the handful of call sites that
make the actual outbound request: it does the one DNS resolution itself,
validates every address exactly as above, and hands the caller a URL with
the hostname already substituted for the specific IP that was checked — the
client then physically cannot connect anywhere else. The original hostname
is preserved for the TLS SNI/certificate check and the HTTP ``Host`` header
via the returned ``extra_headers``/``extensions``, so this is transparent to
the remote server and to certificate validation.
"""
import ipaddress
import socket
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse, urlunparse

_ALLOWED_SCHEMES = {"https", "http"}
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal",
                      "metadata", "instance-data"}


class UnsafeURLError(ValueError):
    pass


# NAT64 prefixes embed an IPv4 target (64:ff9b::a9fe:a9fe is 169.254.169.254 on a
# NAT64 network); Python 3.9 reports 64:ff9b::/96 as global, so refuse them outright.
_NAT64_NETS = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))


def _is_public(addr: ipaddress._BaseAddress) -> bool:
    """True only for a globally routable unicast address (VAPT-031).

    An allow-list (``is_global``) rather than the old deny-list of address
    classes: on Python 3.9 100.64.0.0/10 (carrier-grade NAT, which includes the
    100.100.100.200 metadata endpoint some clouds use) is neither private nor
    reserved, so the deny-list let it through. IPv6 forms that embed an IPv4
    address (v4-mapped, 6to4, Teredo) are judged by the embedded address too,
    and NAT64 prefixes are refused."""
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return _is_public(addr.ipv4_mapped)
        if any(addr in net for net in _NAT64_NETS):
            return False
        if addr.sixtofour is not None and not _is_public(addr.sixtofour):
            return False
        if addr.teredo is not None and not all(_is_public(a) for a in addr.teredo):
            return False
    if (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_multicast or addr.is_reserved or addr.is_unspecified):
        return False
    return addr.is_global


def validate_outbound_url(url: str, *, resolve: bool = True, label: str = "URL") -> str:
    """Return the URL unchanged if it is safe to request, else raise
    UnsafeURLError with a user-facing message."""
    url = (url or "").strip()
    try:
        parsed = urlparse(url)
    except Exception as _err:
        raise UnsafeURLError(f"Invalid {label}.") from _err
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
    except (socket.gaierror, UnicodeError, ValueError) as _err:
        raise UnsafeURLError(f"{label} host could not be resolved.") from _err
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError as _err:
            raise UnsafeURLError(f"{label} resolved to an unrecognised address.") from _err
        if not _is_public(addr):
            raise UnsafeURLError(f"{label} resolves to a private or internal address.")
    return url


@dataclass(frozen=True)
class PinnedTarget:
    """What a caller needs to make the actual request without reopening the
    DNS-rebinding gap: connect to ``request_url`` (hostname already
    substituted for the validated IP, when pinning applied), but send
    ``extra_headers``/``extensions`` so the Host header and TLS SNI/cert
    check still use the real hostname."""
    request_url: str
    host: str
    extra_headers: dict = field(default_factory=dict)
    extensions: dict = field(default_factory=dict)


def resolve_pinned_target(url: str, *, resolve: bool = True, label: str = "URL") -> PinnedTarget:
    """Validate ``url`` (same rules as validate_outbound_url) and return a
    PinnedTarget whose request_url connects to the exact IP that was just
    checked, instead of letting the HTTP client re-resolve the hostname at
    connect time. Pass resolve=False only for tests that already stub out
    DNS (mirrors validate_outbound_url's own resolve flag) — the URL is then
    returned unpinned, same as before this function existed.
    """
    # resolve kwarg intentionally not forwarded here: validate_outbound_url's
    # own default (True) applies in production, and tests that monkeypatch it
    # to force resolve=False (to avoid real DNS lookups) keep working.
    validate_outbound_url(url, label=label)

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    try:
        ipaddress.ip_address(host)
        is_literal = True
    except ValueError:
        is_literal = False

    if is_literal or not resolve:
        return PinnedTarget(request_url=url, host=host)

    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, ValueError) as _err:
        raise UnsafeURLError(f"{label} host could not be resolved.") from _err

    pin_ip: Optional[ipaddress._BaseAddress] = None
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError as _err:
            raise UnsafeURLError(f"{label} resolved to an unrecognised address.") from _err
        if not _is_public(addr):
            raise UnsafeURLError(f"{label} resolves to a private or internal address.")
        if pin_ip is None:
            pin_ip = addr
    if pin_ip is None:
        raise UnsafeURLError(f"{label} host could not be resolved.")

    netloc_host = f"[{pin_ip}]" if pin_ip.version == 6 else str(pin_ip)
    netloc = netloc_host if parsed.port is None else f"{netloc_host}:{parsed.port}"
    pinned_url = urlunparse(parsed._replace(netloc=netloc))
    extensions = {"sni_hostname": host} if parsed.scheme == "https" else {}
    host_header = host if parsed.port is None else f"{host}:{parsed.port}"
    return PinnedTarget(request_url=pinned_url, host=host,
                         extra_headers={"Host": host_header}, extensions=extensions)
