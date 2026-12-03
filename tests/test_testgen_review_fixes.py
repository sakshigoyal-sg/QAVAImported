"""Regression tests for the test-generation pipeline review (core/test_generator.py,
core/nav_resolver.py, core/document_parser.py, core/output_builder.py,
core/enterprise_provider.py, core/cost_tracker.py, core/debate_engine.py,
validation/*, and the generation-job routes in app.py).

Every LLM call is mocked — nothing here touches the network or spends credits.
"""
import json
import os
import sys
import tempfile
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import core.test_generator as tg


# ─── helpers ──────────────────────────────────────────────────────────────────

def _tc(i, steps=8, **extra):
    base = {
        "tc_name": f"Create supplier invoice number {i} with matching purchase order",
        "test_type": "Positive", "requirement_id": "FR-001", "priority": "P1",
        "steps": [{"step_no": j, "action": "Click 'Save and Close' then verify the record " + "x" * 260,
                   "expected_result": "Invoice saved " + "y" * 200} for j in range(1, steps + 1)],
        "expected_final_outcome": "Invoice is created",
    }
    base.update(extra)
    return base


class _StubKB:
    """KnowledgeBase stand-in: no files, no DB, no embeddings."""
    REUSE_THRESHOLD = 0.85

    def __init__(self, *a, **k):
        pass

    def get_stats(self):
        return {}

    def find_matches_for_requirements(self, *a, **k):
        return {}

    def increment_usage_count(self, *a, **k):
        pass


@pytest.fixture
def fast_env(monkeypatch):
    """Isolate generate_test_cases from KB / knowledge service / sleeps."""
    import core.knowledge_base as kbmod
    monkeypatch.setattr(kbmod, "KnowledgeBase", _StubKB)
    monkeypatch.setattr(tg, "_FAILED_CHUNK_COOLOFF_SECONDS", 0)
    monkeypatch.setattr(tg.time, "sleep", lambda s: None)
    import core.knowledge_service as ks

    def _boom(*a, **k):
        raise RuntimeError("no knowledge service in tests")
    monkeypatch.setattr(ks, "get_context", _boom)
    monkeypatch.delenv("ENABLE_DEBATE_MODE", raising=False)
    return monkeypatch


def _requirements(n_frs=1):
    return {
        "module": "Payables", "release": "26B", "process_name": "Pay supplier",
        "business_processes": [{"id": "BP-001", "name": "Pay supplier invoices"}],
        "functional_requirements": [
            {"id": f"FR-{i:03d}", "process_id": "BP-001", "description": f"Pay invoice variant {i}"}
            for i in range(1, n_frs + 1)
        ],
    }


# ─── JSON parsing / truncation salvage ────────────────────────────────────────

def test_repair_recovers_every_complete_case_even_deep_into_the_cut_case():
    full = json.dumps({"test_scenarios": [], "test_cases": [_tc(i) for i in range(1, 7)]})
    start4 = full.find("number 4 ")
    one_case_len = len(json.dumps(_tc(1)))
    assert one_case_len > 4000          # realistic: a single case is several KB
    # The old repair only looked back 2000 chars from the end, so a cut more than
    # ~2KB into a case lost the whole response.
    for offset in (500, 2500, 4000):
        out = tg._parse_json_with_recovery(full[: start4 + offset], None, "anthropic", "m", "sys", 100)
        assert len(out["test_cases"]) == 3, offset
        assert getattr(out, "truncated", False) is True


def test_repair_closes_containers_in_the_right_order_and_ignores_brackets_in_strings():
    text = '{"a": [{"x": "has [brackets] and {braces}", "steps": [{"n": 1}, {"n": 2'
    repaired = tg._repair_truncated_json(text)
    parsed = json.loads(repaired)
    assert parsed["a"][0]["steps"][0] == {"n": 1}


def test_parse_json_text_is_lenient_about_control_chars_prose_and_trailing_text():
    # raw newline inside a string value (strict json.loads rejects it)
    obj, trunc = tg._parse_json_text('{"a": "line1\nline2"}')
    assert obj["a"] == "line1\nline2" and trunc is False
    # prose before and after the JSON
    obj, trunc = tg._parse_json_text('Here are the cases:\n{"test_cases": []}\nHope this helps!')
    assert obj == {"test_cases": []} and trunc is False
    with pytest.raises(json.JSONDecodeError):
        tg._parse_json_text("")


def test_recovery_call_goes_through_provider_fallback_and_is_repaired(monkeypatch):
    calls = []

    def fake_fallback(call_fn, client, provider, model, sp, up, **kw):
        calls.append(kw.get("call_purpose"))
        return '{"test_cases": [{"tc_name": "a"}, {"tc_name": "b"'      # truncated reply
    monkeypatch.setattr(tg, "_call_with_provider_fallback", fake_fallback)
    out = tg._parse_json_with_recovery("not json at all", None, "anthropic", "m", "sys", 100, user_prompt="p")
    assert calls == ["json_recovery"]
    assert [t["tc_name"] for t in out["test_cases"]] == ["a"]


# ─── retry behaviour ──────────────────────────────────────────────────────────

def test_retry_does_not_sleep_after_the_final_failed_attempt(monkeypatch):
    sleeps = []
    monkeypatch.setattr(tg.time, "sleep", lambda s: sleeps.append(s))
    calls = {"n": 0}

    def always_429():
        calls["n"] += 1
        raise RuntimeError("Error code: 429 - rate_limit_error")
    with pytest.raises(RuntimeError):
        tg._call_with_retry(always_429)
    assert calls["n"] == 3
    assert len(sleeps) == 2            # between attempts only, never after the last


def test_retry_ignores_digits_that_merely_look_like_status_codes(monkeypatch):
    monkeypatch.setattr(tg.time, "sleep", lambda s: pytest.fail("must not back off on a non-transient error"))
    calls = {"n": 0}

    def bad_request():
        calls["n"] += 1
        raise RuntimeError("Invalid request: prompt has 14290 tokens, maximum is 8000")
    with pytest.raises(RuntimeError):
        tg._call_with_retry(bad_request)
    assert calls["n"] == 1


def test_retry_treats_529_overloaded_as_transient(monkeypatch):
    monkeypatch.setattr(tg.time, "sleep", lambda s: None)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 2:
            raise RuntimeError("Error code: 529 - overloaded_error")
        return "ok"
    assert tg._call_with_retry(flaky) == "ok"
    assert calls["n"] == 2


# ─── generate_test_cases robustness ───────────────────────────────────────────

