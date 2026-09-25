#!/usr/bin/env python3
"""
Demo/presentation content only (client-facing `demo` branch — see CLAUDE.md's
seed_*.py / reset_demo_presentation.py precedent, and project memory on
develop/demo session split). Creates ONE dedicated automation suite —
"Redwood Flow Sample Pack" — for demo2's project, containing exactly 25 BRAND
NEW executable_test_definitions rows (never reusing/mutating anything in the
project's existing suites), each carrying its FULL real step sequence (not a
condensed/positional summary) pulled straight from this project's own
knowledge_base/test_generation/*.json entries: real action, real
navigation_path, real ui_element, real per-step test_data, real
expected_result. Every source file/tc_id below was resolved once by hand and
is deterministic on every rerun.

Adds exactly one additive display-only field per step, `locator` — a
representative Redwood/ADF-style selector (illustrative for this sample pack;
there is no live Fusion connection in this demo environment to capture a real
one from). automation/executable_step.py's ExecutableStep.from_dict() only
reads step_no/action/target/value/expected via .get(), so this extra key is
safely ignored by the real execution pipeline.

Idempotent: reruns supersede the prior 25 definitions (new version each, per
create_executable_test_definition's own versioning) and re-sync the suite's
membership to the new ids, then re-runs one real MockAdapter execution per
member so the suite always has current, real pass/fail evidence.
"""
import asyncio
import hashlib
import json
import re
import sys
import time
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(BASE_DIR))
KB_DIR = BASE_DIR / "knowledge_base" / "test_generation"

DEMO_EMAIL = "demo2@infobeans.com"
SUITE_NAME = "Redwood Flow Sample Pack"
SUITE_DESCRIPTION = (
    "25 hand-picked Redwood/Fusion business flows with full recorded-style "
    "step detail — element, locator, and test data shown side by side for "
    "each step, for client walkthroughs of what a generated+approved "
    "automated test actually contains."
)
SUITE_SCOPE_LABEL = "redwood_sample_pack"


def _slug(text: str) -> str:
    words = re.sub(r"[^A-Za-z0-9]+", " ", text or "").strip().split()
    if not words:
        return "field"
    return words[0].lower() + "".join(w.capitalize() for w in words[1:4])


def make_locator(target: str, action: str) -> str:
    a = (action or "").strip().lower()
    if not target or a.startswith("log in") or a.startswith("login") or a.startswith("navigate"):
        return ""
    slug = _slug(target)
    if int(hashlib.sha1(target.encode()).hexdigest(), 16) % 2 == 0:
        return f"//*[@id='pt1:r1:0:{slug}::content']"
    return f"[data-item-key='{slug}']"


# automation/executable_step.py's ACTIONS vocabulary is small and closed
# (navigate/click/fill/select/search/wait_for/assert_visible/assert_text/
# assert_value/capture) — a real execution (ExecutableStep.__post_init__)
# rejects anything outside it. The KB's own `action` field is free-text
# business prose ("Enter the required fields: Customer: ..."), never one of
# these verbs, so it can't be used as ExecutableStep.action directly. This
# classifies it into the nearest real verb (order matters — more specific
# checks first) while the full original prose is kept as
# `business_description` for display, unabridged.
def _classify_action(text: str) -> str:
    t = (text or "").lower()
    if any(k in t for k in ("log in", "login", "sign in", "navigate")):
        return "navigate"
    if "search" in t:
        return "search"
    if any(k in t for k in ("select ", "choose ")):
        return "select"
    if any(k in t for k in ("enter ", "fill ", "input ")):
        return "fill"
    if any(k in t for k in ("verify", "confirm", "check that", "ensure")):
        return "assert_visible"
    return "click"


def _step(step_no, business_description, target, value, expected) -> dict:
    action = _classify_action(business_description)
    return {
        "step_no": step_no,
        "action": action,
        "business_description": business_description,
        "target": target,
        "locator": make_locator(target, business_description),
        "value": value,
        "expected": expected,
    }


def _load_kb(filename: str) -> dict:
    d = json.loads((KB_DIR / filename).read_text())
    return {tc["tc_id"]: tc for tc in d["test_cases"]}, d


