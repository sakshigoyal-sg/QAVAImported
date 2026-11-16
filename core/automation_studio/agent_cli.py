"""QAVA customer-hosted execution agent.

Runs inside the customer's network, pulls the runs QAVA assigned to it over
HTTPS, executes them with the SAME engine and Playwright driver as QAVA's own
runners (no second execution engine), and reports step results, logs and
screenshots back. It never touches the QAVA database.

    set QAVA_URL=https://qava.example.com
    set QAVA_AGENT_TOKEN=qwa_...            (shown once when an admin registers the agent)
    python -m core.automation_studio.agent_cli            # run until stopped
    python -m core.automation_studio.agent_cli --once     # take at most one run, then exit

Credentials
    Environments set to "Keep the password on the customer agent only"
    (credential_mode=agent_local) never send a password or secret from QAVA. The
    agent reads them from its own environment, so they stay inside the customer
    security boundary:
      QAVA_ENV_PASSWORD_<environment id>   or   QAVA_ENV_PASSWORD
      QAVA_SECRET_<SECRET_NAME>            (upper-case, e.g. QAVA_SECRET_FUSION_PASSWORD)
    Values are only handed to the browser; they are masked in step results and
    never logged.

Safety (the same gates as QAVA's runners)
    - Before every step the agent asks QAVA to re-check that the person who
      started the run still has project access (/check). If not, the run is
      BLOCKED and the agent stops at once.
    - Cancellation requested in QAVA stops the run at the next step.
    - A data-changing step is never retried; a lost connection mid-run leaves the
      run to QAVA's lease expiry, which marks it BLOCKED (never re-run).
    - QAVA re-derives the verdict from the reported steps: the agent cannot
      report Passed without passed verifications.
    - Plain http is refused except to loopback with QAVA_AGENT_ALLOW_HTTP=true
      (local testing only). Set QAVA_AGENT_CA_BUNDLE for a private CA.
"""
from __future__ import annotations

import argparse
import logging
import os
import platform
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from core.automation_studio.engine import Engine, EngineContext
from core.automation_studio.playwright_driver import browser_self_test

AGENT_VERSION = "1.0.0"
logger = logging.getLogger("qava.agent")


def _rejected(r) -> str:
    """Why QAVA refused the token: unknown/revoked, expired (VAPT-032: tokens
    have a lifetime; rotate in QAVA > Runners), or its registrant lost access."""
    try:
        detail = str(r.json().get("detail") or "")[:300]
    except Exception:
        detail = ""
    return "QAVA rejected the agent token (unknown or revoked)" + (f": {detail}" if detail else "")


class AgentConfigError(Exception):
    pass


class ScopeRevokedError(Exception):
    """QAVA says the run's requester lost project access; the run is BLOCKED."""


class RunGone(Exception):
    """The run is no longer this agent's to execute (finished, cancelled, lease lost)."""


def _check_url(url: str, env: Dict[str, str]) -> str:
    u = urlparse((url or "").strip())
    if u.scheme not in ("https", "http") or not u.hostname:
        raise AgentConfigError("QAVA_URL must be an http(s) URL, e.g. https://qava.example.com")
    if u.scheme == "http":
        loop = u.hostname in ("127.0.0.1", "localhost", "::1")
        if not (loop and env.get("QAVA_AGENT_ALLOW_HTTP", "false").lower() == "true"):
            raise AgentConfigError("QAVA_URL must use https (plain http is allowed only to loopback with "
                                   "QAVA_AGENT_ALLOW_HTTP=true, for local testing)")
    return f"{u.scheme}://{u.netloc}"


