"""resolve_pinned_target: closes the DNS-rebinding gap by connecting to the exact IP that was
validated, while preserving the original hostname for the Host header and TLS SNI/cert check."""
import socket

import pytest

from core.url_safety import UnsafeURLError, resolve_pinned_target


def _fake_getaddrinfo(addr):
    return lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, 443))]


def test_literal_ip_is_returned_unpinned():
    pinned = resolve_pinned_target("https://93.184.216.34/hook")
    assert pinned.request_url == "https://93.184.216.34/hook"
    assert pinned.extra_headers == {} and pinned.extensions == {}


def test_hostname_is_substituted_for_the_validated_public_ip(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo("93.184.216.34"))
    pinned = resolve_pinned_target("https://hooks.example.com/a/b?x=1", label="Webhook URL")
    assert pinned.request_url == "https://93.184.216.34/a/b?x=1"
    assert pinned.host == "hooks.example.com"
    assert pinned.extra_headers == {"Host": "hooks.example.com"}
    assert pinned.extensions == {"sni_hostname": "hooks.example.com"}


def test_port_is_preserved_in_the_pinned_url(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo("93.184.216.34"))
    pinned = resolve_pinned_target("https://hooks.example.com:8443/hook")
    assert pinned.request_url == "https://93.184.216.34:8443/hook"
    assert pinned.extra_headers == {"Host": "hooks.example.com:8443"}
    assert pinned.extensions == {"sni_hostname": "hooks.example.com"}


def test_plain_http_gets_no_sni_extension(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo("93.184.216.34"))
    pinned = resolve_pinned_target("http://hooks.example.com/hook")
    assert pinned.request_url == "http://93.184.216.34/hook"
    assert pinned.extensions == {}
    assert pinned.extra_headers == {"Host": "hooks.example.com"}


def test_ipv6_resolution_is_bracketed(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                         lambda *a, **k: [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:2800:220:1:248:1893:25c8:1946", 443, 0, 0))])
    pinned = resolve_pinned_target("https://hooks.example.com/hook")
    assert pinned.request_url == "https://[2606:2800:220:1:248:1893:25c8:1946]/hook"


def test_hostname_resolving_to_a_private_address_still_raises(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo("10.1.2.3"))
    with pytest.raises(UnsafeURLError):
        resolve_pinned_target("https://looks-public.example.com/hook")


def test_resolve_false_skips_pinning_like_before_this_function_existed(monkeypatch):
    # resolve=False only skips the pin-substitution step (the escape hatch the test fixture in
    # test_jira_slack_review_fixes.py uses by also patching validate_outbound_url); the underlying
    # scheme/credentials/hostname checks in validate_outbound_url still run with their own default.
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo("93.184.216.34"))
    pinned = resolve_pinned_target("https://hooks.example.com/hook", resolve=False)
    assert pinned.request_url == "https://hooks.example.com/hook"
    assert pinned.extra_headers == {} and pinned.extensions == {}


def test_bad_scheme_still_raises_before_any_resolution(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("should not resolve an invalid scheme")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    with pytest.raises(UnsafeURLError):
        resolve_pinned_target("ftp://hooks.example.com/hook")
