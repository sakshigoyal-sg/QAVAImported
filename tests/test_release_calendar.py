from datetime import date

from core.release_calendar import (
    standard_window,
    next_release,
    active_release,
    current_verified_release,
    parse_release,
    readiness_ingestion_status,
)


def test_26d_standard_window():
    window = standard_window("26D")
    assert window["test_pod_date"] == "2026-11-06"
    assert window["production_date"] == "2026-11-20"
    assert window["date_source"] == "standard_cohort_a"
    assert window["cohort"] == "A"


def test_other_quarters():
    assert standard_window("26A")["test_pod_date"] == "2026-02-06"
    assert standard_window("26A")["production_date"] == "2026-02-20"
    assert standard_window("26B")["test_pod_date"] == "2026-05-01"
    assert standard_window("26B")["production_date"] == "2026-05-15"
    assert standard_window("26C")["test_pod_date"] == "2026-08-07"
    assert standard_window("26C")["production_date"] == "2026-08-21"


def test_next_release_wraps_year():
    assert next_release("26A") == "26B"
    assert next_release("26B") == "26C"
    assert next_release("26C") == "26D"
    assert next_release("26D") == "27A"


def test_parse_release_rejects_bad_codes():
    import pytest
    with pytest.raises(ValueError):
        parse_release("26E")
    with pytest.raises(ValueError):
        parse_release("notarelease")


def test_active_release_returns_26d_as_of_late_september_2026():
    today = date(2026, 9, 27)
    window = active_release(today=today)
    assert window["release"] == "26D"


def test_active_release_moves_forward_once_26d_production_passes():
    today = date(2026, 11, 21)
    window = active_release(today=today)
    assert window["release"] == "27A"


def test_current_verified_release_is_one_quarter_behind_active_release():
    # 2026-10-05 (today, per this session): 26C already shipped
    # (production 2026-08-21), 26D hasn't (production 2026-11-20) —
    # current_verified_release must return 26C even though 26D's readiness
    # content may already be ingested ahead of its own General Availability.
    today = date(2026, 10, 5)
    assert active_release(today=today)["release"] == "26D"
    verified = current_verified_release(today=today)
    assert verified["release"] == "26C"


def test_current_verified_release_moves_forward_once_26d_production_passes():
    today = date(2026, 11, 21)
    verified = current_verified_release(today=today)
    assert verified["release"] == "26D"


def test_current_verified_release_returns_none_before_start_from_ships():
    # Nothing has shipped yet within the walked window.
    today = date(2026, 1, 1)
    assert current_verified_release(today=today, start_from="26A") is None


def test_readiness_ingestion_status_shape():
    status = readiness_ingestion_status("99Z-not-a-real-release-code-for-test")
    assert status["ingested"] is False
    assert "not yet ingested" in status["message"]
