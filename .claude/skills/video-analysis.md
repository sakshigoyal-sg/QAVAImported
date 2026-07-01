# Skill: Video Analysis

Use this skill when the user asks about video-to-test-case extraction, uploading videos, analyzing screen recordings, video providers, frame extraction, or the video analysis output format.

---

## Pipeline (`core/video_analyzer.py`)

```
Upload MP4/MOV/AVI/MKV/WEBM → POST /video/upload → BackgroundTask
  → extract_frames()
      OpenCV: 1 frame every 2s, max 60 frames
      Similarity filter: skip frames with >93% pixel similarity (dedup loading screens)
  → analyze_frames_with_vision()
      Batches of 8 frames per LLM call
      Each frame → step: action, navigation_path, expected_result, timestamp, is_meaningful
  → _patch_timestamps()
      Syncs step timestamps to actual video time from frame metadata
  → consolidate_to_test_case()
      Primary LLM: merge all steps → single coherent test case
      Fills: module, process_name, test_type, preconditions, expected_final_outcome
  → validate_video_output()    ← ENABLE_AI_VALIDATION
  → video_output_builder.py   → Excel + JSON
  → knowledge_base.save_video_analysis()
```

---

## Provider Support

| Provider | Vision | Notes |
|---|---|---|
| Anthropic (claude-*) | ✅ | Primary — claude-opus-4-8 for consolidation |
| OpenAI (gpt-4o) | ✅ | Full vision support |
| Gemini (gemini-2.0-flash) | ✅ | Good for long videos |
| Groq | ❌ | No vision — will error if selected |
| OCI | ❌ | No vision API |

`check_vision_support(provider)` returns True/False — call before analysis.

---

## Frame Extraction Parameters

| Parameter | Default | Meaning |
|---|---|---|
| `interval_secs` | 2.0 | Extract 1 frame per N seconds |
| `max_frames` | 60 | Hard cap — never exceeds this |
| `similarity_threshold` | 0.93 | Skip frame if >93% similar to previous (avoids duplicates) |

Dependency: `opencv-python` must be installed (`pip install opencv-python`).

---

## Output Structure

```json
{
  "test_case": {
    "tc_name": "Create Standard Purchase Order in Oracle Procurement",
    "oracle_module": "Procurement",
    "process_name": "Purchase Order Creation",
    "test_type": "Positive",
    "priority": "High",
    "preconditions": "User must be logged in with Buyer role",
    "steps": [
      {
        "step_no": 1,
        "timestamp": "00:00:04",
        "navigation_path": "Navigator > Procurement > Purchase Orders > Manage Orders",
        "action": "Click Create button to open new PO form",
        "expected_result": "New Purchase Order form opens",
        "is_meaningful": true
      }
    ],
    "expected_final_outcome": "PO saved with status Pending Approval",
    "test_data": "Supplier: ABC Corp (SUPP-001), Amount: $5,000, BU: US Business Unit"
  }
}
```

Output files:
```
outputs/VideoAnalysis_<module>_<timestamp>.xlsx
outputs/VideoAnalysis_<module>_<timestamp>.json
```

---

## API Endpoints

```
POST /video/upload                         # standard upload
Content-Type: multipart/form-data
Fields: file (video), provider, model

POST /enterprise/video                     # enterprise endpoint with model selection
Fields: file, provider, model, module
```

---

## KB Auto-Save

After each successful analysis:
```
knowledge_base/video_analysis/kb_<id>_<module>_video.json
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `opencv not found` | Package missing | `pip install opencv-python` |
| Empty steps | All frames filtered as non-meaningful | Lower `similarity_threshold` or increase `interval_secs` |
| Wrong module detected | LLM couldn't infer from video | Set `module` field explicitly in upload request |
| Steps have no Navigator paths | Screen recording didn't show navigation | Add manually in review or re-record from Navigator |
| Slow (>2 min for 5-min video) | 60 frames × vision calls | Normal — each batch call takes 3–5s |

---

## Key Files

| File | Role |
|---|---|
| `core/video_analyzer.py` | Frame extraction + vision analysis + consolidation |
| `core/video_output_builder.py` | Excel + JSON output formatting |
| `app.py:/video/upload` | Upload route |
| `app.py:/enterprise/video` | Enterprise route with model selection |
