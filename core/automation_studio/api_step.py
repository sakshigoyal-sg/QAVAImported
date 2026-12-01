"""API steps for ``qava.flow/1``: REST and SOAP requests run by the engine.

One executor, used by the QAVA-hosted worker and by the customer-hosted agent,
so a test may mix browser and API steps (or have no browser step at all).

Rules implemented here:

- **A step can only call its connection.** The request URL is the connection's
  base address plus a relative path; a full URL or a path that leaves the host
  is refused.
- **Outbound safety.** On the QAVA host every request resolves through
  ``core.url_safety.resolve_pinned_target`` (public addresses only, DNS pinned).
  The customer agent runs inside the customer's network and skips that check,
  exactly as its browser does. Redirects are never followed.
- **Secrets never reach a record.** ``redacted_detail`` masks credential
  headers and every secret value the request used before anything is stored.
- **Untrusted XML.** Responses are parsed with ``defusedxml`` only.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urljoin, urlparse

MASK = "••••••"
CONNECTION_KINDS = ("rest", "soap", "fusion_rest", "oic")
AUTH_TYPES = ("none", "basic", "bearer", "api_key", "oauth_client_credentials")
_SENSITIVE_HEADERS = {"authorization", "proxy-authorization", "cookie", "set-cookie", "x-api-key", "api-key",
                      "x-auth-token", "x-csrf-token"}
_BODY_EXCERPT = 8000


class ApiBlocked(Exception):
    """Environment-level problem (unknown connection, unsafe address, missing secret)."""


class ApiError(Exception):
    """The request could not be completed (connection, timeout, oversized response)."""


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(int(os.environ.get(name, default)), hi))
    except ValueError:
        return default


def max_response_bytes() -> int:
    return _int_env("STUDIO_API_MAX_RESPONSE_KB", 2048, 16, 65536) * 1024


def max_request_bytes() -> int:
    return _int_env("STUDIO_API_MAX_REQUEST_KB", 1024, 16, 16384) * 1024


@dataclass
class ApiResponse:
    status: int
    headers: Dict[str, str]
    text: str
    duration_ms: int
    url: str = ""
    method: str = "GET"
    truncated: bool = False
    _json: Any = field(default=None, repr=False)
    _json_done: bool = field(default=False, repr=False)

    def json(self) -> Any:
        if not self._json_done:
            self._json_done = True
            try:
                self._json = json.loads(self.text)
            except (ValueError, TypeError):
                self._json = None
        return self._json


# ── reading values out of a response ─────────────────────────────────────────

_SEG_RE = re.compile(r"""
    \.?([A-Za-z_][\w\-]*)            |   # .name
    \[(\d+)\]                        |   # [0]
    \[['"]([^'"]+)['"]\]             |   # ["name with spaces"]
    \[\?([\w\-.]+)\s*=\s*([^\]]*)\]      # [?field=value]  first matching item
""", re.X)


class PathError(ValueError):
    pass


def json_path(obj: Any, path: str) -> Any:
    """Small JSON path: ``items[0].Id``, ``$.a["b c"]``, ``items[?Name=Acme].Id``.
    Raises PathError when the path does not resolve."""
    p = (path or "").strip()
    if p.startswith("$"):
        p = p[1:]
    pos, cur = 0, obj
    while pos < len(p):
        m = _SEG_RE.match(p, pos)
        if not m or m.end() == pos:
            raise PathError(f"cannot read the path at '{p[pos:][:30]}'")
        name, idx, quoted, fkey, fval = m.groups()
        key = name if name is not None else quoted
        if key is not None:
            if not isinstance(cur, dict) or key not in cur:
                raise PathError(f"'{key}' is not in the response")
            cur = cur[key]
        elif idx is not None:
            if not isinstance(cur, list) or int(idx) >= len(cur):
                raise PathError(f"item [{idx}] is not in the response")
            cur = cur[int(idx)]
        else:
            if not isinstance(cur, list):
                raise PathError(f"[?{fkey}=...] needs a list")
            want = fval.strip().strip("'\"")
            hit = [x for x in cur if isinstance(x, dict) and str(x.get(fkey, "")) == want]
            if not hit:
                raise PathError(f"no item has {fkey} = {want}")
            cur = hit[0]
        pos = m.end()
    return cur


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def xml_path(text: str, path: str) -> str:
    """Read one value from XML/SOAP. Namespaces are ignored so a tester can write
    ``.//result/status`` or ``Body/getResponse/id``; ``/@attr`` reads an attribute."""
    from defusedxml import ElementTree as DET
    try:
        root = DET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    except Exception as e:
        raise PathError(f"the response is not valid XML ({type(e).__name__})") from e
    for el in root.iter():
        if isinstance(el.tag, str):
            el.tag = _strip_ns(el.tag)
    p = (path or "").strip()
    attr = None
    if "/@" in p:
        p, attr = p.rsplit("/@", 1)
    p = p.lstrip("/")
    if not p or p == root.tag:
        found = root
    else:
        if p.startswith(root.tag + "/"):
            p = p[len(root.tag) + 1:]
        try:
            found = root.find(p if p.startswith(".") else ".//" + p if "/" not in p else "./" + p)
            if found is None and "/" in p:
                found = root.find(".//" + p)
        except SyntaxError as _err:
            raise PathError("the XML path is not valid") from _err
    if found is None:
        raise PathError(f"'{path}' is not in the response")
    if attr:
        if attr not in found.attrib:
            raise PathError(f"attribute '{attr}' is not in the response")
        return found.attrib[attr]
    return (found.text or "").strip()