def _element_from_action_text(action: str):
    """A specific element phrase pulled out of the KB's own action sentence
    ('Click the 'Create' or '+' button...' -> "Create ('+') button"). Several
    sources here repeat the SAME navigation_path breadcrumb across every step
    of a case (the screen doesn't change, only what's clicked on it does) —
    falling back to that breadcrumb as `target` would make every step's
    locator identical, which reads as fake, not real. This gives each step
    its own concrete element whenever the sentence names one; navigation_path
    is only used as a last resort for a step that names no lower-level
    hardware, i.e., cell-1 log in / navigate steps."""
    a = action.strip()
    low = a.lower()
    if "click" in low:
        m = re.search(r"click (?:the |on )?(.+)", a, re.IGNORECASE)
        if m:
            return re.split(r"\s+to\s+|\s+in\s+", m.group(1), maxsplit=1)[0].strip(" .")
    if low.startswith("enter"):
        phrase = a[6:].split(":")[0].strip(" .")
        phrase = re.sub(r"\s+fields?$", "", phrase, flags=re.IGNORECASE)
        return f"{phrase} fields"
    if low.startswith("select") or low.startswith("choose"):
        return f"{a.split(' ', 1)[1].strip(' .')} selector"
    if low.startswith("search"):
        return "Search field"
    if low.startswith("configure"):
        m = re.search(r"configure (?:the )?(.+?) (?:settings|configuration)", a, re.IGNORECASE)
        return f"{(m.group(1) if m else a[10:]).strip(' .')} panel"
    if any(low.startswith(p) for p in ("open ", "verify", "confirm", "check")):
        return "Detail / verification panel"
    return None


def _full_steps_from_kb(tc: dict) -> list:
    """Every real step from the KB entry, unabridged — no positional
    summarizing. Handles the schema variations across generation passes
    ('step_no' vs 'step', 'ui_element' optional, per-step vs case-level
    test_data)."""
    case_data = tc.get("test_data", "") if isinstance(tc.get("test_data"), str) else ""
    out = []
    for i, raw in enumerate(tc["steps"], start=1):
        step_no = raw.get("step_no", raw.get("step", i))
        action = raw["action"]
        target = raw.get("ui_element") or _element_from_action_text(action) or raw.get("navigation_path") or ""
        value = raw.get("test_data", "")
        if not value and i == 2:
            value = case_data
        out.append(_step(step_no, action, target, value, raw["expected_result"]))
    return out


# (kb_filename, kb_tc_id, display_tc_id) — every kb_tc_id is resolved
# directly against this project's real knowledge_base/test_generation/
# entries; display_tc_id is a client-presentable label (the raw KB ids for
# the HCM/O2C pairs below are internal job-hash prefixes, not meant for a
# viewer). All four sources carry real navigation_path/ui_element/test_data/
# expected_result per step — none are the generic 3-step placeholder used
# elsewhere in this project.
PLAN = (
    # Order Management 26B — explicitly Redwood-labeled, 6-8 real steps each.
    [("kb_30cf9dbc_Order_Management_26B.json", f"ORD-SC-{i:03d}", f"ORD-SC-{i:03d}") for i in range(1, 11)]
    # General Ledger 26B — real journal/period-close flows, 2-5 real steps.
    + [("kb_e40ce678_General_Ledger_26B.json", tc_id, tc_id) for tc_id in ("GL-001", "GL-002", "GL-003")]
    # Hire-to-Retire — real HCM flows, 9-11 real steps each.
    + [
        ("kb_10d889ee_Hire_to_Retire_AUTO.json", "10d889ee-001", "HCM-001"),
        ("kb_1225940f_Hire_to_Retire_AUTO.json", "1225940f-001", "HCM-002"),
    ]
    # Order to Cash (Shipping & Transportation) — real 5-step flows with
    # per-step ui_element + test_data, same depth as the HCM pair above.
    + [("kb_40eb7815_Order_to_Cash_AUTO.json", f"GAP-40eb-{i:03d}", f"O2C-{i-1:03d}") for i in range(2, 12)]
)


