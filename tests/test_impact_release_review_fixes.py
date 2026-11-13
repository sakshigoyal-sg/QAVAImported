"""
Release Impact / Release Intelligence review fixes (2026-11).

Covers, with every LLM call mocked and no dependence on data/portal.db:

  * the honesty bug — an analysis whose LLM calls all failed used to finish as a
    *completed* job reporting "0 modules impacted" (now ImpactAnalysisError /
    partial / not-assessed flags);
  * scale — token-budgeted excerpt chunking, deterministic merge, retry policy;
  * severity calibration (force-locked verdicts survive, risk scores refreshed,
    actions generated from the calibrated severities);
  * robustness against malformed LLM output;
  * AI-capability provenance / no placeholder row, deprecated-item double count;
  * Excel/Word usability + formula hardening + filename safety;
  * release catalogue / calendar / diff / knowledge-ranking / ingester edge cases.
"""
import asyncio
import json
import os
import re
import threading
from datetime import date, datetime

import pytest

import core.impact_analyzer as ia
import core.impact_chunking as ic
import core.impact_result_utils as iru


# ─── helpers ─────────────────────────────────────────────────────────────────

def _mod(name, severity="Medium", **kw):
    base = {
        "module_name": name, "pillar": "Financials", "severity": severity,
        "change_type": "Enhancement", "transaction_impact": "Medium", "financial_impact": "Low",
        "integration_impact": False, "ui_impact": "Low", "ai_impact": False,
        "impact_description": f"{name} changed in a way that needs review.",
        "key_changes": [f"{name} change one"], "affected_features": [f"{name} screen"],
        "source_citation": "Inferred — verify against Oracle docs",
    }
    base.update(kw)
    return base


def _llm_json(modules=(), configs=(), integrations=(), regression=(), actions=(), **extra):
    data = {
        "release_version": "31A", "analysis_date": "2026-11-04", "document_summary": "A summary.",
        "overall_risk": "Medium", "executive_summary": "An executive summary.",
        "impacted_modules": list(modules), "impacted_configurations": list(configs),
        "impacted_integrations": list(integrations), "regression_test_areas": list(regression),
        "recommended_actions": list(actions),
    }
    data.update(extra)
    return json.dumps(data)


@pytest.fixture
def isolated(monkeypatch):
    """Everything outside the LLM that analyze_release_impact touches (KB, KG,
    vector store, ingestion crawler) is stubbed so the test is hermetic."""
    monkeypatch.setenv("IMPACT_FAILED_CHUNK_COOLOFF", "0")
    monkeypatch.delenv("ENABLE_DEBATE_MODE", raising=False)
    for name in ("IMPACT_MAX_CHUNKS", "IMPACT_CHUNK_CONCURRENCY", "IMPACT_TIGHT_TPM_CEILING"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ia, "_call_with_retry", lambda fn, *a, **k: fn())
    monkeypatch.setattr(ia, "_client_active_modules_from_kg", lambda: [])
    monkeypatch.setattr(ia, "_find_existing_regression_tests", lambda *a, **k: [])
    monkeypatch.setattr(ia, "_ground_citations_from_kb", lambda items, rel: 0)

    def _no_grounding(*a, **k):
        raise RuntimeError("grounding disabled in tests")
    monkeypatch.setattr("core.knowledge_service.get_context", _no_grounding)

    class _KB:
        def get_stats(self):
            return {}
    monkeypatch.setattr("core.knowledge_base.KnowledgeBase", _KB)
    monkeypatch.setattr("core.copilot.ingestion.scheduler.run_release_ingestion", lambda *a, **k: {})
    return monkeypatch