class Agent:
    def __init__(self, url: str, token: str, *, name: str = "", work_dir: Optional[str] = None,
                 transport: Optional[httpx.BaseTransport] = None, driver_factory: Optional[Callable[..., Any]] = None,
                 env: Optional[Dict[str, str]] = None, headless: bool = True,
                 self_test: Optional[Callable[[], dict]] = None):
        if not token or not token.startswith("qwa_"):
            raise AgentConfigError("QAVA_AGENT_TOKEN is missing or is not an agent token (it starts with qwa_)")
        self.env = env if env is not None else dict(os.environ)
        self.url = _check_url(url, self.env)
        self.name = name or socket.gethostname()
        verify: Any = self.env.get("QAVA_AGENT_CA_BUNDLE") or True
        self.http = httpx.Client(base_url=self.url, headers={"Authorization": f"Bearer {token}",
                                                             "User-Agent": f"qava-agent/{AGENT_VERSION}"},
                                 timeout=60, verify=verify, transport=transport)
        self.work_dir = Path(work_dir or self.env.get("QAVA_AGENT_WORK_DIR") or tempfile.gettempdir()) / "qava-agent"
        self.driver_factory = driver_factory or self._playwright_factory
        self.headless = headless
        # Real browser launch/close on this machine; reported to QAVA as the
        # agent's health. An agent whose self-test fails takes no runs.
        self.self_test = self_test or (lambda: browser_self_test(headless=self.headless))
        self.health: Optional[dict] = None
        self.stop = threading.Event()
        self.current_run: Optional[int] = None

    # ── HTTP ────────────────────────────────────────────────────────────────
    def _post(self, path: str, retries: int = 3, **kw) -> httpx.Response:
        last: Optional[Exception] = None
        for i in range(retries):
            try:
                r = self.http.post(path, **kw)
                if r.status_code >= 500:
                    raise httpx.HTTPStatusError("server error", request=r.request, response=r)
                return r
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                last = e
                time.sleep(min(8, 1.5 * (2 ** i)))
        raise ConnectionError(f"QAVA could not be reached ({type(last).__name__})")

    def heartbeat(self, status: str = "IDLE") -> dict:
        from core.automation_studio.model import ENGINE_CAPABILITY
        caps = {"version": AGENT_VERSION, "engine": ENGINE_CAPABILITY, "hostname": socket.gethostname(), "platform": platform.platform(),
                "python": platform.python_version(), "browsers": self._browsers(), "concurrency": 1}
        if self.health is not None:
            caps["health"] = self.health
        r = self._post("/api/studio/agent/heartbeat", json={
            "status": status, "current_run_id": self.current_run, "capabilities": caps})
        if r.status_code == 401:
            raise AgentConfigError(_rejected(r))
        r.raise_for_status()
        return r.json()

    def ensure_health(self, force: bool = False) -> dict:
        """Run the browser self-test at start, when QAVA asks, and every 60 s while failing."""
        h = self.health
        if force or h is None or (not h.get("ok") and time.time() - (h.get("checked_at") or 0) > 60):
            # a re-check can take longer than QAVA's offline threshold: keep reporting in meanwhile
            done = threading.Event()

            def _alive():
                while h is not None and not done.wait(10):
                    try:
                        self.heartbeat(self._status())
                    except Exception:
                        pass
            threading.Thread(target=_alive, daemon=True).start()
            try:
                self.health = self.self_test()
            finally:
                done.set()
            if self.health.get("ok"):
                logger.info("browser self-test passed: %s %s", self.health.get("browser"), self.health.get("version"))
            else:
                logger.error("browser self-test FAILED: %s", self.health.get("error"))
        return self.health

    def _status(self) -> str:
        return "IDLE" if (self.health or {}).get("ok") else "ERROR"

    def _browsers(self) -> List[str]:
        installed = (self.health or {}).get("installed")
        if isinstance(installed, dict):
            return [k for k, v in installed.items() if v]
        out = ["chromium", "firefox", "webkit"]
        if shutil.which("msedge") or Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").exists():
            out.append("msedge")
        return out

    # ── one run ─────────────────────────────────────────────────────────────
    def run_once(self) -> Optional[str]:
        """Claim and execute at most one run. Returns its final status, or None."""
        r = self._post("/api/studio/agent/claim")
        if r.status_code == 401:
            raise AgentConfigError(_rejected(r))
        r.raise_for_status()
        run = r.json().get("run")
        if not run:
            return None
        self.current_run = run["id"]
        try:
            return self._execute(run)
        finally:
            self.current_run = None

    def _secret(self, run: dict, name: str) -> Optional[str]:
        if run["environment"].get("credential_mode") == "stored":
            return (run.get("secrets") or {}).get(name)
        key = "QAVA_SECRET_" + "".join(ch if ch.isalnum() else "_" for ch in name).upper()
        return self.env.get(key)

    def _password(self, run: dict) -> str:
        e = run["environment"]
        if e.get("credential_mode") == "stored":
            return e.get("password") or ""
        return self.env.get(f"QAVA_ENV_PASSWORD_{e.get('id')}") or self.env.get("QAVA_ENV_PASSWORD") or ""

    def _execute(self, run: dict) -> str:
        rid = run["id"]
        env = run["environment"]
        edir = self.work_dir / f"run-{rid}"
        edir.mkdir(parents=True, exist_ok=True)
        state: Dict[str, Any] = {"cancel": False, "last_check": 0.0, "gone": None}
        pending_logs: List[str] = []
        uploaded = set()
        closing = {"NOT_RUN", "BLOCKED", "SKIPPED", "CANCELLED"}

        def log(msg: str, level: str = "info") -> None:
            logger.info("run %s: %s", rid, msg)
            pending_logs.append(msg)

        def report(path: str, body: dict) -> Optional[dict]:
            r = self._post(f"/api/studio/agent/runs/{rid}/{path}", json=body)
            if r.status_code == 409:
                state["gone"] = r.json().get("detail") or "finished"
                # revoked: the next revalidate() raises, so the engine reports the
                # rest as Blocked / Not run (not Cancelled); otherwise stop as cancelled
                if state["gone"] != "revoked":
                    state["cancel"] = True
                return None
            r.raise_for_status()
            return r.json()

        def stopped() -> None:
            if state["gone"] == "revoked":
                raise ScopeRevokedError("the user who started this run no longer has access to the project")
            if state["gone"]:
                raise RunGone(state["gone"])

        def revalidate() -> None:
            # before every step (at most every 2 s): lease renewal + project-access re-check in QAVA
            stopped()
            if time.monotonic() - state["last_check"] < 2:
                return
            out = report("check", {})
            stopped()
            state["last_check"] = time.monotonic()
            if out and out.get("cancel"):
                state["cancel"] = True

        def record(rec: dict) -> None:
            if state["gone"] and rec.get("status") not in closing:
                return                       # QAVA closed the run; only "did not run" rows are still accepted
            shot = rec.get("screenshot")
            if shot and shot not in uploaded and (edir / shot).is_file() and not state["gone"]:
                with open(edir / shot, "rb") as fh:
                    up = self._post(f"/api/studio/agent/runs/{rid}/evidence", files={"file": (shot, fh, "image/jpeg")})
                if up.status_code == 409:
                    state["gone"] = state["gone"] or "finished"
                else:
                    uploaded.add(shot)
            logs, pending_logs[:] = list(pending_logs), []
            out = report("steps", {"steps": [rec], "logs": [] if state["gone"] else logs})
            if out and out.get("cancel"):
                state["cancel"] = True

        comps = {int(k): v for k, v in (run.get("components") or {}).items()}
        objs = {int(k): v for k, v in (run.get("objects") or {}).items()}
        ds = run.get("dataset")
        from core.automation_studio.api_step import ApiExecutor
        conns = run.get("connections") or {}
        # The agent runs inside the customer's network: no public-address pinning, same as its browser.
        api = ApiExecutor(lambda name: conns.get(name), lambda name: self._secret(run, name), pin_public=False)
        ctx = EngineContext(
            api=api,
            project_id=0, application=(run.get("definition") or {}).get("application", ""),
            resolve_component=lambda cid, ver: comps.get(int(cid)),
            resolve_object=lambda oid: objs.get(int(oid)),
            resolve_secret=lambda name: self._secret(run, name),
            resolve_dataset=lambda did: ds if ds and int(ds.get("id", -1)) == int(did) else None,
            revalidate=revalidate, cancelled=lambda: state["cancel"] or self.stop.is_set(), record=record, log=log)
        allowed = list(env.get("allowed_hosts") or [])
        host = urlparse(env["base_url"]).hostname
        if host and host not in allowed:
            allowed.append(host)
        log(f"Agent {self.name} started run #{rid} ({(run.get('test') or {}).get('test_key', '')}) on {env.get('name', '')} "
            f"[{run['browser']}]" + (" — FIXTURE environment, not a real application" if run.get("is_fixture") else ""))
        driver = None
        status, reason, summary = "BLOCKED", "", {}
        try:
            if env.get("credential_mode") == "agent_local" and env.get("username") and not self._password(run):
                raise RuntimeError(f"No password is configured on this agent for environment {env.get('id')} "
                                   f"(set QAVA_ENV_PASSWORD_{env.get('id')})")
            from core.automation_studio.engine import LazyDriver
            driver = LazyDriver(lambda: self.driver_factory(
                base_url=env["base_url"], allowed_hosts=allowed, evidence_dir=edir,
                browser=run["browser"], idle_script=env.get("idle_script", ""),
                login_profile=env.get("login_profile") or {}, username=env.get("username", ""),
                password_provider=lambda: self._password(run), upload_root=None, log=log))
            iterations = (ds or {}).get("rows") or None
            verdict = Engine(driver, ctx).run(run["definition"], iterations=iterations)
            status, reason = verdict.status, verdict.reason
            summary = {"counts": verdict.counts, "assertions_passed": verdict.assertions_passed,
                       "fixture_environment": bool(run.get("is_fixture")), "browser": run["browser"],
                       "runner": "customer_agent", "agent": self.name, "agent_version": AGENT_VERSION}
        except (RunGone, ScopeRevokedError) as e:
            logger.warning("run %s stopped: %s", rid, e)
            status = "BLOCKED"         # QAVA already holds the terminal state
        except ConnectionError as e:
            # Lost QAVA mid-run: stop. The lease expires and QAVA marks the run
            # BLOCKED; it is never re-run automatically.
            logger.error("run %s: %s; stopping", rid, e)
            return "BLOCKED"
        except Exception as e:
            logger.exception("run %s crashed", rid)
            status, reason = "BLOCKED", f"The agent could not complete this run: {type(e).__name__}: {str(e).splitlines()[0][:200]}"
        finally:
            if driver:
                try:
                    driver.close()
                except Exception:
                    pass
        try:
            if state["gone"]:
                final = "BLOCKED" if state["gone"] == "revoked" else status
            else:
                # files not yet uploaded (e.g. the final screenshot of a blocked step)
                for f in sorted(edir.glob("*.jp*g")):
                    if f.name not in uploaded:
                        with open(f, "rb") as fh:
                            self._post(f"/api/studio/agent/runs/{rid}/evidence", files={"file": (f.name, fh, "image/jpeg")})
                logs, pending_logs[:] = list(pending_logs), []
                if logs:
                    report("steps", {"steps": [], "logs": logs})
                fin = report("finish", {"status": status, "reason": reason, "summary": summary})
                final = (fin or {}).get("status", "BLOCKED" if state["gone"] else status)
        except ConnectionError as e:
            logger.error("run %s finished locally (%s) but QAVA could not be told: %s", rid, status, e)
            final = status
        if self.env.get("QAVA_AGENT_KEEP_EVIDENCE", "false").lower() != "true":
            shutil.rmtree(edir, ignore_errors=True)
        logger.info("run %s: %s", rid, final)
        return final

    def _playwright_factory(self, **kw):
        from core.automation_studio.playwright_driver import PlaywrightDriver
        # VAPT-026: deliberately WITHOUT block_private_network. This agent runs
        # inside the customer's own network precisely so it can reach private
        # test environments; the private-address guard applies only to the
        # QAVA-hosted runner (worker.py), which sits on QAVA's network.
        return PlaywrightDriver(headless=self.headless, **kw)

    # ── loop ────────────────────────────────────────────────────────────────
    def run_forever(self, poll: float = 5.0) -> None:
        self.ensure_health()
        hello = self.heartbeat(self._status())
        logger.info("QAVA agent %s connected to %s as '%s' (project %s); environments: %s", AGENT_VERSION, self.url,
                    hello["worker"]["name"], hello["worker"]["project_id"],
                    ", ".join(f"{e['name']} ({e['tier']})" for e in hello["environments"]) or "none assigned yet")
        backoff = poll
        while not self.stop.is_set():
            try:
                hb = self.heartbeat(self._status())
                self.ensure_health(force=bool(hb.get("health_check_requested")))
                if hb.get("health_check_requested"):
                    self.heartbeat(self._status())
                if not self.health.get("ok"):
                    self.stop.wait(poll)
                    continue
                status = self.run_once()
                backoff = poll
                if status is not None:
                    continue
            except AgentConfigError:
                raise
            except Exception as e:      # QAVA unreachable: keep trying, slower
                logger.warning("QAVA not reachable (%s); retrying", type(e).__name__)
                backoff = min(60.0, backoff * 2)
            self.stop.wait(backoff)
        try:
            self.heartbeat("STOPPING")
        except Exception:
            pass


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="QAVA customer-hosted execution agent")
    ap.add_argument("--url", default=os.environ.get("QAVA_URL", ""), help="QAVA address (or QAVA_URL)")
    ap.add_argument("--name", default=os.environ.get("QAVA_AGENT_NAME", ""))
    ap.add_argument("--once", action="store_true", help="take at most one run, then exit")
    ap.add_argument("--poll", type=float, default=float(os.environ.get("QAVA_AGENT_POLL_SECONDS", "5")))
    ap.add_argument("--headed", action="store_true", help="show the browser (troubleshooting)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=os.environ.get("QAVA_AGENT_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)     # no per-request lines (URLs only, but noisy)
    try:
        agent = Agent(args.url, os.environ.get("QAVA_AGENT_TOKEN", ""), name=args.name, headless=not args.headed)
    except AgentConfigError as e:
        print(f"qava-agent: {e}", file=sys.stderr)
        return 2
    signal.signal(signal.SIGINT, lambda *a: agent.stop.set())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *a: agent.stop.set())
    try:
        if args.once:
            health = agent.ensure_health()
            agent.heartbeat(agent._status())
            if not health.get("ok"):
                print(f"qava-agent: browser self-test failed: {health.get('error')}", file=sys.stderr)
                return 4
            st = agent.run_once()
            print(st or "no run waiting")
            return 0
        agent.run_forever(args.poll)
        return 0
    except AgentConfigError as e:
        print(f"qava-agent: {e}", file=sys.stderr)
        return 2
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        hint = (" This QAVA server does not offer the agent API this version needs; upgrade QAVA or use a matching agent."
                if code in (404, 405) else "")
        print(f"qava-agent: QAVA answered HTTP {code} on {e.request.url.path}.{hint}", file=sys.stderr)
        return 3
    except ConnectionError as e:
        print(f"qava-agent: {e}. Check QAVA_URL, the network path and any proxy.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
