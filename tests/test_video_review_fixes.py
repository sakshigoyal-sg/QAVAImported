"""Video analysis: whole-video coverage, no invented steps, measured facts, safe workbook."""
import io
import json
import os

import pytest

pytest.importorskip("cv2")
import cv2          # noqa: E402
import numpy as np  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from core import video_analyzer as va  # noqa: E402
from core import video_output_builder as vob  # noqa: E402


# ── helpers ──────────────────────────────────────────────────────────────────

def _write_video(path, seconds, fps=2, size=(160, 90), scene_every=1):
    """A synthetic recording whose picture changes every ``scene_every`` seconds."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, size)
    assert out.isOpened(), "OpenCV cannot write MJPG here"
    rng = np.random.RandomState(7)
    scene = None
    for i in range(int(seconds * fps)):
        if scene is None or i % max(1, int(scene_every * fps)) == 0:
            scene = rng.randint(0, 255, (size[1], size[0], 3), dtype=np.uint8)
        out.write(scene)
    out.release()
    return str(path)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(va.time, "sleep", lambda s: None)


# ── frame extraction ─────────────────────────────────────────────────────────

def test_a_long_recording_is_covered_end_to_end_not_just_its_first_minutes(tmp_path):
    video = _write_video(tmp_path / "long.avi", seconds=300, fps=1, scene_every=2)   # 5 minutes, new screen every 2s
    meta = {}
    frames = va.extract_frames(video, interval_secs=2.0, max_frames=10, meta=meta)
    assert 2 <= len(frames) <= 10
    assert frames[0]["timestamp_secs"] == 0
    assert frames[-1]["timestamp_secs"] > 240, "frames stopped long before the recording ends"
    assert meta["widened_interval"] is True and meta["sample_interval_secs"] > 2.0
    assert meta["duration_secs"] == pytest.approx(300, abs=2)


def test_identical_screens_collapse_and_a_short_video_is_not_widened(tmp_path):
    video = _write_video(tmp_path / "still.avi", seconds=20, fps=2, scene_every=1000)
    meta = {}
    frames = va.extract_frames(video, interval_secs=2.0, max_frames=60, meta=meta)
    assert len(frames) == 1
    assert meta["widened_interval"] is False and meta["subsampled"] is False


def test_more_distinct_screens_than_the_cap_are_subsampled_evenly(tmp_path):
    video = _write_video(tmp_path / "busy.avi", seconds=120, fps=1, scene_every=2)   # 60 distinct screens
    meta = {}
    frames = va.extract_frames(video, interval_secs=2.0, max_frames=8, meta=meta)
    assert len(frames) == 8
    secs = [f["timestamp_secs"] for f in frames]
    assert secs == sorted(secs) and secs[-1] >= 100
    assert meta["distinct_screens"] > 8 and meta["subsampled"] is True


def test_requested_limits_are_clamped(tmp_path):
    video = _write_video(tmp_path / "v.avi", seconds=30, fps=2, scene_every=1)
    meta = {}
    frames = va.extract_frames(video, interval_secs=0, max_frames=100000, meta=meta)
    assert meta["requested_interval_secs"] == va.MIN_INTERVAL_SECS
    assert meta["max_frames"] == va.MAX_FRAMES_CAP and len(frames) <= va.MAX_FRAMES_CAP


def test_large_frames_are_downscaled_before_encoding(tmp_path):
    video = _write_video(tmp_path / "big.avi", seconds=2, fps=1, size=(3200, 1800), scene_every=1)
    frames = va.extract_frames(video, interval_secs=1.0, max_frames=2)
    import base64
    img = cv2.imdecode(np.frombuffer(base64.b64decode(frames[0]["base64"]), np.uint8), cv2.IMREAD_COLOR)
    assert max(img.shape[:2]) <= 1568


def test_unreadable_video_raises_a_clear_error_without_the_server_path(tmp_path):
    bad = tmp_path / "secret_dir_name" / "x.mp4"
    bad.parent.mkdir()
    bad.write_bytes(b"not a video at all")
    with pytest.raises(ValueError) as exc:
        va.extract_frames(str(bad))
    assert "secret_dir_name" not in str(exc.value) and "corrupt" in str(exc.value)


# ── timestamps ───────────────────────────────────────────────────────────────

FRAMES = [{"timestamp": "00:00", "timestamp_secs": 0.0}, {"timestamp": "00:02", "timestamp_secs": 2.0},
          {"timestamp": "00:04", "timestamp_secs": 4.0}, {"timestamp": "00:06", "timestamp_secs": 6.0}]


def test_timestamps_pair_by_index_when_the_model_answered_every_frame():
    steps = [{"a": i} for i in range(4)]
    assert [s["timestamp"] for s in va._patch_timestamps(steps, FRAMES)] == ["00:00", "00:02", "00:04", "00:06"]


def test_timestamps_snap_to_the_nearest_frame_when_the_model_skipped_frames():
    steps = [{"action": "a", "timestamp": "00:05"}, {"action": "b", "timestamp": "00:06"}]
    patched = va._patch_timestamps(steps, FRAMES)
    assert [s["timestamp"] for s in patched] == ["00:04", "00:06"]     # not 00:00 / 00:02


def test_a_step_with_an_unreadable_time_gets_no_time_rather_than_a_wrong_one():
    patched = va._patch_timestamps([{"action": "a", "timestamp": "sometime"}], FRAMES)
    assert patched[0]["timestamp"] == ""


# ── vision batches ───────────────────────────────────────────────────────────

def _frames(n):
    return [{"timestamp": f"00:{i:02d}", "timestamp_secs": float(i), "base64": "x"} for i in range(n)]


def test_when_every_batch_fails_the_job_fails_with_the_reason_and_invents_no_steps(monkeypatch):
    calls = []

    def boom(client, model, batch, offset):
        calls.append(offset)
        raise RuntimeError("Error code: 429 rate limit exceeded")

    monkeypatch.setattr(va, "_call_vision_anthropic", boom)
    monkeypatch.setattr("core.test_generator.time.sleep", lambda s: None)
    report = {}
    with pytest.raises(va.VisionAnalysisError, match="rate limit or quota"):
        va.analyze_frames_with_vision(None, "anthropic", "m", _frames(8), report=report)
    assert report["failed_batches"] == report["total_batches"] == 2


def test_a_fatal_failure_stops_after_the_first_batch(monkeypatch):
    calls = []

    def reject(client, model, batch, offset):
        calls.append(offset)
        raise RuntimeError("Error code: 401 - invalid x-api-key")

    monkeypatch.setattr(va, "_call_vision_anthropic", reject)
    with pytest.raises(va.VisionAnalysisError, match="rejected the API key"):
        va.analyze_frames_with_vision(None, "anthropic", "m", _frames(40))
    assert len(calls) == 1


def test_a_failed_batch_contributes_no_placeholder_step_and_is_reported(monkeypatch):
    def flaky(client, model, batch, offset):
        if offset >= 1:     # the second batch fails (offset counts the steps collected so far)
            raise RuntimeError("something odd")
        return [{"action": f"act {f['timestamp']}", "timestamp": f["timestamp"], "is_meaningful": True} for f in batch]

    monkeypatch.setattr(va, "_call_vision_anthropic", flaky)
    report = {}
    steps = va.analyze_frames_with_vision(None, "anthropic", "m", _frames(8), report=report)
    assert [s["action"] for s in steps] == ["act 00:00", "act 00:01", "act 00:02", "act 00:03"]
    assert not any("analysis failed" in s["action"] for s in steps)
    assert [s["step_no"] for s in steps] == [1, 2, 3, 4]
    assert report["failed_batches"] == 1 and report["gaps"] == ["00:04–00:07"]


def test_an_unreadable_answer_is_asked_for_once_more(monkeypatch):
    attempts = []

    def sometimes_garbage(client, model, batch, offset):
        attempts.append(1)
        if len(attempts) == 1:
            raise ValueError("Expecting value")
        return [{"action": "ok", "timestamp": batch[0]["timestamp"]}]

    monkeypatch.setattr(va, "_call_vision_anthropic", sometimes_garbage)
    steps = va.analyze_frames_with_vision(None, "anthropic", "m", _frames(2))
    assert len(attempts) == 2 and steps[0]["action"] == "ok"


def test_is_meaningful_accepts_model_style_booleans():
    assert va._is_meaningful({"is_meaningful": "false"}) is False
    assert va._is_meaningful({"is_meaningful": "True"}) is True
    assert va._is_meaningful({}) is True
    assert va._is_meaningful({"is_meaningful": False}) is False


def test_openai_frames_are_sent_with_readable_detail_and_labelled(monkeypatch):
    captured = {}

    class _Msg:
        content = json.dumps({"steps": [{"action": "x"}, {"action": "y"}]})

    class _Resp:
        choices = [type("C", (), {"message": _Msg})]

    class _Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    captured.update(kw)
                    return _Resp

    steps = va._call_vision_openai(_Client, "m", _frames(2), 0)
    parts = captured["messages"][1]["content"]
    images = [p for p in parts if p["type"] == "image_url"]
    assert images and all(p["image_url"]["detail"] == "auto" for p in images)
    assert any(p["type"] == "text" and "[Screenshot at 00:01]" in p["text"] for p in parts)
    assert [s["timestamp"] for s in steps] == ["00:00", "00:01"]


# ── consolidation ────────────────────────────────────────────────────────────

def test_compact_prompt_keeps_the_first_and_last_steps_when_it_must_thin_them():
    raw = [{"step_no": i, "action": f"action {i} " + "x" * 200, "observed_state": "y" * 200} for i in range(1, 121)]
    text, omitted = va._compact_steps_for_prompt(raw, limit=6000)
    assert len(text) <= 6000 and omitted > 0
    parsed = json.loads(text)
    assert parsed[0]["step_no"] == 1 and parsed[-1]["step_no"] == 120      # the END of the recording survives
    assert len(parsed) + omitted == 120


def test_compact_prompt_leaves_a_short_recording_untouched():
    raw = [{"step_no": 1, "action": "Click Save", "navigation_path": "", "test_data_entered": None}]
    text, omitted = va._compact_steps_for_prompt(raw)
    assert omitted == 0 and json.loads(text) == [{"step_no": 1, "action": "Click Save"}]


def _run_pipeline(monkeypatch, consolidated, meta=None, report_in=None, raw=None):
    raw = raw if raw is not None else [{"step_no": 1, "timestamp": "00:02", "action": "Click Create",
                                         "navigation_path": "Navigator > X", "ui_element": "Create",
                                         "test_data_entered": None, "observed_state": "Form opens"}]
    meta_in = meta if meta is not None else {
        "duration_secs": 125.0, "sample_interval_secs": 2.0, "requested_interval_secs": 2.0,
        "max_frames": 60, "distinct_screens": 3, "frames_selected": 3}

    def fake_extract(path, interval_secs=2.0, max_frames=60, similarity_threshold=0.93, meta=None):
        meta.update(meta_in)
        return _frames(3)

    def fake_vision(client, provider, model, frames, batch_size=4, progress_fn=None, report=None):
        report.update({"total_batches": 1, "failed_batches": 0, "gaps": [], "reasons": []})
        report.update(report_in or {})
        return raw

    monkeypatch.setattr(va, "extract_frames", fake_extract)
    monkeypatch.setattr(va, "analyze_frames_with_vision", fake_vision)
    monkeypatch.setattr(va, "consolidate_to_test_case", lambda *a, **k: consolidated)
    return va.analyze_video(None, "anthropic", "m", "x.mp4", {"frame_interval": 2.0, "max_frames": 60})


def test_duration_is_measured_not_taken_from_the_language_model(monkeypatch):
    tc = _run_pipeline(monkeypatch, {"test_case_name": "T", "steps": [{"action": "a"}], "video_duration": "47:13"})
    assert tc["video_duration"] == "02:05"
    assert tc["total_steps"] == 1 and tc["frames_analyzed"] == 3


def test_an_unknown_duration_is_blank_not_invented(monkeypatch):
    tc = _run_pipeline(monkeypatch, {"steps": [{"action": "a"}], "video_duration": "9 min"},
                       meta={"duration_secs": 0, "sample_interval_secs": 2.0, "requested_interval_secs": 2.0, "max_frames": 60})
    assert tc["video_duration"] == ""


def test_missing_consolidated_steps_fall_back_to_the_observed_ones_with_a_note(monkeypatch):
    tc = _run_pipeline(monkeypatch, {"test_case_name": "T", "preconditions": "Logged in", "test_data_summary": []})
    assert tc["steps"][0]["action"] == "Click Create" and tc["steps"][0]["expected_result"] == "Form opens"
    assert tc["preconditions"] == ["Logged in"] and tc["test_data_summary"] == {}
    assert any("returned no steps" in w for w in tc["analysis_warnings"])


def test_partial_failures_and_coverage_limits_become_visible_warnings(monkeypatch):
    meta = {"duration_secs": 600.0, "sample_interval_secs": 10.0, "requested_interval_secs": 2.0, "max_frames": 60,
            "widened_interval": True, "subsampled": True, "distinct_screens": 90, "frames_selected": 60,
            "not_read_to_end": True}
    tc = _run_pipeline(monkeypatch, {"steps": [{"action": "a"}]}, meta=meta,
                       report_in={"total_batches": 15, "failed_batches": 2, "gaps": ["01:00–01:30"], "reasons": ["the provider timed out"]})
    text = " | ".join(tc["analysis_warnings"])
    assert "10:00" in text and "every 10s instead of every 2s" in text
    assert "90 distinct screens" in text
    assert "2 of 15 frame batches" in text and "provider timed out" in text
    assert "could not be read to its end" in text


# ── workbook / json ──────────────────────────────────────────────────────────

HOSTILE = {
    "test_case_name": '=HYPERLINK("http://evil.example","Open")',
    "oracle_module": "Procurement",
    "video_duration": "02:05", "frames_analyzed": 3, "total_steps": 2,
    "preconditions": "Logged in as buyer\x0b (one string, with a control character)",
    "steps": [
        {"step_no": 1, "timestamp": "00:02", "action": "+cmd|' /C calc'!A0 " + "very long " * 80,
         "expected_result": ["list", "instead of text"], "test_data": None},
        "a stray string instead of a step",
    ],
    "test_data_summary": [{"field": "Supplier", "value": "ACME"}, {"Amount": "5000"}],
    "raw_steps": [{"step_no": 1, "action": "@SUM(1+1)", "test_data_entered": 12}, "junk"],
    "analysis_warnings": ["3 of 15 frame batches could not be analysed (the provider timed out)."],
}


def test_workbook_survives_hostile_shapes_and_is_formula_safe(tmp_path):
    path = vob.build_video_excel(HOSTILE, {}, "job-12345678", str(tmp_path))
    wb = load_workbook(path)
    assert wb.sheetnames == ["Test Case Summary", "Test Steps", "Test Data", "Raw Vision Steps"]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", f"{ws.title}!{c.coordinate} is a formula"
    summary = [str(c.value) for row in wb["Test Case Summary"].iter_rows() for c in row if c.value]
    assert any("ANALYSIS NOTES" in t for t in summary) and any("3 of 15 frame batches" in t for t in summary)
    assert any(t.startswith("• Logged in as buyer") and "\x0b" not in t for t in summary)
    data = {r[0].value: r[1].value for r in wb["Test Data"].iter_rows(min_row=2)}
    assert data == {"Supplier": "ACME", "Amount": "5000"}
    steps = wb["Test Steps"]
    assert steps.max_row == 2                                   # the stray string was dropped
    assert steps["G2"].value == "list; instead of text"
    assert steps.row_dimensions[2].height > 60                  # the long action is not clipped
    assert steps.freeze_panes == "A2"


def test_empty_test_case_still_builds_a_workbook(tmp_path):
    path = vob.build_video_excel({}, {}, "job-1", str(tmp_path))
    wb = load_workbook(path)
    assert wb["Test Steps"]["A2"].value == "No steps were extracted."
    assert wb["Test Data"]["A2"].value.startswith("No test data")


def test_json_filenames_do_not_collide_within_a_second(tmp_path):
    a = vob.build_video_json({"steps": []}, {}, str(tmp_path), 1.0)
    b = vob.build_video_json({"steps": []}, {}, str(tmp_path), 1.0)
    assert a != b and os.path.exists(a) and os.path.exists(b)
    assert json.load(open(a, encoding="utf-8"))["meta"]["analysis_warnings"] == []


def test_json_output_carries_the_warnings(tmp_path):
    p = vob.build_video_json(HOSTILE, {"provider": "anthropic"}, str(tmp_path), 2.0)
    data = json.load(open(p, encoding="utf-8"))
    assert data["meta"]["analysis_warnings"] == HOSTILE["analysis_warnings"]
    assert "raw_steps" not in data["test_case"]


# ── routes ───────────────────────────────────────────────────────────────────

def test_video_form_limits_reject_absurd_values():
    import httpx
    import app as app_module
    from app import app, get_current_user

    from core.auth import create_access_token

    app.dependency_overrides[get_current_user] = lambda: {"id": 1, "email": "t@example.com", "role": "user"}
    # The pre-auth request guard refuses multipart without a valid session token before routing.
    headers = {"Authorization": f"Bearer {create_access_token(1, 't@example.com')}"}
    try:
        transport = httpx.ASGITransport(app=app)

        async def go():
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                files = {"file": ("a.mp4", b"xx", "video/mp4")}
                bad_frames = await c.post("/video/upload", files=files, data={"max_frames": "100000", "api_key": "k"}, headers=headers)
                bad_interval = await c.post("/video/upload", files=files, data={"frame_interval": "0", "api_key": "k"}, headers=headers)
                return bad_frames.status_code, bad_interval.status_code

        import asyncio
        assert asyncio.run(go()) == (422, 422)
    finally:
        app.dependency_overrides.pop(get_current_user, None)