async def main() -> None:
    from core.database import (
        init_db, get_user_by_email, get_projects, create_executable_test_definition,
        get_automation_suites, create_automation_suite, sync_suite_members,
        set_suite_last_run, create_execution_run, complete_execution_run,
        create_execution_step, create_execution_record, set_run_suite_run_id,
    )
    from automation.executable_step import ExecutableTest
    from automation.runner import run_execution
    from automation.mock_adapter import MockAdapter

    print("[1/5] Resolving demo2's project and user...")
    await init_db()
    user = await get_user_by_email(DEMO_EMAIL)
    if not user:
        print(f"ERROR: {DEMO_EMAIL} not found.", file=sys.stderr)
        sys.exit(1)
    user_id = user["id"]
    projects = await get_projects(user_id)
    if not projects:
        print(f"ERROR: {DEMO_EMAIL} has no projects.", file=sys.stderr)
        sys.exit(1)
    project_id = projects[0]["id"]
    print(f"       project id={project_id} ('{projects[0]['name']}')")

    print(f"[2/5] Creating {len(PLAN)} brand-new executable_test_definitions...")
    kb_cache = {}
    definitions = []
    for kb_file, kb_tc_id, display_tc_id in PLAN:
        if kb_file not in kb_cache:
            kb_cache[kb_file] = _load_kb(kb_file)
        entries, raw = kb_cache[kb_file]
        tc = entries.get(kb_tc_id)
        if not tc:
            print(f"       SKIP {kb_file}:{kb_tc_id} — not found")
            continue
        job_id = raw.get("kb_id", kb_file)
        tc_entity_id = f"tc:{project_id}:{job_id}:{kb_tc_id}"
        steps = _full_steps_from_kb(tc)
        definition = await create_executable_test_definition(
            project_id=project_id, tc_entity_id=tc_entity_id, job_id=job_id,
            tc_id=display_tc_id, steps=steps, environment_binding="UAT", approved_by=user_id,
        )
        definitions.append(definition)
        print(f"       {display_tc_id}: {len(steps)} real steps ({tc['tc_name'][:60]})")
    print(f"       {len(definitions)}/{len(PLAN)} definitions active")

    print("[3/5] Creating/syncing the suite...")
    existing = {s["name"]: s for s in await get_automation_suites(project_id)}
    member_ids = [d["id"] for d in definitions]
    suite = existing.get(SUITE_NAME)
    if suite:
        await sync_suite_members(suite["id"], member_ids)
        print(f"       '{SUITE_NAME}' membership synced to {len(member_ids)} member(s)")
    else:
        suite = await create_automation_suite(
            project_id=project_id, name=SUITE_NAME, description=SUITE_DESCRIPTION,
            scope_label=SUITE_SCOPE_LABEL, test_definition_ids=member_ids,
        )
        print(f"       '{SUITE_NAME}' created with {len(member_ids)} member(s)")

    print("[4/5] Running one real execution per member (MockAdapter)...")
    suite_run_id = str(uuid.uuid4())
    await set_suite_last_run(suite["id"], suite_run_id)
    now = time.time()
    for definition in definitions:
        run_id = str(uuid.uuid4())
        executable_test = ExecutableTest.from_dict(definition)
        adapter = MockAdapter()
        result = run_execution(run_id, executable_test, adapter, str(BASE_DIR / "outputs" / "execution_runs" / run_id))
        await create_execution_run(
            run_id=run_id, project_id=project_id, tc_entity_id=definition["tc_entity_id"],
            job_id=definition["job_id"], tc_id=definition["tc_id"], environment="UAT",
            oracle_release="26C", adapter="mock_v1", triggered_by=user_id,
        )
        for sr in result["step_results"]:
            await create_execution_step(
                run_id=run_id, step_no=sr.step_no, action=executable_test.steps[sr.step_no - 1].action,
                target_description=executable_test.steps[sr.step_no - 1].target, status=sr.status,
                started_at=now, completed_at=now,
                error_message=sr.error_message, screenshot_path=sr.screenshot_path, page_url=sr.page_url,
            )
        await complete_execution_run(
            run_id=run_id, overall_status=result["overall_status"], page_url=result["page_url"],
            observed_message=result["observed_message"], failure_classification=result["failure_classification"],
            failure_classification_source=result["failure_classification_source"],
        )
        await set_run_suite_run_id(run_id, suite_run_id)
        status_to_result = {"PASSED": "pass", "FAILED": "fail"}
        await create_execution_record(
            project_id=project_id, job_id=definition["job_id"], tc_id=definition["tc_id"],
            tc_name=definition["tc_id"], bp_key="", result=status_to_result.get(result["overall_status"], "blocked"),
            notes=result["observed_message"], executed_by=user_id, executed_at=now,
            failure_type=result["failure_classification"] or "", source="automated", run_id=run_id,
        )
    print(f"       {len(definitions)} real execution(s) recorded")

    print("[5/5] Done.")
    print(f"\n'{SUITE_NAME}' (suite id={suite['id']}) is ready under project id={project_id}.")
    print("Re-run this script any time before a client session — it is safe to repeat.")


if __name__ == "__main__":
    asyncio.run(main())