def _install_fake_llm(monkeypatch, n_cases=5, record=None):
    def fake_call_ai(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        if record is not None:
            record.append({"sp": sp, "up": up, "purpose": call_purpose})
        tcs = [_tc(i) for i in range(1, n_cases + 1)]
        for i, t in enumerate(tcs):
            t["tc_name"] = f"Distinct case {i} for {call_purpose}"
        return json.dumps({"test_cases": tcs, "test_scenarios": []})
    monkeypatch.setattr(tg, "call_ai", fake_call_ai)


def test_generation_survives_a_failing_kb_match_engine(fast_env):
    """The match engine is optional. When it failed, kb_reuse_mode_map was never
    bound and every chunk died with a NameError."""
    import core.knowledge_base as kbmod

    class Boom:
        def __init__(self, *a, **k):
            raise RuntimeError("kb unavailable")
    fast_env.setattr(kbmod, "KnowledgeBase", Boom)
    _install_fake_llm(fast_env)
    out = tg.generate_test_cases(object(), "anthropic", "m", _requirements(), {"module": "Payables"})
    assert len(out["test_cases"]) == 5
    assert out["generation_stats"]["chunks_failed"] == 0
    assert all(tc["kb_reuse_mode"] == "NO_KB_MATCH" for tc in out["test_cases"])


def test_chunk_generation_always_ships_the_output_schema(fast_env):
    """Chat + process-map generation build their own system prompt WITHOUT the
    schema while the user prompt says 'match the schema in the system
    instructions'."""
    rec = []
    _install_fake_llm(fast_env, n_cases=9, record=rec)
    sys_prompt = tg.build_system_prompt("Payables", "26B")       # no schema appended
    assert tg.TEST_CASES_OUTPUT_SCHEMA_INSTRUCTIONS not in sys_prompt
    res = tg.generate_test_cases_for_chunk(
        object(), "anthropic", "m", {"business_processes": [], "functional_requirements": [
            {"id": "FR-001", "description": "Pay invoice"}]},
        detected_module="Payables", detected_release="26B", system_prompt=sys_prompt,
        module_prefix="PAY", kb_block="",
    )
    assert res["ok"] and res["tcs"]
    assert rec and all(tg.TEST_CASES_OUTPUT_SCHEMA_INSTRUCTIONS in r["sp"] for r in rec)
    # idempotent: the batch path already appended it
    twice = sys_prompt + tg.TEST_CASES_OUTPUT_SCHEMA_INSTRUCTIONS
    rec.clear()
    tg.generate_test_cases_for_chunk(
        object(), "anthropic", "m", {"business_processes": [], "functional_requirements": [
            {"id": "FR-001", "description": "Pay invoice"}]},
        detected_module="Payables", detected_release="26B", system_prompt=twice,
        module_prefix="PAY", kb_block="")
    assert rec[0]["sp"].count("OUTPUT SCHEMA") == 1


def test_topup_requests_only_missing_slots_and_never_duplicates(fast_env):
    """First pass returns the Positive case but not the mandated Validation
    cases; the top-up must ask for the Validation slots only."""
    frs = [{"id": "FR-001", "description": "Create invoice", "process_id": "BP-001",
            "field_definitions": [{"field": "Supplier", "mandatory": True, "type": "lookup"}],
            "business_rules": ["Invoice amount must not exceed PO tolerance"]}]
    rec = []

    def fake_call_ai(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        rec.append({"purpose": call_purpose, "up": up})
        if call_purpose == "chunk_generation":
            return json.dumps({"test_cases": [_tc(1, test_type="Positive", requirement_id="FR-001")]})
        return json.dumps({"test_cases": [
            _tc(2, test_type="Validation", requirement_id="FR-001", tc_name="Reject invoice with no supplier"),
            _tc(3, test_type="Validation", requirement_id="FR-001", tc_name="Reject invoice over PO tolerance"),
        ]})
    fast_env.setattr(tg, "call_ai", fake_call_ai)
    res = tg.generate_test_cases_for_chunk(
        object(), "anthropic", "m", {"business_processes": [], "functional_requirements": frs},
        detected_module="Payables", detected_release="26B",
        system_prompt=tg.build_system_prompt("Payables", "26B"), module_prefix="PAY", kb_block="")
    purposes = [r["purpose"] for r in rec]
    assert purposes == ["chunk_generation", "chunk_topup"]
    topup_prompt = rec[1]["up"]
    assert "Positive —" not in topup_prompt.split("REQUIRED TEST CASES")[1].split("STEP RULES")[0]
    assert "Validation —" in topup_prompt
    assert len(res["tcs"]) == 3


def test_topup_is_skipped_when_every_mandated_slot_already_has_a_case(fast_env):
    frs = [{"id": "FR-001", "description": "Create invoice", "process_id": "BP-001"}]   # 1 Positive slot only
    rec = []

    def fake_call_ai(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        rec.append(call_purpose)
        return json.dumps({"test_cases": [_tc(1, test_type="Positive", requirement_id="FR-001")]})
    fast_env.setattr(tg, "call_ai", fake_call_ai)
    # expected is forced above what was produced so the top-up path is entered
    fast_env.setattr(tg, "_expected_case_count", lambda *a, **k: 3)
    res = tg.generate_test_cases_for_chunk(
        object(), "anthropic", "m", {"business_processes": [], "functional_requirements": frs},
        detected_module="Payables", detected_release="26B",
        system_prompt=tg.build_system_prompt("Payables", "26B"), module_prefix="PAY", kb_block="")
    assert rec == ["chunk_generation"]          # no second, duplicate-producing call
    assert len(res["tcs"]) == 1


def test_build_chunk_prompt_without_covered_slots_is_unchanged_by_the_topup_support():
    frs = [{"id": "FR-001", "description": "Create invoice", "process_id": "BP-001",
            "field_definitions": [{"field": "Supplier", "mandatory": True}]}]
    reqs = {"business_processes": [{"id": "BP-001", "name": "x"}], "functional_requirements": frs}
    full = tg._build_chunk_prompt("Payables", "26B", reqs, 1, "PAY", "")
    stats = {}
    nothing_covered = tg._build_chunk_prompt("Payables", "26B", reqs, 1, "PAY", "", covered_slots={}, stats_out=stats)
    assert "FR-001: Create invoice" in full and "FR-001: Create invoice" in nothing_covered
    assert stats["slots"] >= 2 and stats["pending_fr_ids"] == ["FR-001"]


def test_malformed_model_output_does_not_kill_the_chunk():
    cleaned = tg._clean_generated_cases([
        "a stray string", None, {"tc_name": "ok", "steps": "Step one\nStep two"},
        {"tc_name": "ok2", "steps": None}, {"tc_name": "ok3", "steps": ["Log in", {"action": "Click"}, None, ""]},
    ])
    assert [t["tc_name"] for t in cleaned] == ["ok", "ok2", "ok3"]
    assert [s["action"] for s in cleaned[0]["steps"]] == ["Step one", "Step two"]
    assert cleaned[1]["steps"] == []
    assert [s["action"] for s in cleaned[2]["steps"]] == ["Log in", "Click"]
    assert tg._clean_generated_cases(None) == []


def test_chunk_with_no_usable_cases_is_a_failed_chunk(fast_env):
    fast_env.setattr(tg, "call_ai", lambda *a, **k: json.dumps({"test_cases": None, "test_scenarios": None}))
    res = tg.generate_test_cases_for_chunk(
        object(), "anthropic", "m", {"business_processes": [], "functional_requirements": [
            {"id": "FR-001", "description": "x"}]},
        detected_module="Payables", detected_release="26B",
        system_prompt=tg.build_system_prompt("Payables", "26B"), module_prefix="PAY", kb_block="")
    assert res["ok"] is False and res["failed_frs"]


def test_sequential_path_isolates_a_crashing_chunk(fast_env):
    """Groq/Cerebras (and single-chunk jobs) take the sequential branch, where one
    exception used to abort the whole run and discard every finished chunk."""
    real = tg.generate_test_cases_for_chunk

    def flaky(client, provider, model, chunk_reqs, **k):
        if any(fr.get("id") == "FR-001" for fr in chunk_reqs["functional_requirements"]):
            raise AttributeError("boom in the first chunk")      # fails on the second pass too
        return real(client, provider, model, chunk_reqs, **k)
    fast_env.setattr(tg, "generate_test_cases_for_chunk", flaky)
    fast_env.setattr(tg, "_PROVIDER_TPM_CEILING", {})      # keep the groq preflight out of this test
    _install_fake_llm(fast_env, n_cases=5)
    reqs = _requirements(n_frs=12)         # several chunks
    # one BP per FR so each FR lands in its own chunk
    reqs["business_processes"] = [{"id": f"BP-{i:03d}", "name": f"P{i}"} for i in range(1, 13)]
    for i, fr in enumerate(reqs["functional_requirements"], 1):
        fr["process_id"] = f"BP-{i:03d}"
    out = tg.generate_test_cases(object(), "groq", "m", reqs, {"module": "Payables"})
    stats = out["generation_stats"]
    assert out["test_cases"], "other chunks must survive"
    assert stats["chunks_attempted"] >= 2
    assert stats["warnings"], "a lost chunk must be reported"
    assert stats["failed_requirements"][0]["id"] == "FR-001"      # recorded for retry-failed


def test_cancel_check_stops_generation_before_any_llm_call(fast_env):
    rec = []
    _install_fake_llm(fast_env, record=rec)
    with pytest.raises(tg.GenerationCancelled):
        tg.generate_test_cases(object(), "anthropic", "m", _requirements(), {"module": "Payables"},
                               cancel_check=lambda: True)
    assert rec == []


def test_cancel_check_stops_extraction():
    class Parsed:
        raw_text = "x" * 100
        filename = "f.docx"
        doc_type_hint = "FDD"
    with pytest.raises(tg.GenerationCancelled):
        tg.extract_requirements(object(), "anthropic", "m", Parsed(), {}, cancel_check=lambda: True)


def test_generation_trace_binding_does_not_leak_when_generation_raises(fast_env):
    from core import call_trace
    fast_env.setattr(tg, "_classify_applicability", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        tg.generate_test_cases(object(), "anthropic", "m", _requirements(), {})
    assert getattr(call_trace._local, "sink", None) is None


def test_scenarios_are_renumbered_uniquely_and_cases_repointed():
    all_sc, all_tc = [], []
    chunk1 = {"scenarios": [{"scenario_id": "TS-001", "scenario_name": "A"}],
              "tcs": [{"tc_name": "x", "scenario_id": "TS-001"}, {"tc_name": "y", "scenario_id": "TS-009"}]}
    chunk2 = {"scenarios": [{"scenario_id": "TS-001", "scenario_name": "B"}],
              "tcs": [{"tc_name": "z", "scenario_id": "TS-001"}]}
    tg._merge_chunk_scenarios(chunk1, all_sc, all_tc)
    tg._merge_chunk_scenarios(chunk2, all_sc, all_tc)
    assert [s["scenario_id"] for s in all_sc] == ["TS-001", "TS-002"]
    assert [t["scenario_id"] for t in all_tc] == ["TS-001", "", "TS-002"]   # undefined reference cleared


def test_synthesized_scenarios_are_derived_not_invented(fast_env):
    def fake(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        return json.dumps({"test_cases": [
            _tc(1, priority="P3", test_type="Security", requirement_id="FR-001"),
            _tc(2, priority="P2", test_type="Positive", requirement_id="FR-001"),
        ], "test_scenarios": []})
    fast_env.setattr(tg, "call_ai", fake)
    fast_env.setattr(tg, "_expected_case_count", lambda *a, **k: 1)
    out = tg.generate_test_cases(object(), "anthropic", "m", _requirements(), {"module": "Payables"})
    scenarios = out["test_scenarios"]
    assert scenarios, "synthesis should have produced a scenario"
    assert scenarios[0]["priority"] == "P2"                    # highest priority actually present
    assert scenarios[0]["test_type"] == "Functional"
    assert all(tc["scenario_id"] == scenarios[0]["scenario_id"] for tc in out["test_cases"])
    assert tg._highest_priority([{"priority": "weird"}, {}]) == ""   # unknown stays unknown


def test_exact_duplicates_are_dropped_but_variants_are_kept():
    kept, dropped = tg._drop_exact_duplicate_cases([
        {"tc_name": "Create Order for Class A", "test_type": "Positive", "requirement_id": "FR-1"},
        {"tc_name": "create order  for class A!", "test_type": "Positive", "requirement_id": "FR-1"},
        {"tc_name": "Create Order for Class B", "test_type": "Positive", "requirement_id": "FR-1"},
        {"tc_name": "Create Order for Class A", "test_type": "Validation", "requirement_id": "FR-1"},
    ])
    assert dropped == 1 and len(kept) == 3


# ─── extraction merge ─────────────────────────────────────────────────────────

def test_multi_pass_extraction_remaps_process_ids_keeps_release_and_reports_failures(monkeypatch):
    class Parsed:
        raw_text = "a" * 28000 + "b" * 28000 + "c" * 10000
        filename = "doc.pdf"
        doc_type_hint = "FDD"
    sections = {
        "a": {"module": "Supply Chain Management", "release": "26B", "process_name": "Receive goods",
              "business_processes": [{"id": "BP-001", "name": "Receiving"}],
              "functional_requirements": [{"id": "FR-001", "process_id": "BP-001", "description": "Receive PO lines"}]},
        "b": {"module": "Inventory Management", "summary": "Second",
              "business_processes": [{"id": "BP-001", "name": "Putaway"}],
              "functional_requirements": [{"id": "FR-001", "process_id": "BP-001", "description": "Put stock away"}]},
    }

    def fake_extract(client, provider, model, sp, text, parsed, section_num, total_sections):
        key = text[0]
        if key == "c":
            raise RuntimeError("provider down")
        return json.loads(json.dumps(sections[key]))
    monkeypatch.setattr(tg, "_extract_section", fake_extract)
    out = tg.extract_requirements(object(), "anthropic", "m", Parsed(), {})
    bps = {bp["name"]: bp["id"] for bp in out["business_processes"]}
    frs = {fr["description"]: fr["process_id"] for fr in out["functional_requirements"]}
    assert frs["Receive PO lines"] == bps["Receiving"]
    assert frs["Put stock away"] == bps["Putaway"]        # was mapped to section 1's BP-001
    assert out["release"] == "26B" and out["process_name"] == "Receive goods"
    assert out["_extraction_failed_sections"] == 1 and out["_extraction_total_sections"] == 3
    assert out["_extraction_all_failed"] is False
    assert out["module"] in ("Supply Chain Management", "Inventory Management")


def test_multi_pass_module_is_a_majority_vote_not_first_section(monkeypatch):
    class Parsed:
        raw_text = "a" * 28000 + "b" * 28000 + "c" * 28000
        filename = "doc.pdf"
        doc_type_hint = "FDD"
    mods = {"a": "SCM", "b": "Inventory Management", "c": "Inventory Management"}
    monkeypatch.setattr(tg, "_extract_section",
                        lambda c, p, m, sp, text, parsed, section_num, total_sections: {"module": mods[text[0]]})
    out = tg.extract_requirements(object(), "anthropic", "m", Parsed(), {})
    assert out["module"] == "Inventory Management"
    assert "release" not in out and "process_name" not in out      # absent beats empty


# ─── prompt requirement JSON ──────────────────────────────────────────────────

def test_compact_requirements_json_never_cuts_the_requirements_or_breaks_json():
    frs = [{"id": f"FR-{i:03d}", "description": "d" * 300,
            "field_definitions": [{"field": f"F{j}", "type": "text"} for j in range(12)]} for i in range(1, 5)]
    reqs = {
        "module": "Payables", "summary": "s" * 3000, "non_functional_requirements": ["n" * 400] * 5,
        "integrations": [{"system": "WMS", "data_exchanged": "x" * 500}] * 6,
        "variant_families": [{"family_name": "F", "values": ["v"] * 12}],
        "business_processes": [{"id": "BP-001", "name": "P", "workflow_steps": ["s" * 200] * 10}],
        "functional_requirements": frs,
    }
    text = tg._compact_requirements_json(reqs)
    parsed = json.loads(text)                                   # always valid JSON
    assert [f["id"] for f in parsed["functional_requirements"]] == [f["id"] for f in frs]
    assert "summary" not in parsed                              # background dropped first
    assert len(text) < 9000
    # old behaviour for contrast: blind cut produced invalid JSON
    with pytest.raises(json.JSONDecodeError):
        json.loads(json.dumps(reqs, separators=(",", ":"))[:7000])


def test_compact_requirements_json_small_input_is_unchanged_content():
    reqs = {"module": "AP", "business_processes": [{"id": "BP-001"}], "functional_requirements": [{"id": "FR-001"}]}
    assert json.loads(tg._compact_requirements_json(reqs)) == reqs


# ─── nav resolver ─────────────────────────────────────────────────────────────

def test_nav_unverified_result_is_not_shared_between_callers():
    import core.nav_resolver as nr
    a = nr.resolve_navigation(module="", business_process="")
    a["primary_navigation"].append("MUTATED")
    a["downstream_instructions"].append("MUTATED")
    a["unverified_items"].append("MUTATED")
    b = nr.resolve_navigation(module="", business_process="")
    assert b["primary_navigation"] == ["[NOT VERIFIED]"]
    assert nr._UNVERIFIED_RESULT["primary_navigation"] == ["[NOT VERIFIED]"]
    assert len(nr._UNVERIFIED_RESULT["downstream_instructions"]) == 1
    assert nr._UNVERIFIED_RESULT["unverified_items"] == ["navigation"]


def _nav_ctx(monkeypatch, text="Navigation: Navigator > Procurement > Purchase Orders > Manage Orders", distance=0.1):
    import core.knowledge_service as ks

    class Ctx:
        chunks = [{"text": text, "distance": distance,
                   "metadata": {"ui_type": "redwood", "url": "https://docs.oracle.com/x", "title": "T"}}]
    monkeypatch.setattr(ks, "get_context", lambda **k: Ctx())
    import core.enterprise_provider as ep
    monkeypatch.setattr(ep, "get_enterprise_providers", lambda *a, **k: [("anthropic", "key", "m")])
    monkeypatch.setattr(tg, "create_ai_client", lambda *a, **k: object())
    persisted = []
    import core.nav_resolver as nr
    monkeypatch.setattr(nr, "_persist_verified_path", lambda *a, **k: persisted.append(a))
    return persisted


def test_nav_synthesis_discards_steps_the_evidence_never_mentions(monkeypatch):
    persisted = _nav_ctx(monkeypatch)
    llm_reply = json.dumps({
        "functional_resolution": {"module": "Purchasing"},
        "redwood_status": "VERIFIED",
        "primary_navigation": ["Navigator", "Procurement", "Purchase Orders", "Hyperdrive Console"],
        "role_security": ["Cosmic Buyer Superuser"],
    })
    monkeypatch.setattr(tg, "_call_with_provider_fallback", lambda *a, **k: llm_reply)
    import core.nav_resolver as nr
    res = nr.resolve_navigation(module="Purchasing", business_process="Manage orders")
    assert "Hyperdrive Console" not in res["primary_navigation"]
    assert [s.lower() for s in res["primary_navigation"]] == ["navigator", "procurement", "purchase orders", "manage orders"]
    assert res["confidence"] == "LOW"
    assert any("Hyperdrive Console" in u for u in res["unverified_items"])
    assert persisted == []          # an unverified path must never be persisted as verified


def test_nav_synthesis_keeps_a_fully_traceable_path_and_persists_it(monkeypatch):
    persisted = _nav_ctx(monkeypatch)
    llm_reply = json.dumps({
        "functional_resolution": {"work_area": "Purchase Orders", "task": "Manage Orders"},
        "redwood_status": "verified",
        "primary_navigation": ["Navigator", "Procurement", "Purchase Orders", "Manage Orders"],
        "alternative_navigation": [["Navigator", "Procurement", "Teleporter"], ["Navigator", "Procurement"]],
        "role_security": ["Procurement"],
        "prerequisites": "A single string, not a list",
    })
    monkeypatch.setattr(tg, "_call_with_provider_fallback", lambda *a, **k: llm_reply)
    import core.nav_resolver as nr
    res = nr.resolve_navigation(module="Purchasing", business_process="Manage orders")
    assert res["confidence"] in ("HIGH", "MEDIUM")
    assert res["redwood_status"] == "VERIFIED"
    assert res["alternative_navigation"] == [["Navigator", "Procurement"]]      # invented alternative dropped
    assert res["prerequisites"] == ["A single string, not a list"]
    assert len(persisted) == 1


def test_nav_synthesis_non_object_json_falls_back_instead_of_raising(monkeypatch):
    _nav_ctx(monkeypatch)
    monkeypatch.setattr(tg, "_call_with_provider_fallback", lambda *a, **k: '["not", "an", "object"]')
    import core.nav_resolver as nr
    res = nr.resolve_navigation(module="Purchasing", business_process="Manage orders")
    assert res["confidence"] in ("LOW", "MEDIUM")
    assert res["unverified_items"] == ["synthesis unavailable — raw extracted candidate only"]


def test_nav_cache_is_single_flight_returns_copies_and_does_not_cache_failures(monkeypatch):
    tg._NAV_RESOLUTION_CACHE.clear()
    tg._NAV_KEY_LOCKS.clear()
    import core.nav_resolver as nr
    calls = {"n": 0}
    gate = threading.Event()

    def slow_resolver(**kw):
        calls["n"] += 1
        gate.wait(2)
        return {"primary_navigation": ["Navigator"], "confidence": "HIGH"}
    monkeypatch.setattr(nr, "resolve_navigation", slow_resolver)
    results = []

    def worker():
        results.append(tg._resolve_chunk_navigation("AP", {"business_processes": [{"name": "Pay"}]}, "26B"))
    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    gate.set()
    for t in threads:
        t.join(5)
    assert calls["n"] == 1                                   # one retrieval + synthesis, not six
    results[0]["primary_navigation"].append("MUTATED")
    assert all("MUTATED" not in r["primary_navigation"] for r in results[1:])
    assert tg._resolve_chunk_navigation("AP", {"business_processes": [{"name": "Pay"}]}, "26B")["primary_navigation"] == ["Navigator"]

    tg._NAV_RESOLUTION_CACHE.clear()

    def failing(**kw):
        raise RuntimeError("transient")
    monkeypatch.setattr(nr, "resolve_navigation", failing)
    assert tg._resolve_chunk_navigation("AP", {"business_processes": [{"name": "Pay"}]}, "26B") is None
    monkeypatch.setattr(nr, "resolve_navigation", lambda **kw: {"primary_navigation": ["Recovered"]})
    assert tg._resolve_chunk_navigation("AP", {"business_processes": [{"name": "Pay"}]}, "26B")["primary_navigation"] == ["Recovered"]
    tg._NAV_RESOLUTION_CACHE.clear()


def test_nav_cache_entries_expire(monkeypatch):
    tg._NAV_RESOLUTION_CACHE.clear()
    import core.nav_resolver as nr
    seq = iter(["first", "second"])
    monkeypatch.setattr(nr, "resolve_navigation", lambda **kw: {"primary_navigation": [next(seq)]})
    assert tg._resolve_chunk_navigation("AP", {}, "26B")["primary_navigation"] == ["first"]
    key = next(iter(tg._NAV_RESOLUTION_CACHE))
    stored_at, value = tg._NAV_RESOLUTION_CACHE[key]
    tg._NAV_RESOLUTION_CACHE[key] = (stored_at - tg._NAV_CACHE_TTL_SECONDS - 1, value)
    assert tg._resolve_chunk_navigation("AP", {}, "26B")["primary_navigation"] == ["second"]
    tg._NAV_RESOLUTION_CACHE.clear()


# ─── provider plumbing ────────────────────────────────────────────────────────

def test_circuit_breaker_expiry_is_race_safe():
    import core.enterprise_provider as ep
    ep._circuit_broken_until["anthropic"] = 0       # already expired
    # two racing readers: the second used to hit KeyError on `del`
    assert ep._is_circuit_broken("anthropic") is False
    ep._circuit_broken_until["anthropic"] = 0
    barrier = threading.Barrier(2)
    errors = []

    def reader():
        try:
            barrier.wait(2)
            ep._is_circuit_broken("anthropic")
        except Exception as e:     # pragma: no cover
            errors.append(e)
    ts = [threading.Thread(target=reader) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(3) for t in ts]
    assert errors == []


def test_oversized_request_with_no_fallback_says_so(monkeypatch):
    import core.enterprise_provider as ep
    monkeypatch.setattr(ep, "get_enterprise_providers", lambda *a, **k: [])
    big = "x" * 60000
    with pytest.raises(RuntimeError, match="too large for groq"):
        tg._call_with_provider_fallback(lambda *a, **k: "never", object(), "groq", "m", "sys", big,
                                        max_tokens=1000, allow_tight_tpm=True)


def test_cost_tracker_counts_prompt_cache_tokens():
    from core.cost_tracker import CostTracker
    t = CostTracker()
    t.record_llm_call("anthropic", "m", input_tokens=1000, output_tokens=1000,
                      cache_read_tokens=10000, cache_write_tokens=0)
    stats = t.stats()
    assert t._daily_tokens == 12000                       # volume includes cached reads
    # cost: (1000 + 1000 + 0.1*10000) * 0.006/1K = 0.018
    assert stats["daily_cost_usd"] == pytest.approx(0.018, abs=1e-6)


# ─── debate fallbacks ─────────────────────────────────────────────────────────

def test_debate_with_no_responding_participant_fails_cleanly_and_caller_falls_back(monkeypatch):
    import core.debate_engine as de
    engine = de.DebateEngine([de.Participant("anthropic", "m"), de.Participant("groq", "m")])
    monkeypatch.setattr(engine, "_parallel_generate", lambda s, u: {})
    res = engine.debate("s", "u")
    assert res.success is False and res.final_output == ""          # was a bare StopIteration

    monkeypatch.setenv("ENABLE_DEBATE_MODE", "true")
    monkeypatch.setattr(de, "_build_engine", lambda *a, **k: engine)
    called = []
    caller = de.get_debate_caller(lambda *a, **k: called.append("single") or "SINGLE", "anthropic", "m", "test_generation")
    assert caller(object(), "anthropic", "m", "s", "u") == "SINGLE"
    assert called == ["single"]

    # an exception from any phase also falls back to the single call
    monkeypatch.setattr(engine, "debate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("synthesis died")))
    assert caller(object(), "anthropic", "m", "s", "u") == "SINGLE"


# ─── validation / quality gate ────────────────────────────────────────────────

def test_validator_never_raises_on_malformed_output(monkeypatch):
    from validation.validator import validate_test_output, validate_impact_output
    monkeypatch.setenv("ENABLE_AI_VALIDATION", "true")
    res = validate_test_output({"test_cases": ["not a dict", None, 7], "test_scenarios": [], "generation_stats": {}})
    assert res.valid in (True, False)          # the contract: a ValidationResult, never an exception
    res2 = validate_impact_output({"impacted_modules": ["x"], "risk_score": 1, "executive_summary": "s"})
    assert hasattr(res2, "valid")
    monkeypatch.setenv("AI_VALIDATION_CONFIDENCE", "not-a-number")
    assert validate_test_output({"test_cases": [], "test_scenarios": [], "generation_stats": {}}).valid is True


def test_hallucination_detector_tolerates_non_dict_entries_and_flags_bare_nav_paths():
    from validation.hallucination_detector import detect_hallucinations
    assert detect_hallucinations({"meta": None, "test_cases": ["x", None], "impacted_modules": ["y"]}) == []
    steps = [{"navigation_path": "Procurement"}, {"navigation_path": "Orders"}, {"navigation_path": "Invoices"}]
    issues = detect_hallucinations({"test_cases": [{"steps": steps + steps}]})
    assert any(f == "test_cases.steps.navigation_path" for f, _ in issues)
    good = [{"navigation_path": "Navigator > Procurement > Orders"}] * 4
    assert not any(f == "test_cases.steps.navigation_path" for f, _ in detect_hallucinations({"test_cases": [{"steps": good}]}))


def _full_tc(**over):
    tc = {"requirement_id": "FR-001", "test_type": "Positive", "kb_reuse_mode": "ADAPT_TO_IMPLEMENTATION",
          "expected_final_outcome": "Done", "test_data": {"Org": "Org10"},
          "steps": [{"action": f"Step {i}", "expected_result": "ok"} for i in range(1, 7)]}
    tc.update(over)
    return tc


def test_quality_gate_flags_unfilled_template_placeholders():
    from validation.applicability_quality_gate import check_test_case
    ok = check_test_case(_full_tc())
    assert ok.verdict == "CONFIRMED"
    bracket = _full_tc(steps=[{"action": "Click [Workarea] then [Page name]", "expected_result": "ok"}] * 6)
    r = check_test_case(bracket)
    assert r.verdict == "PLAUSIBLE" and "[Workarea]" in r.reasons[0]
    schema = _full_tc(steps=[{"action": "Click", "ui_element": "<exact Oracle UI label>", "expected_result": "ok"}] * 6)
    assert check_test_case(schema).verdict == "UNKNOWN_REQUIRES_REVIEW"
    # the deliberate login-URL placeholder is NOT a defect
    login = _full_tc(steps=[{"action": "Log in at https://[instance].oraclecloud.com", "expected_result": "ok"}] * 6)
    assert check_test_case(login).verdict == "CONFIRMED"


def test_kb_leak_check_is_whole_token_and_ignores_values_the_document_names():
    from validation.applicability_quality_gate import check_test_case, token_in_text
    assert token_in_text("Org1", "Org10") is False and token_in_text("Org1", '"Org1"') is True
    kb_match = {"tc": {"test_data_raw": "Org1 and AS54888", "steps_text": ""}}
    tc = _full_tc(test_data={"Org": "Org10", "Item": "AS54888"})
    leaked = check_test_case(tc, kb_match=kb_match).leaked_kb_tokens
    assert leaked == ["AS54888"]                       # Org10 is not Org1
    assert check_test_case(tc, kb_match=kb_match, source_text="items such as as54888 are used").leaked_kb_tokens == []


def test_redaction_marks_only_whole_tokens():
    tc = {"test_data": {"Org": "Org10", "Item": "Org1"}, "steps": [{"action": "Use Org1 and Org10"}]}
    tg._redact_kb_leak(tc, ["Org1"])
    assert tc["test_data"] == {"Org": "Org10", "Item": "Ex. Org1"}
    assert tc["steps"][0]["action"] == "Use Ex. Org1 and Org10"


# ═══════════════════════════════════════════════════════════════════════════════
# Output builders (core/output_builder.py)
# ═══════════════════════════════════════════════════════════════════════════════

def _built_data():
    reqs = {"process_name": "Pay supplier", "summary": "s",
            "functional_requirements": [
                {"id": "FR-001", "description": "Create invoice"},
                {"id": "FR-002", "description": "Approve invoice"},          # no case generated
            ]}
    tcs = [{
        "tc_id": "TC-001", "tc_name": "Create invoice", "test_type": "Positive", "priority": "P1",
        "requirement_id": "FR-001", "scenario_id": "TS-001", "preconditions": "Role A; Data B",
        "quality_gate_verdict": "PLAUSIBLE",
        "steps": [{"step_no": 1, "action": "Click Navigator", "expected_result": "Panel opens"},
                  {"step_no": 1, "action": "Click Payables", "expected_result": None},          # repeated / null
                  "Click Invoices"],                                                               # plain-string step
    }, {
        "tc_id": "TC-002", "tc_name": "Reject invoice", "test_type": "Validation", "priority": "P3",
        "requirement_id": "FR-001", "steps": [{"action": "Save", "expected_result": "Error"}],
    }]
    td = {"test_cases": tcs, "test_scenarios": [{"scenario_id": "TS-001", "scenario_name": "S", "priority": "P2",
                                                  "description": None}],
          "generation_stats": {"warnings": ["2 of 9 requirement group(s) failed during generation and have no test cases."]}}
    return reqs, td


def test_excel_neutralises_formula_text_and_survives_illegal_characters(tmp_path):
    import openpyxl
    from core.output_builder import build_excel
    reqs, td = _built_data()
    td["test_cases"][0]["tc_name"] = "Create\x0cinvoice"                                  # form feed from a PDF
    td["test_cases"][0]["steps"][0]["action"] = '=HYPERLINK("http://evil.example","click")'
    td["test_cases"][0]["steps"][0]["expected_result"] = "z" * 40000
    path = build_excel(reqs, td, {"module": "AP", "oracle_release": "26B", "doc_type": "FDD"}, "j", str(tmp_path))
    wb = openpyxl.load_workbook(path)
    ws = wb["Test Cases"]
    for row in ws.iter_rows():
        for c in row:
            assert c.data_type != "f", f"live formula survived in {c.coordinate}: {c.value!r}"
    assert ws["E2"].value == "Createinvoice"
    long_cell = ws.cell(row=2, column=16).value
    assert len(long_cell) <= 32767 and long_cell.endswith("[truncated]")


def test_excel_traceability_matrix_lists_uncovered_requirements(tmp_path):
    import openpyxl
    from core.output_builder import build_excel
    reqs, td = _built_data()
    path = build_excel(reqs, td, {"module": "AP", "oracle_release": "26B", "doc_type": "FDD"}, "j", str(tmp_path))
    ws = openpyxl.load_workbook(path)["Traceability Matrix"]
    rows = {ws.cell(row=r, column=1).value: [ws.cell(row=r, column=c).value for c in (8, 9)]
            for r in range(2, ws.max_row + 1)}
    assert rows["FR-001"][1] == 2
    assert rows["FR-002"][1] == 0 and rows["FR-002"][0].startswith("NOT COVERED")
    assert ws.auto_filter.ref is not None


def test_excel_summary_shows_warnings_and_quality_gate_and_priorities_are_coloured(tmp_path):
    import openpyxl
    from core.output_builder import build_excel
    reqs, td = _built_data()
    path = build_excel(reqs, td, {"module": "AP", "oracle_release": "26B", "doc_type": "FDD"}, "j", str(tmp_path))
    wb = openpyxl.load_workbook(path)
    summary = {wb["Summary"].cell(row=r, column=1).value: wb["Summary"].cell(row=r, column=2).value
               for r in range(7, wb["Summary"].max_row + 1)}
    assert "failed during generation" in summary["Generation Warnings"]
    assert "1 plausible" in summary["Quality Gate"]
    ws = wb["Test Cases"]
    assert ws["I2"].fill.fgColor.rgb.endswith("FFD6D6")            # P1 red tint
    assert ws["I5"].fill.fgColor.rgb.endswith("DFF3E3")            # P3 green tint (TC-002 first step row)
    # steps numbered by position even though the model repeated step_no=1
    assert [ws.cell(row=r, column=11).value for r in (2, 3, 4)] == [1, 2, 3]
    # scenario priority coloured, missing duration left blank (not an invented 15)
    sc = wb["Test Scenarios"]
    assert sc["E2"].fill.fgColor.rgb.endswith("FFF1CC") and sc["H2"].value in (None, "")


def test_excel_row_height_grows_with_wrapped_text(tmp_path):
    import openpyxl
    from core.output_builder import build_excel
    reqs, td = _built_data()
    td["test_cases"][0]["steps"][0]["action"] = "word " * 120
    path = build_excel(reqs, td, {"module": "AP", "oracle_release": "26B", "doc_type": "FDD"}, "j", str(tmp_path))
    ws = openpyxl.load_workbook(path)["Test Cases"]
    assert ws.row_dimensions[2].height > ws.row_dimensions[3].height
    assert ws.row_dimensions[2].height <= 330


def test_output_file_names_cannot_escape_the_output_directory(tmp_path):
    from core.output_builder import build_excel, build_json, build_word, build_excel_chat
    reqs, td = _built_data()
    params = {"module": "../../Order Mgmt/Ship", "oracle_release": "26B/..", "doc_type": "F:DD"}
    out_dir = tmp_path / "outputs"
    paths = [build_excel(reqs, td, params, "j", str(out_dir)), build_json(reqs, td, params, str(out_dir)),
             build_word(reqs, td, params, "j", str(out_dir)), build_excel_chat(reqs, td, params, "j", str(out_dir))]
    for p in paths:
        assert os.path.dirname(os.path.abspath(p)) == str(out_dir)
        assert os.path.exists(p)
    assert sorted(os.listdir(tmp_path)) == ["outputs"]             # nothing written next to / above it


def test_word_report_handles_nulls_string_preconditions_illegal_chars_and_says_when_capped(tmp_path):
    import docx
    from core.output_builder import build_word, _WORD_MAX_CASES
    reqs, td = _built_data()
    td["test_cases"][0]["tc_name"] = "Bad\x0bchar name"
    many = [dict(td["test_cases"][1], tc_id=f"TC-{i:03d}", tc_name=f"Case {i}") for i in range(3, _WORD_MAX_CASES + 6)]
    td["test_cases"] += many
    path = build_word(reqs, td, {"module": "AP", "oracle_release": "26B", "doc_type": "FDD"}, "j", str(tmp_path))
    d = docx.Document(path)
    paras = [p.text for p in d.paragraphs]
    bullets = [t for t in paras if t.startswith("•")]
    assert bullets[:2] == ["• Role A", "• Data B"]                  # was one bullet per character
    assert any(f"first {_WORD_MAX_CASES} of {len(td['test_cases'])}" in t for t in paras)
    assert any("failed during generation" in t for t in paras)
    assert any("Bad" in t and "\x0b" not in t for t in paras)


def test_json_export_survives_non_json_values(tmp_path):
    from core.output_builder import build_json
    reqs, td = _built_data()
    td["test_cases"][0]["odd"] = {1, 2, 3}
    p = build_json(reqs, td, {"module": "AP"}, str(tmp_path))
    assert json.load(open(p))["test_cases"][0]["tc_id"] == "TC-001"


def test_chat_excel_is_hardened_too(tmp_path):
    import openpyxl
    from core.output_builder import build_excel_chat
    reqs, td = _built_data()
    td["test_cases"][0]["steps"][0]["action"] = "=cmd|' /C calc'!A0"
    path = build_excel_chat(reqs, td, {"module": "AP"}, "j", str(tmp_path))
    ws = openpyxl.load_workbook(path)["Test Cases"]
    assert all(c.data_type != "f" for row in ws.iter_rows() for c in row)


# ═══════════════════════════════════════════════════════════════════════════════
# Document parser (core/document_parser.py)
# ═══════════════════════════════════════════════════════════════════════════════

from core.document_parser import parse_document, validate_upload, DocumentParseError

_BLANK_PDF = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj
4 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj
trailer<</Root 1 0 R/Size 5>>
%%EOF
"""
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600


def _write(tmp_path, name, content):
    p = tmp_path / name
    p.write_bytes(content)
    return str(p)


def test_scanned_pdf_is_an_actionable_error_not_an_empty_document_sent_to_the_model(tmp_path):
    """Page markers alone made raw_text non-empty, so the job's own empty-document
    guard never fired and the model was asked to extract requirements from nothing."""
    with pytest.raises(DocumentParseError) as ei:
        parse_document(_write(tmp_path, "scan.pdf", _BLANK_PDF))
    assert "scanned" in str(ei.value).lower() and "OCR" in str(ei.value)


@pytest.mark.parametrize("name,content,needle", [
    ("old.doc", _OLE, "Save As .docx"),
    ("old.xls", _OLE, "Save As .xlsx"),
    ("locked.docx", _OLE, "password"),
    ("locked.xlsx", _OLE, "password"),
    ("fake.pdf", b"definitely not a pdf", "not a valid PDF"),
    ("bad.docx", b"PK\x03\x04garbage", "could not be opened"),
    ("empty.csv", b"", "empty"),
    ("bundle.zip", b"PK\x03\x04", "Batch upload"),
])
def test_unreadable_files_get_actionable_messages_without_server_paths(tmp_path, name, content, needle):
    path = _write(tmp_path, name, content)
    with pytest.raises(DocumentParseError) as ei:
        parse_document(path)
    assert needle.lower() in str(ei.value).lower()
    assert str(tmp_path) not in str(ei.value)                 # no temp path leaked to the user
    assert isinstance(ei.value, ValueError)                   # old `except ValueError` callers still work


def test_upload_time_validation_rejects_before_a_job_is_queued():
    validate_upload("a.pdf", b"%PDF-1.7 rest")
    validate_upload("a.docx", b"PK\x03\x04rest")
    validate_upload("renamed.doc", b"PK\x03\x04rest")           # an OOXML file with a legacy extension is readable
    for name, data in (("a.pdf", b"hello"), ("a.doc", _OLE), ("a.docx", _OLE), ("a.apk", b"PK"), ("a.csv", b"")):
        with pytest.raises(DocumentParseError):
            validate_upload(name, data)


def test_docx_keeps_tables_in_document_order_and_dedupes_merged_cells(tmp_path):
    import docx
    d = docx.Document()
    d.add_heading("1. Field rules", 1)
    d.add_paragraph("Before the table.")
    t = d.add_table(rows=2, cols=3)
    t.cell(0, 0).merge(t.cell(0, 2))
    t.cell(0, 0).text = "Header spanning three columns"
    t.cell(1, 0).text = "Supplier"; t.cell(1, 1).text = "Mandatory"; t.cell(1, 2).text = "240 chars"
    d.add_paragraph("After the table.")
    p = tmp_path / "t.docx"
    d.save(str(p))
    parsed = parse_document(str(p))
    lines = [ln for ln in parsed.raw_text.split("\n") if ln.strip()]
    assert lines.index("Before the table.") < lines.index("[TABLE]") < lines.index("After the table.")
    assert parsed.raw_text.count("Header spanning three columns") == 1          # was repeated per spanned column
    assert "Supplier | Mandatory | 240 chars" in parsed.raw_text
    assert parsed.tables_found == 1


def test_docx_with_no_text_is_an_error(tmp_path):
    import docx
    d = docx.Document()
    d.add_paragraph("   ")
    p = tmp_path / "e.docx"
    d.save(str(p))
    with pytest.raises(DocumentParseError):
        parse_document(str(p))


def test_xlsx_hidden_sheet_is_tagged_and_trailing_blank_columns_trimmed(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Reqs"
    ws.append(["ID", "Description", None, None, None])
    ws.append(["FR-1", "Create invoice", None, None, None])
    hid = wb.create_sheet("Lookups")
    hid.append(["Net 30"])
    hid.sheet_state = "hidden"
    p = tmp_path / "w.xlsx"
    wb.save(str(p))
    parsed = parse_document(str(p))
    assert "ID | Description\n" in parsed.raw_text and "ID | Description |" not in parsed.raw_text
    assert "Lookups (hidden sheet)" in parsed.raw_text
    assert any("hidden" in w for w in parsed.warnings)


def test_workbook_dimension_reset_failure_does_not_return_partial_input(tmp_path, monkeypatch):
    import openpyxl
    from openpyxl.worksheet._read_only import ReadOnlyWorksheet

    wb = openpyxl.Workbook()
    wb.active.append(["First row"])
    wb.active.append(["A row that might be omitted"])
    path = tmp_path / "requirements.xlsx"
    wb.save(path)

    def fail_reset(sheet):
        raise RuntimeError("private parser diagnostic")

    monkeypatch.setattr(ReadOnlyWorksheet, "reset_dimensions", fail_reset)
    with pytest.raises(DocumentParseError, match="could not be read") as error:
        parse_document(str(path))
    assert "private parser diagnostic" not in str(error.value)


def test_csv_handles_windows_encoding_and_semicolon_delimiter(tmp_path):
    parsed = parse_document(_write(tmp_path, "cp.csv", "name;qty\ncaf\xe9;1\nth\xe9;2\n".encode("cp1252")))
    assert "café | 1" in parsed.raw_text and "name | qty" in parsed.raw_text


def test_workbook_without_values_is_an_error(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    p = tmp_path / "empty.xlsx"
    wb.save(str(p))
    with pytest.raises(DocumentParseError):
        parse_document(str(p))


# ═══════════════════════════════════════════════════════════════════════════════
# core/testgen_support.py — friendly errors, review-queue filter, starter relevance
# ═══════════════════════════════════════════════════════════════════════════════

from core.testgen_support import friendly_generation_error, reviewable_cases, relevant_starter_cases


@pytest.mark.parametrize("exc,needle", [
    (RuntimeError("Error code: 401 - {'type': 'authentication_error', 'message': 'invalid x-api-key'}"), "rejected the API key"),
    (RuntimeError("Your credit balance is too low to access the Anthropic API"), "no remaining credit"),
    (RuntimeError("Error code: 429 - Rate limit reached ... tokens per day (TPD): Limit 100000"), "quota is used up"),
    (RuntimeError("Error code: 413 - Request too large for model gpt-oss (TPM): Limit 12000, Requested 13116"), "too large"),
    (RuntimeError("Error code: 429 - rate_limit_error"), "rate-limiting"),
    (RuntimeError("Error code: 529 - overloaded_error"), "rate-limiting or overloaded"),
    (TimeoutError("Request timed out."), "took too long"),
    (ConnectionError("Connection error."), "network"),
    (RuntimeError("model_not_found: the model has been decommissioned"), "model is not available"),
    (json.JSONDecodeError("Expecting value", "", 0), "structured test cases"),
    (ValueError("Unsupported AI provider: foo. Use 'anthropic' or 'openai'."), "Unsupported AI provider"),
    (DocumentParseError("This PDF is scanned. Run OCR."), "Run OCR"),
    (tg.GenerationCancelled(), "Cancelled by user."),
])
def test_friendly_generation_error_names_the_problem_and_the_fix(exc, needle):
    assert needle in friendly_generation_error(exc)


def test_unrecognised_errors_never_leak_their_raw_text():
    msg = friendly_generation_error(RuntimeError("KeyError at /home/user/secret/app/core/x.py line 12: 'db_password'"))
    assert "secret" not in msg and "db_password" not in msg and "contact support" in msg
    # a numeric status code only counts as a whole token
    assert "rejected" not in friendly_generation_error(RuntimeError("batch of 14012 rows failed"))


def test_review_queue_excludes_unusable_cases_but_keeps_flagged_usable_ones():
    td = {"test_cases": [
        {"tc_id": "1", "quality_gate_verdict": "CONFIRMED"},
        {"tc_id": "2", "quality_gate_verdict": "PLAUSIBLE", "quality_gate_reasons": ["Only 2 step(s)"]},
        {"tc_id": "3", "quality_gate_verdict": "UNKNOWN_REQUIRES_REVIEW", "quality_gate_reasons": ["No steps generated."]},
        {"tc_id": "4", "quality_gate_verdict": "UNKNOWN_REQUIRES_REVIEW",
         "quality_gate_reasons": ["Possible KB-example data leak, unadapted values: AS54888"]},
        {"tc_id": "5", "quality_gate_verdict": "UNKNOWN_REQUIRES_REVIEW",
         "quality_gate_reasons": ["Unfilled template placeholder text in the case: [Workarea]"]},
        {"tc_id": "6", "quality_gate_verdict": "UNKNOWN_REQUIRES_REVIEW",
         "quality_gate_reasons": ["No requirement_id and no documented custom/KB origin."]},
    ], "generation_stats": {"x": 1}}
    kept, removed = reviewable_cases(td)
    assert removed == 3
    assert [t["tc_id"] for t in kept["test_cases"]] == ["1", "2", "6"]
    assert kept["generation_stats"] == {"x": 1}
    assert len(td["test_cases"]) == 6                      # the job's own output is untouched


def test_scenario_builder_only_gets_starter_cases_that_relate_to_the_scenario():
    library = {
        "Create Standard Purchase Order with Approval": {"sub_module": "Purchase Orders"},
        "Cancel Purchase Order Line": {"sub_module": "Purchase Orders"},
        "Run Depreciation for Fixed Assets Book": {"sub_module": "Assets"},
        "Receive Inventory Transfer": {"sub_module": "Receiving"},
        "malformed": "not a dict",
    }
    scenario = "Create a standard purchase order for office supplies and route it for approval"
    picked = relevant_starter_cases(library, scenario)
    # the two purchase-order cases share >= 2 meaningful words with the scenario; the unrelated
    # Fixed Assets / Receiving cases (previously ALL prepended) share none
    assert sorted(picked) == ["Cancel Purchase Order Line", "Create Standard Purchase Order with Approval"]
    assert relevant_starter_cases(library, "") == {}
    assert relevant_starter_cases(None, scenario) == {}


# ═══════════════════════════════════════════════════════════════════════════════
# Section mode, debate fallback, project-mandate top-up
# ═══════════════════════════════════════════════════════════════════════════════

def test_section_mode_warns_about_content_beyond_the_window_and_reports_failed_sections(fast_env):
    import core.enterprise_provider as ep
    fast_env.setattr(ep, "get_enterprise_providers", lambda *a, **k: [])
    sections = [
        {"section_name": "Short Section", "content": "x" * 500, "index": 0},
        {"section_name": "Long Section", "content": "y" * 7000, "index": 1},
        {"section_name": "Broken Section", "content": "z" * 400, "index": 2},
    ]
    reqs = {"module": "Inventory", "release": "26B", "_doc_sections": sections,
            "functional_requirements": [], "business_processes": []}

    def fake(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        if "SECTION: Broken Section" in up:
            raise RuntimeError("provider exploded")
        tcs = [_tc(i, tc_name=f"{'Long' if 'Long Section' in up else 'Short'} case {i} {call_purpose}",
                   test_type=t) for i, t in enumerate(["Positive", "Validation", "Boundary", "Security", "Positive"], 1)]
        for t in tcs:
            t["requirement_id"] = "FR-001"
        return json.dumps({"test_cases": tcs})
    fast_env.setattr(tg, "call_ai", fake)
    out = tg.generate_test_cases(object(), "anthropic", "m", reqs, {"module": "Inventory"})
    stats = out["generation_stats"]
    assert stats["sections_covered"] == 2
    assert stats["chunks_attempted"] == 3 and stats["chunks_failed"] == 1
    assert any("Long Section" in w and "7,000" in w and "NOT covered" in w for w in stats["warnings"])
    assert any("1 of 3 requirement group" in w for w in stats["warnings"])
    assert stats["failed_requirements"] and stats["failed_requirements"][0]["id"] == "FR-001"
    assert len(out["test_cases"]) == 10


def test_a_failing_debate_falls_back_to_a_single_model_call_instead_of_losing_the_chunk(fast_env):
    fast_env.setenv("ENABLE_DEBATE_MODE", "true")
    fast_env.setenv("DEBATE_COST_AWARE_GATING", "false")

    def broken_debate_caller(*a, **k):
        def _call(*args, **kw):
            raise RuntimeError("all debate participants failed")
        return _call
    fast_env.setattr(tg, "_get_debate_caller", broken_debate_caller)
    _install_fake_llm(fast_env, n_cases=5)
    out = tg.generate_test_cases(object(), "anthropic", "m", _requirements(), {"module": "Payables"})
    assert len(out["test_cases"]) == 5
    assert out["generation_stats"]["chunks_failed"] == 0
    assert any(c.get("debate_fallback") for c in out["generation_stats"]["diagnostics"]["chunk_trace"])


def test_project_mandate_topup_tells_the_model_what_already_exists(monkeypatch):
    seen = {}

    def fake_fallback(call_fn, client, provider, model, sp, up, **kw):
        seen["prompt"] = up
        return json.dumps({"test_cases": [_tc(9, tc_name="Brand new missing case")]})
    monkeypatch.setattr(tg, "_call_with_provider_fallback", fake_fallback)
    mandate = [{"code": "TC-01", "name": "Standard flow", "description": "d"},
               {"code": "TC-02", "name": "3PL flow", "description": "d"}]
    frs = [{"id": "FR-001", "description": "Receive goods", "process_id": "BP-001"}]
    existing = [_tc(1, tc_name="Already written standard flow case")]
    added, _sc, failed = tg._topup_chunk(
        object(), "anthropic", "m",
        chunk_requirements={"business_processes": [], "functional_requirements": frs},
        frs=frs, tcs=existing, expected=2, got=1, detected_module="Inventory", detected_release="26B",
        module_prefix="INV", kb_block="", section_name="", context_block="CLIENT CONTEXT",
        test_type_mandate=mandate, fr_matches={}, variant_families=None, tc_id_start=1,
        system_prompt="sys")
    assert [t["tc_name"] for t in added] == ["Brand new missing case"] and failed == []
    assert "ALREADY GENERATED" in seen["prompt"] and "Already written standard flow case" in seen["prompt"]
    assert seen["prompt"].startswith("CLIENT CONTEXT")


def test_topup_failure_reports_only_the_requirements_that_still_have_gaps(monkeypatch):
    def always_fails(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(tg, "_call_with_provider_fallback", always_fails)
    frs = [{"id": "FR-001", "description": "A", "process_id": "BP-001"},
           {"id": "FR-002", "description": "B", "process_id": "BP-001",
            "field_definitions": [{"field": "Supplier", "mandatory": True}]}]
    # FR-001's only slot (Positive) is covered; FR-002 has a Positive + a Validation slot, only Positive covered
    existing = [_tc(1, requirement_id="FR-001", test_type="Positive"),
                _tc(2, requirement_id="FR-002", test_type="Positive")]
    added, _sc, failed = tg._topup_chunk(
        object(), "anthropic", "m",
        chunk_requirements={"business_processes": [], "functional_requirements": frs},
        frs=frs, tcs=existing, expected=3, got=2, detected_module="Payables", detected_release="26B",
        module_prefix="PAY", kb_block="", section_name="", context_block="",
        test_type_mandate=None, fr_matches={}, variant_families=None, tc_id_start=1, system_prompt="sys")
    assert added == [] and [f["id"] for f in failed] == ["FR-002"]


# ── G1-2: durable, queryable record of which provider served each call ──────

def test_record_provider_call_writes_a_durable_telemetry_row(monkeypatch):
    seen = {}

    def fake_record(**kwargs):
        seen.update(kwargs)
    import core.database as _db
    monkeypatch.setattr(_db, "record_telemetry_event_sync", fake_record)

    tg._record_provider_call("anthropic", "claude-opus-5-5", "test_generation", 1234)
    assert seen["event_type"] == "provider_call"
    assert seen["provider"] == "anthropic"
    assert seen["model"] == "claude-opus-5-5"
    assert seen["job_type"] == "test_generation"
    assert seen["duration_ms"] == 1234
    assert seen.get("error") is None


def test_record_provider_call_on_failure_carries_the_error(monkeypatch):
    seen = {}

    def fake_record(**kwargs):
        seen.update(kwargs)
    import core.database as _db
    monkeypatch.setattr(_db, "record_telemetry_event_sync", fake_record)

    tg._record_provider_call("groq", "m", "impact_analysis", 50, error="rate limited")
    assert seen["error"] == "rate limited"
    assert seen["job_type"] == "impact_analysis"


def test_record_provider_call_never_raises_even_if_telemetry_write_fails(monkeypatch):
    import core.database as _db

    def boom(**kwargs):
        raise RuntimeError("db is down")
    monkeypatch.setattr(_db, "record_telemetry_event_sync", boom)
    tg._record_provider_call("anthropic", "m", "video_analysis", 1)  # must not raise


def test_call_ai_records_a_provider_call_on_success(monkeypatch):
    seen = {}

    def fake_impl(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        return "ok"
    monkeypatch.setattr(tg, "_call_ai_impl", fake_impl)

    def fake_record_provider_call(provider, model, call_purpose, duration_ms, error=None):
        seen.update(provider=provider, model=model, call_purpose=call_purpose, error=error)
    monkeypatch.setattr(tg, "_record_provider_call", fake_record_provider_call)

    out = tg.call_ai(object(), "anthropic", "claude-opus-5-5", "sys", "user", call_purpose="test_generation")
    assert out == "ok"
    assert seen == {"provider": "anthropic", "model": "claude-opus-5-5",
                    "call_purpose": "test_generation", "error": None}


def test_call_ai_records_a_provider_call_on_failure(monkeypatch):
    seen = {}

    def fake_impl(*a, **k):
        raise RuntimeError("provider exploded")
    monkeypatch.setattr(tg, "_call_ai_impl", fake_impl)

    def fake_record_provider_call(provider, model, call_purpose, duration_ms, error=None):
        seen.update(provider=provider, model=model, error=error)
    monkeypatch.setattr(tg, "_record_provider_call", fake_record_provider_call)

    with pytest.raises(RuntimeError):
        tg.call_ai(object(), "groq", "m", "sys", "user", call_purpose="impact_analysis")
    assert seen["provider"] == "groq" and "provider exploded" in seen["error"]


def test_call_ai_refuses_a_disallowed_provider_even_called_directly(monkeypatch):
    # G1-2 (2026-11-23): the mandatory, fail-closed gateway check — this must
    # hold even if a caller bypasses get_enterprise_providers()'s own
    # filtering entirely and hands call_ai() a disallowed provider directly.
    from core.enterprise_provider import ProviderNotAllowedError
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")

    def fake_impl(*a, **k):
        raise AssertionError("must never reach the real provider dispatch")
    monkeypatch.setattr(tg, "_call_ai_impl", fake_impl)

    with pytest.raises(ProviderNotAllowedError):
        tg.call_ai(object(), "groq", "m", "sys", "user", call_purpose="test_generation")


def test_call_ai_allows_a_listed_provider(monkeypatch):
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic,groq")
    monkeypatch.setattr(tg, "_call_ai_impl", lambda *a, **k: "ok")
    assert tg.call_ai(object(), "groq", "m", "sys", "user") == "ok"


def test_call_ai_applies_gateway_data_minimization_when_enabled(monkeypatch):
    # G1-6 (2026-11-23): minimization now runs inside call_ai() itself, so it
    # covers every caller, not only the 3 document-text call sites that
    # already pre-minimize their own raw text.
    monkeypatch.setenv("ENABLE_DATA_MINIMIZATION", "true")
    seen = {}

    def fake_impl(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        seen["system_prompt"] = sp
        seen["user_prompt"] = up
        return "ok"
    monkeypatch.setattr(tg, "_call_ai_impl", fake_impl)

    tg.call_ai(object(), "anthropic", "m", "contact j.smith@example.com for help",
               "customer SSN is 123-45-6789", call_purpose="test_generation")
    assert "j.smith@example.com" not in seen["system_prompt"]
    assert "[REDACTED_EMAIL]" in seen["system_prompt"]
    assert "123-45-6789" not in seen["user_prompt"]
    assert "[REDACTED_SSN]" in seen["user_prompt"]


def test_call_ai_skips_minimization_when_disabled(monkeypatch):
    monkeypatch.delenv("ENABLE_DATA_MINIMIZATION", raising=False)
    seen = {}

    def fake_impl(client, provider, model, sp, up, max_tokens=4096, call_purpose="", temperature=0.25):
        seen["user_prompt"] = up
        return "ok"
    monkeypatch.setattr(tg, "_call_ai_impl", fake_impl)

    tg.call_ai(object(), "anthropic", "m", "sys", "SSN 123-45-6789", call_purpose="test_generation")
    assert seen["user_prompt"] == "SSN 123-45-6789"
