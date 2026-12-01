"""QAVA-managed execution worker.

Run it as its own process (execution never runs inside the web server)::

    python -m core.automation_studio.worker --name local-1 --concurrency 2

It claims QUEUED runs whose environment uses the ``local`` runner provider,
executes them with the Playwright driver, writes step results and evidence,
and derives suite verdicts. Customer-hosted agents use the same engine through
``agent_cli.py`` and the agent HTTP API instead of database access.

Before claiming anything and before every step the requesting user's project
access is revalidated with core.scope_context (G1-1); revocation BLOCKs the run.
A lease that stops being renewed (worker crash) makes the run BLOCKED, never
re-run, because it may have stopped part-way through a data-changing step.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from core.automation_studio import adapters, agents, service, store
from core.automation_studio.engine import Engine, EngineContext
from core.automation_studio.playwright_driver import browser_self_test

logger = logging.getLogger(__name__)
LEASE_SECONDS = 90


class ScopeRevokedError(Exception):
    pass


_SCOPE_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="studio-scope")


def _scope_check(user_id: int, project_id: int) -> None:
    """Raises ScopeRevokedError if the user can no longer see the project
    (G1-1 ScopeContext). Runs on its own thread: the Playwright sync API keeps
    an event loop running on the execution thread, where asyncio.run() is not
    allowed."""
    from core.database import attach_effective_role, get_project_for_user, get_user_by_id
    from core.rbac import Permission, has_project_permission
    from core.scope_context import ScopeDeniedError, resolve_scope

    async def _check():
        user = await get_user_by_id(user_id)
        if not user:
            raise ScopeRevokedError("requesting user no longer exists")
        try:
            await resolve_scope(user, project_id)
        except ScopeDeniedError as e:
            raise ScopeRevokedError(str(e)) from e
        # VAPT-008: still allowed to run automation with the role they hold IN this project
        project = await get_project_for_user(project_id, user)
        if not project:
            raise ScopeRevokedError("project no longer visible")
        await attach_effective_role(project, user)
        if not has_project_permission(user, project, Permission.RUN_AUTOMATION):
            raise ScopeRevokedError("run_automation is no longer granted in this project")

    _SCOPE_POOL.submit(asyncio.run, _check()).result(timeout=30)


def build_engine_context(run: dict, record: Callable[[dict], None], cancelled: Callable[[], bool],
                         revalidate: Callable[[], None], definition_app: str) -> EngineContext:
    pid = run["project_id"]

    def resolve_component(cid: int, version: Optional[int]):
        t = store.get_test(pid, cid)
        if not t or t["kind"] != "component":
            return None
        v = service.component_version(t, version, service.unattended(run))
        if not v:
            return None        # VAPT-023: an unattended run never executes an unapproved component
        ver = store.get_version(pid, cid, v)
        return {"name": t["name"], "version": v, "definition": ver["definition"]} if ver else None

    from core.automation_studio.api_step import ApiExecutor
    env_id = run.get("environment_id")
    api = ApiExecutor(lambda name: store.connection_by_name(pid, env_id, name) if env_id else None,
                      lambda name: store.resolve_secret(pid, name), pin_public=True)
    return EngineContext(
        api=api,
        project_id=pid, application=definition_app, resolve_component=resolve_component,
        resolve_object=lambda oid: store.get_object(pid, oid),
        resolve_secret=lambda name: store.resolve_secret(pid, name),
        resolve_dataset=lambda did: store.get_dataset(pid, did),
        revalidate=revalidate, cancelled=cancelled, record=record,
        log=lambda m: store.add_run_log(run["id"], pid, m))


def execute_run(run: dict, worker_id: str, driver_factory=None) -> str:
    """Execute one claimed run to a terminal state. Returns the final status."""
    pid, rid = run["project_id"], run["id"]
    log = lambda m, lvl="info": store.add_run_log(rid, pid, m, lvl)
    try:
        _scope_check(run["requested_by"], pid)
    except Exception:
        store.finish_run(rid, "BLOCKED", "The user who started this run no longer has access to the project", {})
        _audit("STUDIO_RUN_BLOCKED", run, {"reason": "scope revoked before start"})
        return "BLOCKED"
    test = store.get_test(pid, run["test_id"])
    ver = store.get_version(pid, run["test_id"], run["test_version"]) if test else None
    env = store.get_environment(pid, run["environment_id"]) if run.get("environment_id") else None
    if not test or not ver or not env:
        store.finish_run(rid, "BLOCKED", "The test, version or environment no longer exists", {})
        return "BLOCKED"
    if env.get("enabled") is False:
        store.finish_run(rid, "BLOCKED", f"The environment '{env['name']}' was deactivated after this run was queued", {})
        return "BLOCKED"
    defn = ver["definition"] or {}
    ad = adapters.get(env["application_type"])
    if ad.runtime != "playwright":
        store.finish_run(rid, "BLOCKED", f"{ad.name} needs a separate runtime that this runner does not have", {})
        return "BLOCKED"
    edir = service.evidence_dir(pid, rid)
    log(f"Runner {worker_id} started {test['test_key']} v{run['test_version']} on {env['name']} "
        f"({ad.name}, {run['browser']})" + (" — FIXTURE environment, not a real application" if env.get("is_fixture") else ""))

    cancel_flag = {"v": False}
    stop_hb = threading.Event()

    def _hb():
        while not stop_hb.wait(LEASE_SECONDS / 3):
            if not store.heartbeat(rid, worker_id, LEASE_SECONDS):
                cancel_flag["v"] = True
    hb = threading.Thread(target=_hb, daemon=True)
    hb.start()

    driver = None
    fail_rec = {"v": None}      # the failed step that offered choices, for the live-pick window
    status, reason, summary = "BLOCKED", "", {}
    try:
        allowed = list(env.get("allowed_hosts") or [])
        from urllib.parse import urlparse
        host = urlparse(env["base_url"]).hostname
        if host and host not in allowed:
            allowed.append(host)
        login = dict(ad.login_profile)
        login.update(env.get("login_profile") or {})
        factory = driver_factory or _playwright_factory
        from core.automation_studio.engine import LazyDriver
        driver = LazyDriver(lambda: factory(
            base_url=env["base_url"], allowed_hosts=allowed, evidence_dir=edir, browser=run["browser"],
            idle_script=ad.idle_script, login_profile=login, username=env.get("credential_username", ""),
            password_provider=lambda: store.environment_password(pid, env["id"]),
            upload_root=service.upload_root(pid), log=log))
        last_check = {"t": 0.0}

        def revalidate():
            if time.monotonic() - last_check["t"] < 2:   # at most every 2s; always before the first step
                return
            _scope_check(run["requested_by"], pid)
            last_check["t"] = time.monotonic()

        def record(rec: dict):
            store.add_run_step(rid, pid, rec)
            on_step_recorded(pid, test["id"], rid, rec)
            if rec.get("status") == "FAILED" and (rec.get("pick") or {}).get("options"):
                fail_rec["v"] = rec

        ctx = build_engine_context(run, record, lambda: cancel_flag["v"], revalidate, defn.get("application", ""))
        iterations = None
        if run.get("dataset_id"):
            ds = store.get_dataset(pid, run["dataset_id"])
            iterations = (ds or {}).get("rows") or None
        verdict = Engine(driver, ctx).run(defn, iterations=iterations)
        status, reason = verdict.status, verdict.reason
        summary = {"counts": verdict.counts, "assertions_passed": verdict.assertions_passed,
                   "fixture_environment": bool(env.get("is_fixture")), "browser": run["browser"],
                   "application": ad.key, "adapter_status": ad.status}
    except Exception as e:
        logger.exception("studio run %s crashed", rid)
        status = "BLOCKED"
        reason = f"The runner could not complete this run: {type(e).__name__}: {str(e).splitlines()[0][:200]}"
        log(reason, "error")
    finally:
        stop_hb.set()
        hold = bool(driver) and _live_pick_wanted(run, status, fail_rec["v"], driver, cancel_flag["v"])
        if driver and not hold:
            driver.close()
    store.finish_run(rid, status, reason, summary, str(edir))
    try:
        steps = store.list_run_steps(pid, rid)
        store.set_run_rca(pid, rid, agents.failure_rca(store.get_run(pid, rid), steps))
    except Exception:
        logger.exception("RCA failed for run %s", rid)
    record_integration_result(pid, test, rid, env)
    _audit("STUDIO_RUN_FINISHED", run, {"status": status})
    log(f"Finished: {status}. {reason}")
    if hold:
        try:
            live_pick_window(pid, rid, driver, fail_rec["v"], test["id"], log)
        except Exception:
            logger.exception("live pick window for run %s ended with an error (the run result is unaffected)", rid)
        finally:
            driver.close()
    return status


# ── live pick ────────────────────────────────────────────────────────────────
# After a run failed because a locator matched several elements, the runner keeps that browser open for a
# short, bounded time so the person fixing the step can point at the right element on the live page. The
# run is already finished and recorded; this only answers requests from the server (studio_live_picks).
# STUDIO_LIVE_PICK_SECONDS=0 turns it off. It never runs for a suite child run or a cancelled run.

LIVE_PICK_SECONDS = int(os.environ.get("STUDIO_LIVE_PICK_SECONDS", "180"))
LIVE_PICK_IDLE_SECONDS = 90          # closes early when nobody opens the live view


def _retry(fn, attempts: int = 5, pause: float = 0.2):
    """Run a small database write, retrying when the server holds the database for a moment."""
    for i in range(attempts):
        try:
            return fn()
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(pause * (i + 1))


def _live_pick_wanted(run: dict, status: str, fail: Optional[dict], driver, cancelled: bool) -> bool:
    if LIVE_PICK_SECONDS <= 0 or status != "FAILED" or not fail or cancelled or run.get("parent_run_id"):
        return False
    if os.environ.get("STUDIO_HEALING", "suggest").strip().lower() == "off":
        return False
    real = driver.real() if hasattr(driver, "real") else driver
    return real is not None and hasattr(real, "live_pick")


def live_pick_window(pid: int, rid: int, driver, fail: dict, test_id: int, log, seconds: Optional[int] = None,
                     poll: float = 0.5) -> None:
    real = driver.real() if hasattr(driver, "real") else driver
    total = LIVE_PICK_SECONDS if seconds is None else seconds
    start = time.time()
    hard_end = start + total * 2
    deadline = start + total
    last = start
    store.open_live_session(rid, pid, deadline)
    log(f"Keeping the browser open for up to {total}s so the element can be picked on the live page")
    reason = "time ran out"
    try:
        while time.time() < min(deadline, hard_end):
            try:
                reqs = store.pending_live_requests(rid)
            except Exception:
                # The server writes to the same database at the same moment: one failed read must not end the window.
                logger.warning("live pick: could not read requests for run %s; retrying", rid, exc_info=True)
                time.sleep(poll)
                continue
            if not reqs:
                if time.time() - last > LIVE_PICK_IDLE_SECONDS:
                    reason = f"nobody used it for {LIVE_PICK_IDLE_SECONDS}s"
                    break
                time.sleep(poll)
                continue
            for r in reqs:
                last = time.time()
                deadline = min(max(deadline, last + 60), hard_end)
                _retry(lambda: store.extend_live_session(rid, deadline))
                if r["kind"] == "close":
                    _retry(lambda: store.finish_live_request(r["id"], "DONE", {}))
                    reason = "closed by the person using it"
                    return
                try:
                    if r["kind"] == "snapshot":
                        snap = real.live_snapshot()
                        _retry(lambda: store.finish_live_request(r["id"], "DONE", snap))
                    elif r["kind"] == "click":
                        res = real.live_pick(float(r["x"] or 0), float(r["y"] or 0))
                        if "option" in res:
                            h = store.add_healing(pid, {
                                "object_id": fail.get("object_id"), "test_id": test_id, "run_id": rid,
                                "node_id": fail.get("node_id"), "kind": "pick_element",
                                "current": fail.get("candidates") or [], "proposed": [res["option"]["candidate"]],
                                "confidence": 0.95,
                                "evidence": {"message": "Chosen on the live page. It matched only that element.",
                                             "screenshot": (fail.get("pick") or {}).get("screenshot"),
                                             "page": (fail.get("pick") or {}).get("page"),
                                             "full_page": (fail.get("pick") or {}).get("full_page"),
                                             "options": [res["option"]]}})
                            _retry(lambda: store.finish_live_request(
                                r["id"], "DONE", {"healing_id": h["id"], "option": res["option"]}))
                        else:
                            _retry(lambda: store.finish_live_request(r["id"], "FAILED", res))
                    else:
                        _retry(lambda: store.finish_live_request(r["id"], "FAILED", {"error": "Unknown request"}))
                except Exception:
                    logger.exception("live pick request %s failed", r["id"])
                    try:
                        _retry(lambda: store.finish_live_request(r["id"], "FAILED",
                                                                 {"error": "The live page did not respond."}))
                    except Exception:
                        logger.exception("live pick: could not record the failure of request %s", r["id"])
    except BaseException as e:
        reason = f"error: {type(e).__name__}: {str(e)[:200]}"
        raise
    finally:
        store.close_live_session(rid)
        logger.info("live pick window for run %s closed after %.1fs: %s", rid, time.time() - start, reason)
        log(f"Live pick window closed ({reason})")


def record_integration_result(pid: int, test: dict, rid: int, env: Optional[dict]) -> None:
    """A finished run of a test linked to documented integrations becomes their
    latest end-to-end result (the project Integrations tab reads it). Shared by
    QAVA runners and the customer-agent API. Best-effort: never fails a run."""
    try:
        from core.integration_dashboard import record_studio_run
        final = store.get_run(pid, rid)
        if final and final.get("kind", "test") == "test":
            n = record_studio_run(pid, test["id"], final, test.get("test_key", ""), env)
            if n:
                store.add_run_log(rid, pid, f"Recorded this result against {n} linked integration{'s' if n != 1 else ''}")
    except Exception:
        logger.exception("could not record the integration result of run %s", rid)


def on_step_recorded(pid: int, test_id: int, rid: int, rec: dict) -> None:
    """Healing proposals from a recorded step. Shared by QAVA runners and the
    customer-agent API so both produce the same reviewable suggestions; nothing
    here changes an object or a test (a person accepts or rejects). ``STUDIO_HEALING=off`` stops
    suggestions being produced at all; failures are still reported with their evidence."""
    if os.environ.get("STUDIO_HEALING", "suggest").strip().lower() == "off":
        return
    sugg = rec.get("suggestion")
    if sugg and rec.get("status") == "FAILED" and isinstance(sugg.get("candidates"), list):
        store.add_healing(pid, {"object_id": rec.get("object_id"), "test_id": test_id, "run_id": rid,
                                "node_id": rec.get("node_id"), "kind": "locator_rediscovery",
                                "current": rec.get("candidates") or [], "proposed": sugg["candidates"],
                                "confidence": float(sugg.get("confidence") or 0),
                                "evidence": {"observed": sugg.get("observed"), "message": rec.get("message"),
                                             "screenshot": rec.get("screenshot")}})
    pick = rec.get("pick")
    if pick and rec.get("status") == "FAILED" and pick.get("options"):
        # The locator matched several elements. Each option is an anchored locator proven to match exactly one
        # element on the live page; a person picks one (never QAVA), and accepting it creates a new version.
        store.add_healing(pid, {"object_id": rec.get("object_id"), "test_id": test_id, "run_id": rid,
                                "node_id": rec.get("node_id"), "kind": "pick_element",
                                "current": rec.get("candidates") or [],
                                "proposed": [o["candidate"] for o in pick["options"]], "confidence": 0.95,
                                "evidence": {"message": "The recorded locator matched several elements on the page. "
                                                        "Pick the one the test means.",
                                             "screenshot": pick.get("screenshot"), "options": pick["options"],
                                             "page": pick.get("page"), "full_page": pick.get("full_page")}})
    cands = rec.get("candidates")
    wi = rec.get("winning_index") or 0
    if rec.get("status") == "PASSED" and isinstance(cands, list) and 0 < wi < len(cands):
        # The primary locator no longer works; a fallback did. Suggest promoting it.
        store.add_healing(pid, {"object_id": rec.get("object_id"), "test_id": test_id, "run_id": rid,
                                "node_id": rec.get("node_id"), "kind": "promote_fallback",
                                "current": cands, "proposed": [cands[wi]] + [c for i, c in enumerate(cands) if i != wi],
                                "confidence": 0.9,
                                "evidence": {"message": f"Primary locator failed; fallback #{wi + 1} matched exactly one element",
                                             "report": rec.get("candidates_report")}})
        if rec.get("object_id"):
            store.flag_object(pid, rec["object_id"])


def _playwright_factory(**kw):
    from core.automation_studio.playwright_driver import PlaywrightDriver
    headless = os.environ.get("STUDIO_HEADLESS", "true").lower() != "false"
    # VAPT-026: this runner lives on the QAVA host, so its browser must not be
    # usable to reach the host's private network. The customer-hosted agent
    # (agent_cli.py) builds its own driver without this guard, by design.
    return PlaywrightDriver(headless=headless, block_private_network=True, **kw)


def _audit(event: str, run: dict, meta: dict) -> None:
    try:
        from core.audit import AuditEvent, audit_log
        audit_log(AuditEvent(event.lower()), run.get("requested_by") or 0, project_id=str(run["project_id"]),
                  resource_id=str(run["id"]), metadata=meta)
    except Exception:
        pass


def work_once(worker_id: str, providers=("local",), driver_factory=None, project_id: Optional[int] = None) -> Optional[str]:
    store.expire_stale_leases()
    run = store.claim_next_run(worker_id, providers, LEASE_SECONDS, project_id=project_id)
    if not run:
        return None
    return execute_run(run, worker_id, driver_factory)


SELF_TEST_RETRY_SECONDS = 60


def _self_test(worker_rec_id: int, self_test: Callable[[], dict]) -> dict:
    # a cold browser launch can take longer than the offline threshold: keep the
    # runner's heartbeat alive while it runs (its state does not change)
    done = threading.Event()

    def _alive():
        while not done.wait(5):
            store.touch_worker_seen(worker_rec_id)
    threading.Thread(target=_alive, daemon=True).start()
    try:
        health = self_test()
    finally:
        done.set()
    store.set_worker_health(worker_rec_id, health)
    store.touch_worker(worker_rec_id, "IDLE" if health.get("ok") else "ERROR")
    if health.get("ok"):
        logger.info("Studio runner self-test passed: %s %s in %s ms", health.get("browser"), health.get("version"),
                    health.get("launch_ms"))
    else:
        logger.warning("Studio runner self-test FAILED: %s", health.get("error"))
    return health


def run_forever(name: str, concurrency: int = 1, poll: float = 2.0, stop: Optional[threading.Event] = None,
                self_test: Optional[Callable[[], dict]] = None) -> None:
    worker_id = f"{name}@{socket.gethostname()}"
    stop = stop or threading.Event()
    self_test = self_test or browser_self_test
    rec = store.upsert_local_worker(worker_id, {"browsers": [], "concurrency": concurrency,
                                                "applications": [k for k, a in adapters.ADAPTERS.items()
                                                                 if a.runtime == "playwright"]})
    logger.info("Studio worker %s started (concurrency %s)", worker_id, concurrency)
    # OPS-015: surface any schedule that fired while no worker was running to
    # claim it, before the first run_due_schedules() silently advances it to
    # its next slot. Best-effort — a DB hiccup here must not stop the worker.
    try:
        service.record_missed_schedules()
    except Exception:
        logger.exception("could not check for missed schedules at worker start")
    # A runner that cannot start a browser is in ERROR and claims nothing; it
    # retries the self-test every SELF_TEST_RETRY_SECONDS and on request.
    health = _self_test(rec["id"], self_test)
    pool = ThreadPoolExecutor(max_workers=concurrency)
    active = set()
    last_sched = 0.0
    while not stop.is_set():
        try:
            active = {f for f in active if not f.done()}
            if not active and (store.worker_health_requested(rec["id"]) or
                               (not health.get("ok") and time.time() - health["checked_at"] > SELF_TEST_RETRY_SECONDS)):
                health = _self_test(rec["id"], self_test)
            if not health.get("ok"):
                store.touch_worker(rec["id"], "ERROR")
                stop.wait(poll)
                continue
            if time.time() - last_sched > 30:
                service.run_due_schedules()
                last_sched = time.time()
            store.touch_worker(rec["id"], "BUSY" if active else "IDLE")
            if len(active) < concurrency:
                store.expire_stale_leases()
                run = store.claim_next_run(worker_id, ("local",), LEASE_SECONDS)
                if run:
                    active.add(pool.submit(execute_run, run, worker_id))
                    continue
        except Exception:
            logger.exception("worker loop error")
        stop.wait(poll)
    pool.shutdown(wait=True)
    try:
        store.touch_worker(rec["id"], "STOPPED")
    except Exception:
        pass


def start_embedded(stop: threading.Event) -> threading.Thread:
    """Development convenience only (STUDIO_EMBEDDED_WORKER=true): the worker in a
    background thread of the web process. Production uses the separate process."""
    t = threading.Thread(target=run_forever, args=("embedded", 1, 2.0, stop), daemon=True, name="studio-worker")
    t.start()
    return t


def main() -> None:
    os.umask(0o077)   # OPS-032: this process also creates/writes evidence files, logs
    ap = argparse.ArgumentParser(description="QAVA Automation Studio worker")
    ap.add_argument("--name", default="local-1")
    ap.add_argument("--concurrency", type=int, default=int(os.environ.get("STUDIO_WORKER_CONCURRENCY", "1")))
    ap.add_argument("--poll", type=float, default=2.0)
    args = ap.parse_args()
    from dotenv import load_dotenv
    load_dotenv()
    # OPS-009: same size-rotating file handler as the web process when
    # LOG_FILE is set (start_studio_worker.sh sets it to studio_worker.log);
    # falls back to the old basicConfig-style stdout logging otherwise, e.g.
    # when the worker is run by hand without the watchdog script.
    if os.environ.get("LOG_FILE"):
        from core.logging_config import configure_logging
        configure_logging()
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from core.database import init_db
    asyncio.run(init_db())
    run_forever(args.name, max(1, min(8, args.concurrency)), args.poll)


if __name__ == "__main__":
    main()