def pick(resp: ApiResponse, source: str, path: str = "") -> str:
    """The value a check or an extract reads. Raises PathError if it is not there."""
    if source == "status":
        return str(resp.status)
    if source == "duration_ms":
        return str(resp.duration_ms)
    if source == "body":
        return resp.text
    if source == "header":
        want = (path or "").strip().lower()
        for k, v in resp.headers.items():
            if k.lower() == want:
                return v
        raise PathError(f"header '{path}' is not in the response")
    if source == "json":
        data = resp.json()
        if data is None:
            raise PathError("the response is not JSON")
        v = json_path(data, path)
        if isinstance(v, bool):
            return "true" if v else "false"
        if v is None:
            return ""
        return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
    if source == "xml":
        return xml_path(resp.text, path)
    raise PathError(f"unknown response source '{source}'")


def compare(actual: str, expected: str, mode: str) -> bool:
    a, e = (actual or "").strip(), (expected or "").strip()
    if mode == "exists":
        return True
    if mode == "not_equals":
        return a != e
    if mode == "contains":
        return e.casefold() in a.casefold()
    if mode == "regex":
        try:
            return re.search(e, a) is not None
        except re.error:
            return False
    if mode in ("less_than", "greater_than"):
        try:
            x, y = float(a), float(e)
        except ValueError:
            return False
        return x < y if mode == "less_than" else x > y
    return a == e


def status_matches(status: int, want: str) -> bool:
    """``200``, ``2xx``, ``200,201`` or ``200-299``."""
    for part in str(want or "").replace(" ", "").split(","):
        if not part:
            continue
        if part.lower().endswith("xx") and part[0].isdigit():
            if status // 100 == int(part[0]):
                return True
        elif "-" in part:
            lo, _, hi = part.partition("-")
            if lo.isdigit() and hi.isdigit() and int(lo) <= status <= int(hi):
                return True
        elif part.isdigit() and int(part) == status:
            return True
    return False


# ── redaction ────────────────────────────────────────────────────────────────

def mask_secrets(text: str, secrets: List[str]) -> str:
    out = text or ""
    for s in sorted({x for x in secrets if x and len(x) >= 4}, key=len, reverse=True):
        out = out.replace(s, MASK)
    return out


def _safe_headers(headers: Dict[str, str], secrets: List[str]) -> Dict[str, str]:
    return {k: (MASK if k.lower() in _SENSITIVE_HEADERS else mask_secrets(str(v), secrets)[:500])
            for k, v in (headers or {}).items()}


def redacted_detail(request: dict, resp: Optional[ApiResponse], secrets: List[str]) -> dict:
    """What is stored with the step and shown in the run: never a credential."""
    from core.automation_studio.redaction import scrub_text
    body = request.get("body_text") or ""
    d = {"kind": "api", "connection": request.get("connection", ""),
         "request": {"method": request.get("method", ""), "url": mask_secrets(request.get("url", ""), secrets),
                     "headers": _safe_headers(request.get("headers") or {}, secrets),
                     "body": scrub_text(mask_secrets(body, secrets))[:_BODY_EXCERPT],
                     "body_truncated": len(body) > _BODY_EXCERPT}}
    if resp is not None:
        d["response"] = {"status": resp.status, "duration_ms": resp.duration_ms,
                         "headers": _safe_headers(resp.headers, secrets),
                         "body": scrub_text(mask_secrets(resp.text, secrets))[:_BODY_EXCERPT],
                         "body_truncated": resp.truncated or len(resp.text) > _BODY_EXCERPT}
    return d


