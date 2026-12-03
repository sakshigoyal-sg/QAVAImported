from evaluation.oracle_benchmark.scorer import aggregate, score_item

IT = {"id": "X1", "domain": "core_hr", "type": "functional", "critical": True,
      "expected_facts": [{"match_any": ["legal employer"]}, {"match_any": ["tax reporting unit", "tru"]}], "forbidden_claims": ["payroll relationship is mandatory"]}


def test_all_facts_required_and_forbidden_fails():
    assert score_item(IT, "Create a Legal Employer and a TRU.")["correct"]
    assert not score_item(IT, "Create a legal employer.")["correct"]
    r = score_item(IT, "Legal employer and tax reporting unit; payroll relationship is mandatory.")
    assert not r["correct"] and r["forbidden_hits"] and r["critical_error"]


def test_decline_item():
    d = {"id": "N1", "domain": "core_hr", "type": "negative", "expects_decline": True, "expected_facts": [{"match_any": ["x"]}], "forbidden_claims": ["12 months"]}
    assert score_item(d, "The documentation does not state that detail.")["correct"]
    assert not score_item(d, "It is 12 months. The docs do not state otherwise.")["correct"]
    assert not score_item(d, "It must be set to Y.")["correct"]


def test_release_applicability_and_aggregate():
    r = {"id": "R1", "domain": "releases_redwood", "type": "release_specific", "release": "26C", "expected_facts": [{"match_any": ["redwood"]}], "split": "test"}
    assert score_item(r, "Redwood UK payroll in 26C.")["release_ok"] is True
    assert score_item(r, "Redwood, introduced in 26D.")["release_ok"] is False
    agg = aggregate([r, IT, {"id": "P", "status": "source_pending"}], {"R1": "Redwood in 26C", "X1": "legal employer and tru"})
    assert agg["scored"] == 2 and agg["accuracy"] == 1.0 and agg["source_pending_not_scored"] == 1