class _Llm:
    """Thread-safe recording fake for core.test_generator.call_ai."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self._lock = threading.Lock()

    def __call__(self, client, provider, model, system_prompt, user_prompt, max_tokens=4096, **kw):
        with self._lock:
            self.calls.append({"system": system_prompt, "user": user_prompt, "max_tokens": max_tokens,
                               "provider": provider})
        return self.handler(system_prompt, user_prompt, len(self.calls))


def _analyze(monkeypatch, handler, text="Oracle 31A release notes. " * 60, module="All",
             provider="anthropic", release="31A", **params):
    llm = _Llm(handler)
    monkeypatch.setattr(ia, "call_ai", llm)
    result = ia.analyze_release_impact(
        None, provider, "model-x", text, {"oracle_release": release, "module": module, **params})
    return result, llm


GROUP_1 = "PRIMARY FOCUS: Financials, Procurement, Projects"
GROUP_2 = "PRIMARY FOCUS: HCM, SCM, Platform"


def _synthetic_catalogue(n_modules=40, feats=30):
    lines = ["Oracle 31A Quarterly Release — What's New"]
    for m in range(n_modules):
        lines.append(f"\n## Module {m:02d}")
        for f in range(feats):
            lines.append(f"- Feature {m:02d}.{f:02d} (new, Mandatory): change {m}.{f} " + "detail " * 8)
    return "\n".join(lines)


def _per_heading_handler(severity="Medium"):
    def handler(system, user, n):
        names = re.findall(r"^## (Module \d+)", user, re.M)
        return _llm_json(modules=[_mod(nm, severity, pillar="Platform") for nm in names])
    return handler


# ─── 1. honesty: failed analysis must never read as "nothing impacted" ───────

def test_all_passes_failing_raises_instead_of_reporting_zero_findings(isolated):
    boom = RuntimeError("Error code: 413 - Request too large for model `openai/gpt-oss-120b` "
                        "on tokens per minute (TPM): Limit 8000, Requested 9523")

    def handler(system, user, n):
        raise boom

    with pytest.raises(ia.ImpactAnalysisError) as exc:
        _analyze(isolated, handler)
    err = exc.value
    assert "413" in str(err) and "Request too large" in str(err)  # the cascade classifies on this text
    assert err.groups_total == 2 and len(err.failed_groups) == 2
    assert all(g["error_type"] == "RuntimeError" for g in err.failed_groups)


def test_oversized_request_is_not_retried(isolated):
    def handler(system, user, n):
        raise RuntimeError("Error code: 413 - Request too large (Limit 8000, Requested 9523)")
    llm = _Llm(handler)
    isolated.setattr(ia, "call_ai", llm)
    with pytest.raises(ia.ImpactAnalysisError):
        ia.analyze_release_impact(None, "anthropic", "m", "text " * 100, {"oracle_release": "31A", "module": "All"})
    assert len(llm.calls) == 2  # one per pillar group, no retry of a guaranteed 413


def test_partial_failure_is_flagged_not_hidden(isolated):
    def handler(system, user, n):
        if GROUP_2 in user:
            raise RuntimeError("Error code: 401 - invalid api key")
        return _llm_json(modules=[_mod("General Ledger", "High", financial_impact="High")])

    result, _ = _analyze(isolated, handler)
    assert result["analysis_status"] == "partial" and result["analysis_complete"] is False
    assert result["groups_total"] == 2 and result["groups_succeeded"] == 1
    assert len(result["failed_groups"]) == 1
    assert result["failed_groups"][0]["group"] == ["HCM", "SCM", "Platform"]
    assert result["stats"]["analysis_complete"] is False and result["stats"]["groups_failed"] == 1
    assert any("PARTIAL" in w for w in result["stats"]["analysis_warnings"])
    assert [m["module_name"] for m in result["impacted_modules"]] == ["General Ledger"]
    assert result["summary_lines"][0].startswith("PARTIAL ANALYSIS")
    assert iru.describe_impact_outcome(result).startswith("Partial result")
    assert "Complete!" not in iru.describe_impact_outcome(result)


def test_transient_failure_is_retried_once_and_recovers(isolated):
    seen = {"g2": 0}

    def handler(system, user, n):
        if GROUP_2 in user:
            seen["g2"] += 1
            if seen["g2"] == 1:
                raise RuntimeError("503 service temporarily unavailable")
            return _llm_json(modules=[_mod("Core HR", pillar="HCM")])
        return _llm_json(modules=[_mod("General Ledger")])

    result, llm = _analyze(isolated, handler)
    assert result["analysis_status"] == "complete" and result["failed_groups"] == []
    assert {m["module_name"] for m in result["impacted_modules"]} == {"General Ledger", "Core HR"}
    assert len(llm.calls) == 3
    trace = result["stats"]["diagnostics"]["pillar_group_trace"]
    assert sorted(t["attempts"] for t in trace) == [1, 2]


def test_model_returning_nothing_is_not_assessed_not_all_clear(isolated):
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json())
    assert result["analysis_status"] == "no_findings" and result["analysis_complete"] is False
    assert result["stats"]["total_impacted_modules"] == 0
    assert any("NOT ASSESSED" in w for w in result["analysis_warnings"])
    assert iru.describe_impact_outcome(result).startswith("Completed but the model returned no findings")


def test_complete_analysis_keeps_the_old_message_shape(isolated):
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(modules=[_mod("General Ledger", "High", financial_impact="High")]),
                         module="Financials")
    assert result["analysis_complete"] is True and result["analysis_status"] == "complete"
    assert iru.describe_impact_outcome(result).startswith("Complete! 1 modules")


def test_trace_is_unbound_even_when_the_analysis_fails(isolated):
    from core import call_trace

    def handler(system, user, n):
        raise RuntimeError("401 invalid api key")
    with pytest.raises(ia.ImpactAnalysisError):
        _analyze(isolated, handler)
    assert getattr(call_trace._local, "sink", None) is None


def test_error_text_never_carries_api_keys(isolated):
    def handler(system, user, n):
        raise RuntimeError("Incorrect API key provided: sk-ant-api03-SECRETSECRETSECRET and gsk_abcdefghijk123456")
    with pytest.raises(ia.ImpactAnalysisError) as exc:
        _analyze(isolated, handler)
    blob = str(exc.value) + json.dumps(exc.value.failed_groups)
    assert "SECRETSECRET" not in blob and "gsk_abcdefghijk" not in blob


# ─── 2. scale: excerpts ──────────────────────────────────────────────────────

def test_small_release_text_keeps_the_pillar_group_path(isolated):
    result, llm = _analyze(isolated, lambda s, u, n: _llm_json(modules=[_mod("General Ledger")]))
    assert len(llm.calls) == 2
    assert all("PRIMARY FOCUS:" in c["user"] and "Minimum: 4+ impacted modules" in c["user"] for c in llm.calls)
    assert all(c["max_tokens"] == 6000 for c in llm.calls)
    assert "text_coverage" not in result


def test_large_release_text_is_analysed_in_excerpts_without_dropping_content(isolated):
    text = _synthetic_catalogue()
    assert len(text) > 120_000
    result, llm = _analyze(isolated, _per_heading_handler(), text=text)
    cov = result["text_coverage"]
    assert cov["mode"] == "excerpts" and cov["chunk_count"] == len(llm.calls) >= 4
    assert not cov["condensed_tail"]
    # nothing was truncated away: every one of the 40 module sections reached the model
    names = {m["module_name"] for m in result["impacted_modules"]}
    assert names == {f"Module {i:02d}" for i in range(40)}
    # each request stays near one call's budget (32K chars of text + fixed prompt)
    assert max(len(c["user"]) for c in llm.calls) < 32_000 + 12_000
    assert all("RELEASE NOTES EXCERPT" in c["user"] for c in llm.calls)
    assert all("Minimum:" not in c["user"] and "Minimum:" not in c["system"] for c in llm.calls)
    assert result["groups_total"] == cov["chunk_count"] and result["analysis_complete"] is True
    # provenance of every merged finding
    assert all(m.get("source_excerpts") for m in result["impacted_modules"])
    # a deterministic summary, not a first-excerpt LLM summary
    assert "excerpts" in result["executive_summary"] and "40 impacted modules" in result["executive_summary"]


def test_excerpt_results_do_not_depend_on_completion_order(isolated):
    text = _synthetic_catalogue(n_modules=24)
    a, _ = _analyze(isolated, _per_heading_handler(), text=text)
    isolated.setenv("IMPACT_CHUNK_CONCURRENCY", "1")
    b, _ = _analyze(isolated, _per_heading_handler(), text=text)
    assert [m["module_name"] for m in a["impacted_modules"]] == [m["module_name"] for m in b["impacted_modules"]]
    assert [m["source_excerpts"] for m in a["impacted_modules"]] == [m["source_excerpts"] for m in b["impacted_modules"]]


def test_one_failed_excerpt_makes_the_result_partial(isolated):
    text = _synthetic_catalogue(n_modules=24)

    def handler(system, user, n):
        if "## Module 12" in user:
            raise RuntimeError("401 invalid api key")
        return _per_heading_handler()(system, user, n)

    result, _ = _analyze(isolated, handler, text=text)
    assert result["analysis_status"] == "partial"
    assert len(result["failed_groups"]) == 1 and result["failed_groups"][0]["kind"] == "text_chunk"
    assert "Module 12" not in {m["module_name"] for m in result["impacted_modules"]}


def test_tpm_capped_provider_gets_requests_that_fit_the_ceiling(isolated):
    # 26C-sized text (~12K chars): fine for ordinary providers, a guaranteed 413 on an 8K-TPM Groq tier.
    text = _synthetic_catalogue(n_modules=6, feats=16)
    result, llm = _analyze(isolated, _per_heading_handler(), text=text, provider="groq")
    assert result["text_coverage"]["mode"] == "excerpts" and len(llm.calls) >= 2
    ceiling = int(ic.tight_tpm_ceiling() * ic.TPM_SAFETY_MARGIN)
    for c in llm.calls:
        assert c["max_tokens"] == ic.TIGHT_OUTPUT_TOKENS
        estimated = ic.estimate_tokens(len(c["system"]) + len(c["user"])) + c["max_tokens"]
        assert estimated <= ceiling, (estimated, ceiling)
    assert result["analysis_complete"] is True


def test_tpm_ceiling_is_configurable(isolated):
    text = _synthetic_catalogue(n_modules=2, feats=8)  # tiny
    _, llm_default = _analyze(isolated, _per_heading_handler(), text=text, provider="groq")
    isolated.setenv("IMPACT_TIGHT_TPM_CEILING", "100000")
    _, llm_roomy = _analyze(isolated, _per_heading_handler(), text=text, provider="groq")
    assert len(llm_default.calls) >= 1 and len(llm_roomy.calls) == 2  # pillar-group path when it fits


def test_excerpt_cap_condenses_the_tail_and_says_so(isolated):
    isolated.setenv("IMPACT_MAX_CHUNKS", "3")
    result, llm = _analyze(isolated, _per_heading_handler(), text=_synthetic_catalogue())
    cov = result["text_coverage"]
    assert cov["chunk_count"] == 3 == len(llm.calls)
    assert cov["condensed_tail"] is True and cov["condensed_chars_dropped"] > 0
    assert any("condensed" in w for w in result["analysis_warnings"])
    assert any("condensed" in line for line in result["summary_lines"])


def test_specific_module_scope_also_chunks_a_large_text(isolated):
    result, llm = _analyze(isolated, _per_heading_handler(), text=_synthetic_catalogue(n_modules=20), module="HCM")
    assert result["text_coverage"]["mode"] == "excerpts"
    assert all("PRIMARY FOCUS: HCM pillar" in c["user"] for c in llm.calls)


def test_on_demand_crawl_is_skipped_when_a_catalogue_already_exists(isolated):
    crawled = []
    isolated.setattr("core.copilot.ingestion.scheduler.run_release_ingestion",
                     lambda rel, *a, **k: crawled.append(rel))
    isolated.setattr("core.copilot.ingestion.release_ingester.is_release_ingested", lambda rel: False)
    isolated.setattr("core.release_whats_new.get_release_catalog", lambda rel, **k: {"available": True})
    _analyze(isolated, lambda s, u, n: _llm_json(modules=[_mod("General Ledger")]), release="26D")
    assert crawled == []
    isolated.setattr("core.release_whats_new.get_release_catalog", lambda rel, **k: {"available": False})
    _analyze(isolated, lambda s, u, n: _llm_json(modules=[_mod("General Ledger")]), release="26D")
    assert crawled == ["26D"]


# ─── 3. severity calibration & rubric ────────────────────────────────────────

def test_force_locked_deprecation_survives_whole_run_calibration(isolated):
    mods = [
        _mod("Deprecated Thing", "High", change_type="Deprecation", impact_description="A legacy screen goes away."),
        _mod("Plain One", "High"), _mod("Plain Two", "High"),
    ]
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(modules=mods), module="Financials")
    by = {m["module_name"]: m for m in result["impacted_modules"]}
    assert by["Deprecated Thing"]["severity"] == "High"
    assert by["Deprecated Thing"]["severity_basis"].startswith("forced:")
    assert by["Plain One"]["severity"] == "Medium" and by["Plain Two"]["severity"] == "Medium"
    assert by["Plain One"]["severity_basis"] == "downgraded:whole-run calibration"
    assert "Original rating: High" in by["Plain One"]["severity_justification"]


def test_calibration_precedes_actions_and_refreshes_the_risk_score(isolated):
    mods = [_mod("A One", "High"), _mod("B Two", "High"), _mod("C Three", "High")]
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(modules=mods), module="Financials")
    assert all(m["severity"] == "Medium" for m in result["impacted_modules"])
    # no "Address High Impact" action / P1 gap area was generated for a module that is no longer High
    assert not [a for a in result["recommended_actions"] if a["title"].startswith("Address High Impact")]
    for m in result["impacted_modules"]:
        assert (m["risk_score"], m["risk_level"]) == ia._calculate_risk_score(m)


def test_severity_rubric_edge_cases():
    # lowercase / blank / unknown severity -> canonical, never an out-of-enum string
    assert ia._apply_severity_rubric({"severity": "high", "module_name": "x"})[0] == "High"
    assert ia._apply_severity_rubric({"severity": None, "module_name": "x"})[0] == "Medium"
    assert ia._apply_severity_rubric({"severity": "Moderate", "module_name": "x"})[0] == "Medium"
    # a stricter LLM verdict is not lowered by the force rule's High floor
    assert ia._apply_severity_rubric({"severity": "Critical", "change_type": "Breaking"})[0] == "Critical"
    # null / bare-string / non-string list fields no longer raise TypeError
    ia._apply_severity_rubric({"key_changes": None, "affected_features": "just one", "module_name": "x"})
    ia._apply_severity_rubric({"key_changes": [1, None, {"a": 1}], "module_name": "x"})
    # module-schema spelling of a deprecation is recognised; "retired employees" is not one
    assert ia._apply_severity_rubric_detailed({"change_type": "Deprecation", "severity": "Low",
                                               "impact_description": "minor update"})[2] == "forced:Deprecated API"
    sev, _, basis = ia._apply_severity_rubric_detailed(
        {"module_name": "Benefits", "severity": "Low", "impact_description": "Pension changes for retired employees."})
    assert basis != "forced:Deprecated API" and sev == "Low"
    assert ia._apply_severity_rubric_detailed({"impact_description": "The API will be retired in 27A."})[2] \
        == "forced:Deprecated API"


def test_risk_score_uses_the_module_schema_change_types():
    base = {"transaction_impact": "Low", "financial_impact": "Low", "integration_impact": False,
            "ai_impact": False, "severity": "Low"}
    dep = ia._calculate_risk_score({**base, "change_type": "Deprecation"})
    enh = ia._calculate_risk_score({**base, "change_type": "Enhancement"})
    ui = ia._calculate_risk_score({**base, "change_type": "UI (Redwood)"})
    assert dep[0] >= enh[0] >= ui[0]
    assert ia._calculate_risk_score({**base, "change_type": "Deprecation", "severity": "Critical"}) == \
        ia._calculate_risk_score({**base, "change_type": "Deprecation", "severity": "High"})


def test_deprecation_keyword_is_word_bounded():
    assert not ia._mentions_deprecation("adds geolocation support for protocols")
    assert ia._mentions_deprecation("the legacy screen is deprecated")
    assert ia._mentions_deprecation("end of life for the old api")
    assert ia._mentions_deprecation("eol announced")


# ─── 4. robustness against malformed LLM output ──────────────────────────────

def test_malformed_llm_fields_do_not_crash_the_pipeline(isolated):
    messy = [
        {"module_name": "Messy Module", "severity": "high", "key_changes": None,
         "affected_features": "Single feature", "ai_impact": "true", "integration_impact": "no",
         "impact_description": ["A", "B"], "pillar": "Platform"},
        "not an object", {}, {"module_name": ""},
        _mod("Fine Module"),
    ]
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(
        modules=messy, actions=[{"title": "Do it", "priority": "short term", "dependencies": None}]), module="Platform")
    by = {m["module_name"]: m for m in result["impacted_modules"]}
    assert set(by) == {"Messy Module", "Fine Module"}
    assert by["Messy Module"]["severity"] == "High" and by["Messy Module"]["ai_impact"] is True
    assert by["Messy Module"]["affected_features"] == ["Single feature"]
    assert any("dropped" in w for w in result["analysis_warnings"])
    # the string "true" was honoured: an AI capability exists for it
    assert any(c["module"] == "Messy Module" for c in result["ai_capabilities"])
    assert [a for a in result["recommended_actions"] if a["title"] == "Do it"][0]["priority"] == "Short-Term"


def test_normalize_pass_result_unit():
    out, notes = iru.normalize_pass_result({
        "impacted_modules": [{"module_name": "X", "key_changes": "one", "regression_risk": "False", "severity": "LOW"},
                             None, 5],
        "impacted_integrations": "oops", "regression_test_areas": [{"area": "A", "priority": "p2"}],
        "recommended_actions": None, "executive_summary": None,
    })
    assert out["impacted_modules"] == [{"module_name": "X", "key_changes": ["one"], "regression_risk": False,
                                        "severity": "Low"}]
    assert out["impacted_integrations"] == [] and out["recommended_actions"] == []
    assert out["regression_test_areas"][0]["priority"] == "P2" and out["executive_summary"] == ""
    assert len(notes) == 2
    assert iru.normalize_pass_result(["not", "a", "dict"])[0] == {}


# ─── 5. AI capabilities & counts ─────────────────────────────────────────────

def test_no_placeholder_ai_row_and_the_count_is_honest(isolated):
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(modules=[_mod("General Ledger")]), module="Financials")
    assert result["ai_capabilities"] == [] and result["stats"]["ai_capabilities_count"] == 0
    assert "No specific AI/agentic features" in result["ai_detection_note"]
    assert not [r for r in result["regression_test_areas"] if "AI Detection" in r.get("area", "")]
    assert "Manual Review Required" not in json.dumps(result)


def test_ai_rows_carry_provenance(isolated):
    flagged = _mod("Payables Agent Setup", ai_impact=True, impact_description="Payables Agent matches invoices")
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(modules=[flagged]), module="Financials")
    assert result["ai_capabilities"] and all("detection_source" in c for c in result["ai_capabilities"])
    assert result["ai_capabilities"][0]["detection_source"] == "llm_flag"
    # a feature named in the user's text is attributed to that text ...
    found = ia._detect_ai_capabilities("Ledger Agent now ships. General Ledger changes.", [], oracle_release="26A")
    assert [c for c in found if c["agent_name"] == "Ledger Agent"][0]["detection_source"] == "release_text_scan"
    # ... registry-injected rows say so, and whether the text names them at all
    registry = ia._detect_ai_capabilities("the ledger agent is new. General Ledger changes.", [], oracle_release="26A")
    rows = [c for c in registry if c["detection_source"] == "known_agent_registry"]
    assert rows and all(isinstance(c["mentioned_in_release_text"], bool) for c in rows)
    assert any(c["agent_name"] == "Ledger Agent" and c["mentioned_in_release_text"] for c in rows)
    assert any(not c["mentioned_in_release_text"] for c in rows)


def test_registry_only_agents_do_not_fill_the_top_of_the_regression_plan(isolated):
    caps = [
        {"agent_name": "Named Agent", "module": "Payables", "detection_source": "release_text_scan"},
        {"agent_name": "Registry Agent", "module": "Cash Management", "detection_source": "known_agent_registry",
         "mentioned_in_release_text": False},
        {"agent_name": "Mentioned Registry Agent", "module": "Cash Management",
         "detection_source": "known_agent_registry", "mentioned_in_release_text": True},
    ]
    rows = {r["linked_finding"]: r for r in ia._link_regression_to_findings([], caps, [])}
    assert rows["Named Agent"]["priority"] == "P1"
    assert rows["Mentioned Registry Agent"]["priority"] == "P1"
    assert rows["Registry Agent"]["priority"] == "P3"
    assert "not found in your release text" in rows["Registry Agent"]["rationale"]


def test_deprecated_items_are_not_double_counted(isolated):
    integ = {"integration_name": "/fscmRestApi/resources/old", "change_type": "Deprecated", "severity": "High",
             "description": "Endpoint goes away", "recommended_action": "Move to v2", "module": "Payables"}
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(modules=[_mod("Payables")], integrations=[integ]),
                         module="Financials", text="Plain release notes without keywords. " * 20)
    assert len(result["deprecated_features"]) == 1
    assert result["stats"]["deprecated_items"] == 1


# ─── 6. ordering & identifiers ───────────────────────────────────────────────

def test_action_ids_are_unique_after_a_pillar_group_merge(isolated):
    def handler(system, user, n):
        acts = [{"action_id": "RA-001", "title": f"First in {'g1' if GROUP_1 in user else 'g2'}", "priority": "Long-Term",
                 "dependencies": []},
                {"action_id": "RA-002", "title": f"Second in {'g1' if GROUP_1 in user else 'g2'}", "priority": "Immediate",
                 "dependencies": ["RA-001"]}]
        return _llm_json(modules=[_mod("Core HR" if GROUP_1 in user else "Absence Management", pillar="HCM")], actions=acts)

    result, _ = _analyze(isolated, handler)
    ids = [a["action_id"] for a in result["recommended_actions"]]
    assert len(ids) == len(set(ids)) >= 4  # both groups restart at RA-001; ids must still be unique
    assert ids == [f"RA-{i:03d}" for i in range(1, len(ids) + 1)]
    by_title = {a["title"]: a for a in result["recommended_actions"]}
    # each "Second" depends on ITS OWN group's "First", not on the other group's RA-001
    assert by_title["Second in g1"]["dependencies"] == [by_title["First in g1"]["action_id"]]
    assert by_title["Second in g2"]["dependencies"] == [by_title["First in g2"]["action_id"]]


def test_results_are_ordered_most_urgent_first(isolated):
    mods = [_mod("Low One", "Low"), _mod("High One", "High", financial_impact="High"), _mod("Mid One", "Medium")]
    acts = [{"action_id": "RA-001", "title": "Later", "priority": "Long-Term"},
            {"action_id": "RA-002", "title": "Now", "priority": "Immediate"}]
    result, _ = _analyze(isolated, lambda s, u, n: _llm_json(modules=mods, actions=acts), module="Financials")
    sevs = [m["severity"] for m in result["impacted_modules"]]
    assert sevs == sorted(sevs, key=lambda s: -ic.severity_rank(s))
    prios = [a["priority"] for a in result["recommended_actions"]]
    assert prios == sorted(prios, key=lambda p: -ic.priority_rank(p))
    assert [a["action_id"] for a in result["recommended_actions"]] == \
        [f"RA-{i:03d}" for i in range(1, len(prios) + 1)]
    assert result["next_steps"][0]["order"] == 1 and result["next_steps"][0]["priority"] == "Immediate"
    assert result["summary_lines"] and "module" in result["summary_lines"][1]


# ─── 7. chunking & merge units ───────────────────────────────────────────────

def test_chunk_release_text_never_drops_content_and_respects_the_budget():
    text = _synthetic_catalogue(n_modules=6, feats=120)  # each section is bigger than one excerpt
    chunks = ic.chunk_release_text(text, 8_000)
    assert len(chunks) > 3 and all(len(c) <= 8_000 for c in chunks)
    assert chunks == ic.chunk_release_text(text, 8_000)  # deterministic
    original_lines = [l for l in text.splitlines() if l.strip()]
    chunked_lines = [l for c in chunks for l in c.splitlines() if l.strip() and not l.endswith("(continued)")]
    assert chunked_lines == original_lines  # same lines, same order, none lost or duplicated
    # a section split across excerpts keeps its heading for context
    assert any(c.splitlines()[0].startswith("## Module") and c.splitlines()[0].endswith("(continued)")
               for c in chunks[1:])
    assert ic.chunk_release_text("", 100) == [] and ic.chunk_release_text("short", 100) == ["short"]


def test_oversized_single_line_is_split_not_dropped():
    blob = "word " * 5000
    chunks = ic.chunk_release_text(blob, 2_000)
    assert all(len(c) <= 2_000 for c in chunks)
    assert " ".join(chunks).split() == blob.split()


def test_plan_text_chunks_applies_the_cap_with_a_condensed_tail():
    text = _synthetic_catalogue(n_modules=20)
    plan = ic.plan_text_chunks(text, 8_000, 4, condense=lambda t, n: t[:n // 2])
    assert plan["chunk_count"] == 4 and plan["condensed_tail"] and plan["condensed_chars_dropped"] > 0
    plain = ic.plan_text_chunks("short text", 8_000, 4)
    assert plain["chunk_count"] == 1 and not plain["condensed_tail"]


def test_needs_text_chunking_decision_table(monkeypatch):
    monkeypatch.delenv("IMPACT_TIGHT_TPM_CEILING", raising=False)
    assert ic.needs_text_chunking("anthropic", 11_800, 9_000) is False        # 26C-sized, ordinary provider
    assert ic.needs_text_chunking("anthropic", 32_000, 9_000) is False        # exactly the old budget
    assert ic.needs_text_chunking("anthropic", 32_001, 9_000) is True         # old code truncated here
    assert ic.needs_text_chunking("groq", 11_800, 9_000) is True              # would 413 at an 8K ceiling
    assert ic.needs_text_chunking("groq", 0, 9_000) is False                  # no release text at all
    monkeypatch.setenv("IMPACT_TIGHT_TPM_CEILING", "200000")
    assert ic.needs_text_chunking("groq", 11_800, 9_000) is False
    assert ic.text_char_budget("anthropic", 9_000, 6_000) == ic.DEFAULT_CHUNK_CHARS
    monkeypatch.delenv("IMPACT_TIGHT_TPM_CEILING")
    assert ic.MIN_CHUNK_CHARS <= ic.text_char_budget("groq", 9_000, 3_000) < ic.DEFAULT_CHUNK_CHARS
    monkeypatch.setenv("IMPACT_MAX_CHUNKS", "not a number")
    assert ic.max_chunks() == 40


def test_merge_dedupes_keeps_highest_severity_and_provenance():
    a = {"impacted_modules": [_mod("Payables", "Medium", key_changes=["k1"], opt_in_required=False),
                              _mod("Oracle Receivables Cloud", "Low")],
         "recommended_actions": [{"action_id": "RA-001", "title": "Review Payables", "priority": "Long-Term"}]}
    b = {"impacted_modules": [_mod("payables", "High", key_changes=["k2"], opt_in_required=True),
                              _mod("Receivables", "Low")],
         "recommended_actions": [{"action_id": "RA-001", "title": "review payables", "priority": "Immediate"},
                                 {"action_id": "RA-002", "title": "Other", "priority": "Short-Term",
                                  "dependencies": ["RA-001"]}]}
    merged = ic.merge_pass_results([a, None, {}, b], "31A", dedupe=True, tag_excerpts=True)
    mods = {ic._norm(m["module_name"]): m for m in merged["impacted_modules"]}
    assert len(merged["impacted_modules"]) == 2  # "Oracle Receivables Cloud" == "Receivables"
    pay = mods["payables"]
    assert pay["severity"] == "High" and pay["key_changes"] == ["k2", "k1"] or set(pay["key_changes"]) == {"k1", "k2"}
    assert pay["opt_in_required"] is True and pay["source_excerpts"] == [1, 4]
    acts = merged["recommended_actions"]
    assert [x["action_id"] for x in acts] == ["RA-001", "RA-002"]
    assert acts[0]["priority"] == "Immediate"
    assert acts[1]["dependencies"] == ["RA-001"]  # remapped through the deduped survivor
    assert merged["release_version"] == "31A"


def test_merge_without_dedupe_is_a_plain_concatenation():
    a = {"impacted_modules": [_mod("Same")]}
    b = {"impacted_modules": [_mod("Same")]}
    merged = ic.merge_pass_results([a, b], "31A", dedupe=False, tag_excerpts=False)
    assert len(merged["impacted_modules"]) == 2
    assert "source_excerpts" not in merged["impacted_modules"][0]


# ─── 8. error classification ─────────────────────────────────────────────────

def test_error_classification_and_retry_policy():
    assert iru.classify_llm_error("Error code: 413 - Request too large")[0] == "too_large"
    assert iru.classify_llm_error("401 invalid api key")[0] == "auth"
    assert iru.classify_llm_error("429 rate_limit exceeded")[0] == "rate_limited"
    assert iru.classify_llm_error("Connection timed out")[0] == "transient"
    assert iru.classify_llm_error(ValueError("Expecting value: line 1"))[0] == "bad_output"
    assert not iru.is_retryable_error("413 Request too large") and not iru.is_retryable_error("401 invalid api key")
    assert not iru.is_retryable_error("429 Rate limit reached for tokens per day (TPD)")
    assert iru.is_retryable_error("429 Rate limit reached for tokens per minute") and iru.is_retryable_error("boom")


def test_safe_error_text_redacts_and_bounds():
    text = iru.safe_error_text("x " * 500 + "Authorization: Bearer abc123def456 key=sk-or-v1-deadbeef", limit=120)
    assert len(text) <= 120
    red = iru.safe_error_text("Authorization: Bearer abc123def456ghi and sk-ant-api03-zzzzzzzz")
    assert "abc123def456" not in red and "zzzzzzzz" not in red and "[REDACTED]" in red


# ─── 9. Excel / Word usability, hardening, filenames ─────────────────────────

def _partial_analysis():
    return {
        "impacted_modules": [_mod("Payables", "High", severity_basis="llm", risk_score=4, risk_level="High",
                                  impact_description="=HYPERLINK(\"http://evil.example\",\"click\") " + "long text " * 40)],
        "impacted_configurations": [], "impacted_integrations": [], "regression_test_areas": [],
        "recommended_actions": [{"action_id": "RA-001", "title": "Fix it", "priority": "Immediate",
                                 "owner_role": "Consultant", "description": "d"}],
        "ai_capabilities": [{"agent_name": "Ledger Agent", "module": "General Ledger", "risk_level": "High",
                             "detection_source": "known_agent_registry", "mentioned_in_release_text": False}],
        "opt_in_tracker": [], "redwood_impacts": [], "coverage_gaps": [],
        "stats": {"total_impacted_modules": 1, "high_severity_count": 1},
        "overall_risk": "High", "executive_summary": "Summary", "document_summary": "Doc",
        "analysis_status": "partial", "analysis_complete": False,
        "analysis_warnings": ["1 of 2 analysis pass(es) failed (HCM, SCM, Platform)."],
        "summary_lines": ["PARTIAL ANALYSIS — 1 of 2 analysis passes failed."],
        "next_steps": [{"order": 1, "title": "Fix it", "priority": "Immediate", "owner_role": "Consultant"}],
    }


def test_excel_flags_partial_filters_columns_and_neutralises_formulas(tmp_path):
    import openpyxl
    from core.impact_output_builder import build_impact_excel
    path = build_impact_excel(_partial_analysis(), {"oracle_release": "31A", "module": "AP/AR ..\\x"}, "job", str(tmp_path))
    assert os.path.dirname(path) == str(tmp_path) and "/" not in os.path.basename(path).replace("ReleaseImpact_", "")
    wb = openpyxl.load_workbook(path)
    es = wb["Executive Summary"]
    assert "PARTIAL ANALYSIS" in es["A5"].value
    texts = [str(c.value) for row in es.iter_rows() for c in row if c.value]
    assert any("Key Points" == t for t in texts) and any(t.startswith("1. [Immediate] Fix it") for t in texts)
    mods = wb["Impacted Modules"]
    assert mods.auto_filter.ref and mods.freeze_panes == "A2"
    assert mods.page_setup.orientation == "landscape" and mods.print_title_rows in ("1:1", "$1:$1")
    assert mods.sheet_properties.pageSetUpPr.fitToPage is True
    assert mods.row_dimensions[2].height > 60  # tall enough for the wrapped 400-char description
    cell = mods["C2"]
    assert cell.data_type == "s" and cell.value.startswith("=HYPERLINK")  # inert text, not a live formula
    ai = wb["🤖 AI Capabilities"]
    assert ai["I1"].value == "Detected By" and "not named in your release text" in ai["I2"].value


def test_excel_all_clear_tick_only_for_complete_analyses(tmp_path):
    import openpyxl
    from core.impact_output_builder import build_impact_excel
    a = _partial_analysis()
    a["impacted_modules"] = []
    a.update({"analysis_status": "no_findings", "analysis_complete": False})
    wb = openpyxl.load_workbook(build_impact_excel(a, {"oracle_release": "31A", "module": "All"}, "j", str(tmp_path)))
    assert "NOT ASSESSED" in wb["Executive Summary"]["A5"].value
    assert "✓" not in wb["⚠ Breaking Changes"]["A2"].value
    a.update({"analysis_status": "complete", "analysis_complete": True})
    wb = openpyxl.load_workbook(build_impact_excel(a, {"oracle_release": "31A", "module": "All"}, "j", str(tmp_path)))
    assert wb["Executive Summary"]["A5"].value is None
    assert "✓" in wb["⚠ Breaking Changes"]["A2"].value


def test_word_and_json_outputs_are_safe_and_flag_partial(tmp_path):
    from docx import Document
    from core.impact_output_builder import build_impact_json, build_impact_word
    word = build_impact_word(_partial_analysis(), {"oracle_release": "31A", "module": "a/b"}, "j", str(tmp_path))
    body = "\n".join(p.text for p in Document(word).paragraphs)
    assert "PARTIAL ANALYSIS" in body and "Key Points" in body and "What To Do Next" in body
    js = build_impact_json(_partial_analysis(), {"oracle_release": "31A", "module": "../../etc"}, str(tmp_path), 1.0)
    assert os.path.dirname(js) == str(tmp_path)
    assert json.load(open(js))["analysis"]["analysis_status"] == "partial"


def test_release_evidence_pack_is_hardened_filtered_and_written_off_loop(tmp_path, monkeypatch):
    import openpyxl
    import core.database as db
    import core.release_evidence_pack as pack

    async def _none(*a, **k):
        return None

    async def _list(*a, **k):
        return [{"feature_id": "26D-F1", "decision": "ENABLE", "rationale": "=cmd|' /C calc'!A0",
                 "decided_by": 1, "decided_at": 1_700_000_000}]
    monkeypatch.setattr(db, "get_opt_in_decision_history", _list)
    monkeypatch.setattr(db, "get_regression_suite_lineage", _none)
    monkeypatch.setattr(db, "get_execution_runs_for_release_cycle", lambda *a, **k: _empty_list())
    monkeypatch.setattr(db, "get_job_by_id", _none)
    cycle = {"id": 1, "release": "26D", "impact_job_id": None, "suite_id": None, "assessment_id": None}
    out = asyncio.run(pack.build_release_evidence_pack({"id": 7, "name": "P", "client_name": "C"}, cycle,
                                                       "26D", str(tmp_path)))
    wb = openpyxl.load_workbook(out)
    ws = wb["Opt-in Decisions"]
    assert ws["C2"].data_type == "s" and ws["C2"].value.startswith("=cmd")
    assert ws.auto_filter.ref and ws.freeze_panes == "A2" and ws.column_dimensions["C"].width >= 14
    assert wb["Findings"]["A1"].value.startswith("No completed impact analysis")


async def _empty_list():
    return []


# ─── 10. release catalogue / calendar / diff ─────────────────────────────────

def test_corrupt_catalogue_is_reported_not_called_unpublished(tmp_path, monkeypatch):
    import core.release_whats_new as rw
    monkeypatch.setattr(rw, "_FEATURES_DIR", tmp_path)
    rw._FILE_CACHE.clear()
    (tmp_path / "26C.json").write_text("{ this is not json")
    (tmp_path / "26B.json").write_text(json.dumps({"modules": {"Payables": [{"feature_name": "A"}, "junk", None],
                                                               "Bad": None, "Empty": []}}))
    (tmp_path / "notes.json").write_text("{}")
    (tmp_path / "26D_backup.json").write_text("{}")
    corrupt = rw.get_release_catalog("26C")
    assert corrupt["available"] is False and "could not be read" in corrupt["load_error"]
    missing = rw.get_release_catalog("27A")
    assert missing["available"] is False and "load_error" not in missing
    ok = rw.get_release_catalog("26B")
    assert ok["available"] and ok["counts"]["total"] == 1 and list(ok["modules"]) == ["Payables"]
    assert rw.list_available_releases() == ["26C", "26B"]  # junk file names are not releases
    assert rw.get_release_catalog("../../etc/passwd")["available"] is False


def test_catalogue_cache_follows_the_file(tmp_path, monkeypatch):
    import core.release_whats_new as rw
    monkeypatch.setattr(rw, "_FEATURES_DIR", tmp_path)
    rw._FILE_CACHE.clear()
    path = tmp_path / "26C.json"
    path.write_text(json.dumps({"modules": {"A": [{"feature_name": "one"}]}}))
    assert rw.get_release_catalog("26C")["counts"]["total"] == 1
    path.write_text(json.dumps({"modules": {"A": [{"feature_name": "one"}, {"feature_name": "two"}]}}))
    assert rw.get_release_catalog("26C")["counts"]["total"] == 2
    path.write_text("garbage")
    assert rw.get_release_catalog("26C")["available"] is False


def test_calendar_window_rolls_with_the_clock_and_accepts_datetimes():
    from core.release_calendar import active_release, current_verified_release, next_release
    # The old fixed window (start 26A, 12 quarters) raised ValueError after 28D (Nov 2028).
    assert active_release(today=date(2029, 1, 5))["release"] == "29A"
    assert current_verified_release(today=date(2029, 1, 5))["release"] == "28D"
    # year rollover Q4 -> Q1, quarter naming
    assert active_release(today=date(2026, 11, 21))["release"] == "27A"
    assert current_verified_release(today=date(2027, 1, 5))["release"] == "26D"
    assert next_release("99D") == "00A" or next_release("99D").endswith("A")
    # a datetime used to raise TypeError at the date comparison
    assert active_release(today=datetime(2026, 11, 4, 23, 59))["release"] == "26D"
    # explicit start_from still honoured (pinned by tests/test_release_calendar.py)
    assert current_verified_release(today=date(2026, 1, 1), start_from="26A") is None
    # production day itself is still "active", not yet verified
    assert active_release(today=date(2026, 11, 20))["release"] == "26D"
    assert current_verified_release(today=date(2026, 11, 20))["release"] == "26C"


def test_release_cycle_rejects_a_malformed_release_code():
    from core import release_cycle

    async def _no_cycle(*a, **k):
        return None
    import core.database as db
    orig = db.get_release_cycle
    db.get_release_cycle = _no_cycle
    try:
        with pytest.raises(release_cycle.InvalidReleaseError):
            asyncio.run(release_cycle.get_or_create_cycle(1, "26Z"))
    finally:
        db.get_release_cycle = orig


def test_release_diff_does_not_claim_a_register_built_release_is_uningested(monkeypatch):
    import core.release_diff as rd
    monkeypatch.setattr(rd, "_load_ingestion_state", lambda: {})
    monkeypatch.setattr(rd, "_deprecation_signal_count", lambda rel: None)
    result = rd.compare_releases("26C", "26D")
    assert result["catalog_available_a"] and result["catalog_available_b"]
    assert not any("has not been ingested yet" in n for n in result["notes"])
    assert any("structured release register" in n for n in result["notes"])
    sig = result["deprecation_signal"]
    assert sig["delta"] is None and sig["interpretation"].startswith("Not assessed")
    assert "deprecation signal" not in result["summary"]


def test_release_diff_empty_older_docs_do_not_read_as_new_documentation(monkeypatch):
    import core.release_diff as rd
    monkeypatch.setattr(rd, "_module_coverage", lambda rel: {"Payables": 3} if rel == "26D" else {})
    result = rd.compare_releases("26C", "26D")
    assert result["module_coverage"]["modules_with_new_documentation"] == []
    assert any("cannot be determined" in n for n in result["notes"])


def test_release_diff_validates_codes_and_flags_reversed_order(monkeypatch):
    import core.release_diff as rd
    with pytest.raises(ValueError):
        rd.compare_releases("../../x", "26D")
    with pytest.raises(ValueError):
        rd.compare_releases("26C", "26E")
    result = rd.compare_releases("26D", "26C")
    assert any("is newer than" in n for n in result["notes"])


def test_deprecation_signal_distinguishes_zero_from_unmeasurable(monkeypatch):
    import core.release_diff as rd
    import core.copilot.vector_store as vs

    class _Coll:
        def __init__(self, docs_by_key):
            self.docs = docs_by_key

        def count(self):
            return sum(len(v) for v in self.docs.values())

        def get(self, where=None, limit=10, offset=0, include=None):
            (key, rel), = where.items()
            rows = self.docs.get((key, rel), [])[offset:offset + limit]
            return {"ids": [f"{key}-{rel}-{offset + i}" for i in range(len(rows))], "documents": rows}

    coll = _Coll({("oracle_release", "26D"): ["the legacy api is deprecated", "adds a button"],
                  ("release", "26D"): ["end of life for old screen"] })
    monkeypatch.setattr(vs, "get_collection", lambda name: coll)
    assert rd._deprecation_signal_count("26D") == 2
    assert rd._deprecation_signal_count("26C") is None  # nothing tagged 26C: not measurable, not zero
    monkeypatch.setattr(vs, "get_collection", lambda name: _Coll({}))
    assert rd._deprecation_signal_count("26D") is None


# ─── 11. release knowledge ranking & ingester safety ─────────────────────────

def _rows(n, module="Applications Security"):
    return [{"change_id": f"26D-F{100 + i:05d}", "oracle_feature_id": str(100 + i), "feature_name": f"Security feature {i}",
             "module": module} for i in range(n)]


def test_rank_release_features_finds_the_row_past_the_ten_row_cap():
    import core.release_knowledge as rk
    rows = _rows(18)
    rows[16]["feature_name"] = "Single Sign-On Certificate Rotation"
    unranked = rows[:10]
    assert rows[16] not in unranked  # the old behaviour: row 17 of 18 never reached the caller
    by_name = rk.rank_release_features(rows, "test single sign-on certificate rotation for the tenant")[:10]
    assert rows[16] in by_name and by_name[0] is rows[16]
    by_id = rk.rank_release_features(rows, "regression for 26D-F00117 please")[:10]
    assert by_id[0]["change_id"] == "26D-F00117"
    # no query -> unchanged order; stable on ties
    assert rk.rank_release_features(rows, "") == rows
    assert rk.rank_release_features(rows, "unrelated words entirely") == rows


def test_list_release_features_sync_ranks_when_given_a_query(tmp_path, monkeypatch):
    import core.database as _database
    import core.release_knowledge as rk
    import core.settings as _settings
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "rk.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")

    async def _seed():
        await _database.init_db()
        for i, row in enumerate(_rows(18)):
            if i == 16:
                row["feature_name"] = "Single Sign-On Certificate Rotation"
            await rk.upsert_release_feature("26D", {**row, "pillar": "ERP", "product_area": "Security"}, source="t")
    asyncio.run(_seed())
    plain = rk.list_release_features_sync("26D", module="Applications Security")
    assert len(plain) == 18 and [r["change_id"] for r in plain] == sorted(r["change_id"] for r in plain)
    ranked = rk.list_release_features_sync("26D", module="Applications Security",
                                           rank_query="single sign-on certificate rotation")
    assert ranked[0]["feature_name"] == "Single Sign-On Certificate Rotation"
    hits = rk.search_release_features_sync("26D", "Applications Security",
                                           rank_query="single sign-on certificate rotation")
    assert len(hits) == 10 and hits[0]["feature_name"] == "Single Sign-On Certificate Rotation"


def test_register_built_catalogue_is_never_overwritten_by_a_smaller_crawl(tmp_path, monkeypatch):
    import core.copilot.ingestion.release_ingester as ri
    fake_root = tmp_path / "app_root" / "core" / "copilot" / "ingestion"
    fake_root.mkdir(parents=True)
    monkeypatch.setattr(ri, "__file__", str(fake_root / "release_ingester.py"))
    out_dir = tmp_path / "app_root" / "data" / "release_features"
    out_dir.mkdir(parents=True)
    register_built = {"_meta": {"source": "core.release_knowledge.list_release_features_sync (change_register.json, ...)"},
                      "modules": {f"M{i}": [{"feature_name": f"f{i}-{j}", "feature_id": f"26D-F{i}{j}"} for j in range(5)]
                                  for i in range(4)}}
    target = out_dir / "ZZGUARD.json"
    target.write_text(json.dumps(register_built))

    class _Tax:
        def register(self, module, name, release):
            return f"id-{module}-{name}"
    monkeypatch.setattr("core.oracle_intelligence.feature_taxonomy.FeatureTaxonomy", _Tax)

    ri._save_structural_features("ZZGUARD", {"Finance": [{"feature_name": "only one"}]})
    assert json.loads(target.read_text()) == register_built  # untouched
    # a crawl-built (non-register) catalogue is still replaceable, atomically, leaving no temp files
    crawl = out_dir / "ZZCRAWL.json"
    crawl.write_text(json.dumps({"_meta": {"source": "release_ingester._extract_structured_features"},
                                 "modules": {"Finance": [{"feature_name": "a"}]}}))
    ri._save_structural_features("ZZCRAWL", {"Finance": [{"feature_name": "x"}, {"feature_name": "y"}]})
    assert len(json.loads(crawl.read_text())["modules"]["Finance"]) == 2
    assert not [p for p in out_dir.iterdir() if p.name.endswith(".tmp")]
    # the failed-extraction retry refuses to merge crawl output into a register-built catalogue
    (tmp_path / "app_root" / "data" / "_extraction_failures_ZZGUARD.json").write_text(
        json.dumps({"release": "ZZGUARD", "pages": [{"url": "http://x", "module": "Finance"}]}))
    assert ri.retry_failed_extractions("ZZGUARD")["retried"] == 0


def test_atomic_write_replaces_without_leaving_partials(tmp_path):
    import core.copilot.ingestion.release_ingester as ri
    target = tmp_path / "state.json"
    ri._atomic_write_text(target, '{"a": 1}')
    ri._atomic_write_text(target, '{"a": 2}')
    assert json.loads(target.read_text()) == {"a": 2}
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


# ─── 12. regression predictor / suite lineage ────────────────────────────────

def test_regression_predictor_treats_critical_like_high(monkeypatch):
    import core.knowledge_graph as kgmod
    import core.regression_predictor as rp
    seen = []

    class _KG:
        def find_entities(self, etype, name_contains="", project_id="", limit=5):
            seen.append(name_contains)
            return []

        def traverse(self, *a, **k):
            return []

        def find_entities_by_prop(self, *a, **k):
            return []
    monkeypatch.setattr(kgmod, "KnowledgeGraph", _KG)
    report = rp.RegressionPredictor().predict(
        {"impacted_modules": [{"module_name": "Crit Module", "severity": "Critical", "key_changes": None}]},
        project_id="1")
    assert report["project_scoped"] is True
    # step 1 (graph traversal) only runs for High/Breaking/Critical findings: it was skipped for Critical
    assert seen.count("Crit Module") >= 2


def test_regression_suite_approval_ignores_duplicate_selected_ids(monkeypatch):
    import core.regression_suite_lineage as lin
    captured = {}

    async def _no_lineage(*a, **k):
        return None

    async def _preview(analysis, impact_job_id, project_id):
        return {"preview_hash": "H", "automation_ready": [
            {"tc_entity_id": "t1", "executable_definition_id": 1, "executable_definition_version": 1,
             "risk_score": 0.9, "reason": "r", "source": "s", "module": "m", "tc_name": "n"}], "manual_only": []}

    async def _create(**kwargs):
        captured.update(kwargs)
        return {"suite_id": 5}
    monkeypatch.setattr(lin.db, "get_regression_suite_lineage", _no_lineage)
    monkeypatch.setattr(lin, "build_preview", _preview)
    monkeypatch.setattr(lin.db, "create_regression_suite_with_lineage", _create)
    asyncio.run(lin.approve_regression_suite({}, "job", 1, "n", "d", ["t1", "t1", "t1"], "H", 1))
    assert captured["selected_tc_entity_ids"] == ["t1"]
    assert captured["selected_ids_hash"] == lin.compute_selected_ids_hash(["t1"])


# ─── 13. job layer: an incomplete analysis is never published as the assessment ──

def _run_impact_job_with(monkeypatch, tmp_path, analysis, project_id=9):
    import app as _app
    import core.database as _database
    import core.settings as _settings
    from core.database import init_db
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "job.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    out = tmp_path / "outputs"
    out.mkdir()
    monkeypatch.setattr(_app, "OUTPUT_DIR", out)
    linked, saved = [], []

    async def _noop(*a, **k):
        return None

    def _binary(analysis_, params, job_id, output_dir):
        path = os.path.join(output_dir, f"{job_id}.stub")
        with open(path, "w") as fh:
            fh.write("stub")
        return path
    monkeypatch.setattr(_app, "create_ai_client", lambda provider, key: object())
    monkeypatch.setattr(_app, "analyze_release_impact", lambda *a, **k: analysis)
    monkeypatch.setattr(_app, "build_impact_excel", _binary)
    monkeypatch.setattr(_app, "build_impact_word", _binary)
    monkeypatch.setattr(_app, "_revalidate_job_scope", _noop)
    monkeypatch.setattr(_app, "_save_diagnostics_file", lambda *a, **k: None)
    monkeypatch.setattr(_app.kb, "save_impact_analysis", lambda *a, **k: saved.append(1))
    monkeypatch.setattr("core.project_config.save_presentation_config", lambda pid, cfg: linked.append((pid, cfg)))

    async def _go():
        await init_db()
        job = _app.Job(job_id="jid-review-1", job_type=_app.JobType.IMPACT_ANALYSIS, params={}, project_id=project_id)
        _app.JOB_STORE["jid-review-1"] = job
        params = {"oracle_release": "26C", "module": "All", "provider": "anthropic", "api_key": "k",
                  "model": None, "project_id": project_id}
        await _app.run_impact_job("jid-review-1", "text", params, 1)
        return job
    try:
        job = asyncio.run(_go())
    finally:
        _app.JOB_STORE.pop("jid-review-1", None)
    return job, linked, saved


def _stub_analysis(**overrides):
    base = {
        "impacted_modules": [], "impacted_configurations": [], "impacted_integrations": [],
        "overall_risk": "Low", "risk_score": 0, "executive_summary": "s",
        "stats": {"total_impacted_modules": 0, "high_severity_count": 0, "ai_capabilities_count": 0,
                  "breaking_changes": 0, "critical_count": 0, "opt_in_required_count": 0, "redwood_changes_count": 0},
    }
    base.update(overrides)
    return base


def test_incomplete_analysis_is_not_published_as_the_project_assessment(monkeypatch, tmp_path):
    analysis = _stub_analysis(
        analysis_status="partial", analysis_complete=False, groups_total=2,
        failed_groups=[{"group": ["HCM"], "error_type": "RuntimeError"}])
    analysis["stats"].update({"analysis_status": "partial", "analysis_complete": False, "groups_total": 2,
                              "groups_failed": 1})
    job, linked, saved = _run_impact_job_with(monkeypatch, tmp_path, analysis)
    assert job.status.value == "complete"
    assert job.message.startswith("Partial result") and "Complete!" not in job.message
    assert job.stats["analysis_complete"] is False and job.stats["groups_failed"] == 1
    assert linked == [] and saved == []  # not the Release Assurance pointer, not a future few-shot example


def test_complete_analysis_is_still_linked_and_saved(monkeypatch, tmp_path):
    job, linked, saved = _run_impact_job_with(monkeypatch, tmp_path, _stub_analysis())  # legacy shape: no flags
    assert job.message.startswith("Complete!")
    assert linked == [(9, {"latest_release_assessment_job_id": "jid-review-1"})] and saved == [1]


@pytest.mark.parametrize("job,retry", [
    ({"status": "failed", "stats_json": "{}"}, True),
    ({"status": "complete", "stats_json": json.dumps({"analysis_complete": False})}, True),
    ({"status": "complete", "stats_json": json.dumps({"analysis_complete": True})}, False),
    ({"status": "complete", "stats_json": "{}"}, False),          # legacy job without the flag
    (None, False),
])
def test_reanalyze_only_rearms_a_failed_or_incomplete_analysis(monkeypatch, job, retry):
    import app
    import core.release_cycle as rc
    writes = []

    async def _project(pid, uid):
        return {"id": pid}

    async def _cycle(pid, release=None):
        return {"id": 7, "release": "26C", "status": "ANALYZED", "impact_job_id": "j1" if job is not None else None}

    async def _job(job_id):
        return job

    async def _update(cycle_id, **fields):
        writes.append((cycle_id, fields))
        return {"id": cycle_id, **fields}
    monkeypatch.setattr(app, "_release_cycle_enabled", lambda pid: True)
    monkeypatch.setattr(app._db, "get_project", _project)
    monkeypatch.setattr(app._db, "get_job_by_id", _job)
    monkeypatch.setattr(app._db, "update_release_cycle", _update)
    monkeypatch.setattr(rc, "get_or_create_cycle", _cycle)
    if retry:
        out = asyncio.run(app.release_cycle_reanalyze(685, "26c", {"id": 1}))
        assert writes == [(7, {"impact_job_id": None, "status": "SETUP"})] and out["cycle"]["status"] == "SETUP"
    else:
        with pytest.raises(app.HTTPException) as exc:
            asyncio.run(app.release_cycle_reanalyze(685, "26C", {"id": 1}))
        assert exc.value.status_code == 409 and writes == []


def test_malformed_release_in_a_cycle_url_is_a_422_not_a_500():
    import app
    import core.release_cycle as rc
    handler = app.app.exception_handlers.get(rc.InvalidReleaseError)
    assert handler is not None  # registered on the app, so every {release} route is covered
    response = asyncio.run(handler(None, rc.InvalidReleaseError("Not a recognized Oracle quarterly release code: '26Z'")))
    assert response.status_code == 422 and b"26Z" in response.body


def test_release_diff_route_maps_a_bad_code_to_422(monkeypatch):
    import app
    with pytest.raises(app.HTTPException) as exc:
        asyncio.run(app.get_release_diff(from_release="../../x", to_release="26D", current_user={"id": 1}))
    assert exc.value.status_code == 422


def test_signoff_gate_blocks_on_an_incomplete_analysis(monkeypatch):
    import core.database as db
    import core.release_cycle as rc

    async def _job(job_id):
        return {"stats_json": json.dumps({"analysis_complete": False, "analysis_status": "partial",
                                          "groups_failed": 1, "groups_total": 2})}

    async def _decisions(cycle_id):
        return []
    monkeypatch.setattr(db, "get_job_by_id", _job)
    monkeypatch.setattr(db, "get_opt_in_decisions", _decisions)
    gate = asyncio.run(rc.signoff_gate(1, {"id": 1, "impact_job_id": "j", "suite_id": None}, "26C"))
    keys = {b["key"]: b for b in gate["blockers"]}
    assert keys["analysis_incomplete"]["overridable"] is True and gate["ready"] is False
    assert "1 of 2" in keys["analysis_incomplete"]["reason"]