def _private_target_allowed(host: str) -> bool:
    """The same two escape hatches the browser runner and environment validation honour."""
    if os.environ.get("STUDIO_ALLOW_PRIVATE_TARGETS", "false").lower() == "true":
        return True
    return (os.environ.get("STUDIO_ALLOW_LOOPBACK_HTTP", "false").lower() == "true"
            and host.strip("[]").casefold() in ("127.0.0.1", "localhost", "::1"))


# ── executor ─────────────────────────────────────────────────────────────────

class ApiExecutor:
    """Sends one request through a named connection.

    ``resolve_connection(name)`` returns the connection dict (``base_url``,
    ``kind``, ``auth_type``, ``username``, ``secret_name``, ``token_url``,
    ``scopes``, ``api_key_header``, ``headers``) or None.
    ``resolve_secret(name)`` returns the secret value or None.
    ``pin_public`` is True on the QAVA host, False on the customer agent.
    """

    def __init__(self, resolve_connection: Callable[[str], Optional[dict]],
                 resolve_secret: Callable[[str], Optional[str]], *, pin_public: bool = True,
                 transport: Any = None):
        self._conn = resolve_connection
        self._secret = resolve_secret
        self._pin = pin_public
        self._transport = transport          # tests inject an httpx transport
        self._tokens: Dict[str, Tuple[str, float]] = {}

    # one place decides the target, so a redirect or a crafted path cannot leave the connection
    def _target(self, base_url: str, path: str) -> str:
        base = base_url.rstrip("/") + "/"
        url = urljoin(base, (path or "").lstrip("/"))
        b, u = urlparse(base), urlparse(url)
        if (u.scheme, u.hostname, u.port) != (b.scheme, b.hostname, b.port):
            raise ApiBlocked("The request path leaves the connection's address")
        return url

    def _client_and_url(self, url: str):
        import httpx
        if self._transport is not None:
            return httpx.Client(transport=self._transport, follow_redirects=False), url, {}, {}
        if not self._pin:
            return httpx.Client(follow_redirects=False, verify=True), url, {}, {}
        from core.url_safety import UnsafeURLError, resolve_pinned_target
        if _private_target_allowed(urlparse(url).hostname or ""):
            return httpx.Client(follow_redirects=False, verify=True), url, {}, {}
        try:
            t = resolve_pinned_target(url)
        except UnsafeURLError as e:
            raise ApiBlocked(f"The API address is not allowed from the QAVA host: {e}") from e
        return httpx.Client(follow_redirects=False, verify=True), t.request_url, dict(t.extra_headers), dict(t.extensions)

    def _need_secret(self, name: str, what: str) -> str:
        v = self._secret(name) if name else None
        if not v:
            raise ApiBlocked(f"Secret '{name or '?'}' ({what}) is not defined for this project")
        return v

    def _auth(self, conn: dict, timeout: float, used: List[str]) -> Dict[str, str]:
        kind = conn.get("auth_type") or "none"
        if kind == "none":
            return {}
        secret = self._need_secret(conn.get("secret_name", ""), f"credential of connection '{conn.get('name')}'")
        used.append(secret)
        if kind == "basic":
            raw = base64.b64encode(f"{conn.get('username', '')}:{secret}".encode()).decode()
            used.append(raw)
            return {"Authorization": f"Basic {raw}"}
        if kind == "bearer":
            return {"Authorization": f"Bearer {secret}"}
        if kind == "api_key":
            return {conn.get("api_key_header") or "X-API-Key": secret}
        if kind == "oauth_client_credentials":
            tok = self._oauth_token(conn, secret, timeout)
            used.append(tok)
            return {"Authorization": f"Bearer {tok}"}
        raise ApiBlocked(f"Connection '{conn.get('name')}' has an unknown sign-in type")

    def _oauth_token(self, conn: dict, client_secret: str, timeout: float) -> str:
        key = f"{conn.get('name')}|{conn.get('token_url')}|{conn.get('username')}"
        tok, exp = self._tokens.get(key, ("", 0.0))
        if tok and exp - 30 > time.time():
            return tok
        token_url = conn.get("token_url") or ""
        if not token_url:
            raise ApiBlocked(f"Connection '{conn.get('name')}' has no token address")
        client, url, extra, ext = self._client_and_url(token_url)
        data = {"grant_type": "client_credentials"}
        if conn.get("scopes"):
            data["scope"] = " ".join(conn["scopes"]) if isinstance(conn["scopes"], list) else str(conn["scopes"])
        try:
            with client:
                r = client.post(url, data=data, auth=(conn.get("username", ""), client_secret),
                                headers=extra, extensions=ext, timeout=timeout)
        except Exception as e:
            raise ApiBlocked(f"Could not get an access token for connection '{conn.get('name')}' ({type(e).__name__})") from e
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code >= 400 or not body.get("access_token"):
            raise ApiBlocked(f"The token service refused connection '{conn.get('name')}' (status {r.status_code})")
        tok = str(body["access_token"])
        self._tokens[key] = (tok, time.time() + float(body.get("expires_in") or 300))
        return tok

    def send(self, connection: str, *, method: str = "GET", path: str = "", query: Optional[dict] = None,
             headers: Optional[dict] = None, body_type: str = "none", body: Any = None, soap_action: str = "",
             timeout: float = 30.0) -> Tuple[dict, ApiResponse, List[str]]:
        """Returns (request summary, response, secret values used)."""
        conn = self._conn(connection)
        if not conn:
            raise ApiBlocked(f"API connection '{connection}' is not defined for this environment")
        used: List[str] = []
        url = self._target(conn.get("base_url", ""), path)
        if query:
            url += ("&" if "?" in url else "?") + urlencode({k: str(v) for k, v in query.items()})
        hdrs: Dict[str, str] = {str(k): str(v) for k, v in (conn.get("headers") or {}).items()}
        content: Optional[bytes] = None
        bt = body_type or "none"
        if bt == "json" and body is not None:
            content = (body if isinstance(body, str) else json.dumps(body)).encode()
            hdrs.setdefault("Content-Type", "application/json")
        elif bt in ("xml", "soap") and body:
            content = str(body).encode()
            hdrs.setdefault("Content-Type", "text/xml; charset=utf-8")
            if bt == "soap":
                hdrs.setdefault("SOAPAction", f'"{soap_action}"' if soap_action else '""')
        elif bt == "form" and body:
            content = (urlencode(body) if isinstance(body, dict) else str(body)).encode()
            hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
        elif bt == "text" and body:
            content = str(body).encode()
            hdrs.setdefault("Content-Type", "text/plain; charset=utf-8")
        if content is not None and len(content) > max_request_bytes():
            raise ApiError("The request body is larger than the allowed size")
        hdrs.update({str(k): str(v) for k, v in (headers or {}).items()})
        hdrs.update(self._auth(conn, timeout, used))
        hdrs.setdefault("Accept", "application/json" if bt not in ("xml", "soap") else "text/xml, application/xml")
        request = {"connection": connection, "method": method.upper(), "url": url, "headers": dict(hdrs),
                   "body_text": content.decode("utf-8", "replace") if content else ""}
        client, req_url, extra, ext = self._client_and_url(url)
        send_headers = dict(hdrs)
        send_headers.update(extra)
        cap = max_response_bytes()
        started = time.time()
        try:
            with client:
                with client.stream(method.upper(), req_url, headers=send_headers, content=content,
                                   extensions=ext, timeout=timeout) as r:
                    chunks, size, truncated = [], 0, False
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > cap:
                            chunks.append(chunk[: max(0, cap - (size - len(chunk)))])
                            truncated = True
                            break
                        chunks.append(chunk)
                    raw = b"".join(chunks)
                    resp = ApiResponse(status=r.status_code, headers={k: v for k, v in r.headers.items()},
                                       text=raw.decode(r.encoding or "utf-8", "replace"),
                                       duration_ms=int((time.time() - started) * 1000), url=url,
                                       method=method.upper(), truncated=truncated)
        except ApiBlocked:
            raise
        except Exception as e:
            name = type(e).__name__
            if "Timeout" in name:
                raise ApiError(f"Connection problem: the API did not answer within {int(timeout)} seconds") from e
            raise ApiError(f"Connection problem: the API could not be reached ({name})") from e
        return request, resp, used
