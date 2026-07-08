"""
Video Analyzer — AI-powered test step extraction from Oracle Fusion screen recordings.
Extracts frames using OpenCV, analyzes with a vision-capable LLM (Anthropic, OpenAI, Gemini, etc.).
"""
import base64, json, logging, time, os, tempfile
from typing import Callable, Optional

from .test_generator import _strip_json_fences

logger = logging.getLogger(__name__)


def _patch_timestamps(steps: list, frames: list) -> list:
    """Overwrite AI-guessed timestamps with actual frame timestamps."""
    for i, step in enumerate(steps):
        if i < len(frames):
            step["timestamp"] = frames[i]["timestamp"]
    return steps

VISION_SYSTEM_PROMPT = """You are an Oracle Fusion Cloud QA expert analyzing screen recordings of Oracle Fusion Cloud test runs or automation evidence videos.

Your task is to examine each screenshot frame and extract precise test step information.

EXTRACTION RULES:
1. Identify the EXACT Oracle Fusion screen name (e.g. "Manage Purchase Orders", "Create Supplier Invoice")
2. Identify the EXACT navigation path (e.g. "Navigator > Procurement > Purchase Orders > Manage Purchase Orders")
3. Describe the user action in clear imperative form (e.g. "Click 'Create' button", "Enter supplier name 'ACME Corp'")
4. Identify the exact Oracle UI element name (button, field, link, tab)
5. Extract any test data visible (field values, search criteria, amounts, dates)
6. Describe what the screen shows AFTER the action (success message, next screen, populated field)
7. Set is_meaningful=false for loading screens, identical screens, or non-action frames

Return ONLY valid JSON. No markdown. No explanation."""

CONSOLIDATION_SYSTEM_PROMPT = """You are a senior Oracle Fusion Cloud QA architect. You have been given a series of test steps extracted from a video recording of an Oracle Fusion Cloud test run.

Your task is to consolidate these raw steps into a clean, professional test case document.

QUALITY STANDARDS:
- Remove duplicate/redundant steps (keep the most informative version)
- Reorder if any steps appear out of sequence
- Add logical preconditions based on the steps observed
- Write the expected final outcome based on what the video shows
- Identify the Oracle module and process name from the steps
- Use exact Oracle Fusion UI terminology
- Test data must be specific (use actual values seen in the video)
- Return ONLY valid JSON. No markdown. No explanation."""


def check_vision_support(provider: str) -> bool:
    """Return True if provider supports vision/image input."""
    return provider.lower() in ("anthropic", "openai", "gemini", "openrouter", "togetherai")


def extract_frames(video_path: str, interval_secs: float = 2.0, max_frames: int = 60, similarity_threshold: float = 0.93) -> list:
    """Extract key frames from video using OpenCV with similarity filtering."""
    try:
        import cv2
    except ImportError:
        raise ImportError("opencv-python is required for video analysis. Run: pip install opencv-python")

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"Could not open video file: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration_secs = total_frames / fps

    frame_interval = max(1, int(fps * interval_secs))
    frames = []
    prev_thumb = None
    frame_no = 0

    logger.info(f"Video: {duration_secs:.1f}s, {fps:.1f}fps, interval={frame_interval} frames")

    try:
        while len(frames) < max_frames:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ret, frame = cap.read()
            if not ret:
                break

            # Similarity check using small thumbnail
            thumb = cv2.resize(frame, (160, 90))
            if prev_thumb is not None:
                diff = cv2.absdiff(thumb, prev_thumb)
                similarity = 1.0 - (diff.mean() / 255.0)
                if similarity > similarity_threshold:
                    frame_no += frame_interval
                    continue

            prev_thumb = thumb.copy()
            timestamp = frame_no / fps
            mins = int(timestamp // 60)
            secs = int(timestamp % 60)
            ts_str = f"{mins:02d}:{secs:02d}"

            # Encode as JPEG base64
            _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            b64 = base64.b64encode(buf.tobytes()).decode('utf-8')

            frames.append({
                'frame_no': frame_no,
                'timestamp': ts_str,
                'timestamp_secs': timestamp,
                'base64': b64,
            })

            frame_no += frame_interval
    finally:
        cap.release()

    logger.info(f"Extracted {len(frames)} key frames from {total_frames} total frames")
    return frames


def _call_vision_anthropic(client, model: str, frames: list, step_offset: int) -> list:
    """Analyze a batch of frames using the Anthropic Vision API."""
    content = [
        {
            "type": "text",
            "text": f"""Analyze these {len(frames)} sequential Oracle Fusion Cloud screenshots (frames {step_offset+1} to {step_offset+len(frames)}).

For EACH screenshot IN ORDER, extract:
- step_no: integer starting at {step_offset+1}
- timestamp: string like "01:23"
- screen_name: exact Oracle Fusion screen/page name
- navigation_path: full Navigator > ... path or empty string
- action: what the user did (imperative, specific: "Click 'Save and Close'", "Enter '1000' in Amount field")
- ui_element: exact Oracle button/field/link/tab label
- test_data_entered: specific value entered/selected, or null
- observed_state: what the screen shows (success msg, next page, field populated)
- is_meaningful: true if this shows a distinct user action, false if loading/duplicate

Return ONLY: {{"steps": [...]}}"""
        }
    ]

    for f in frames:
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": f["base64"]
            }
        })
        content.append({"type": "text", "text": f"[Screenshot at {f['timestamp']}]"})

    response = client.messages.create(
        model=model,
        max_tokens=4096,
        system=VISION_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": content}]
    )

    raw = response.content[0].text.strip()
    result = json.loads(_strip_json_fences(raw))
    return _patch_timestamps(result.get("steps", []), frames)


def _call_vision_openai(client, model: str, frames: list, step_offset: int, is_groq: bool = False) -> list:
    """Analyze a batch of frames with OpenAI (or Groq) Vision."""
    user_content = [
        {
            "type": "text",
            "text": f"""Analyze these {len(frames)} sequential Oracle Fusion Cloud screenshots (frames {step_offset+1} to {step_offset+len(frames)}).

For EACH screenshot IN ORDER, extract:
- step_no: integer starting at {step_offset+1}
- timestamp: string like "01:23"
- screen_name: exact Oracle Fusion screen/page name
- navigation_path: full Navigator > ... path or empty string
- action: what the user did (imperative, specific)
- ui_element: exact Oracle button/field/link/tab label
- test_data_entered: specific value entered or null
- observed_state: what the screen shows after the action
- is_meaningful: true if distinct user action, false if loading/duplicate

Return ONLY: {{"steps": [...]}}"""
        }
    ]

    for f in frames:
        user_content.append({
            "type": "image_url",
            "image_url": {
                "url": f"data:image/jpeg;base64,{f['base64']}",
                "detail": "low"
            }
        })

    response = client.chat.completions.create(
        model=model,
        max_tokens=4096,
        messages=[
            {"role": "system", "content": VISION_SYSTEM_PROMPT},
            {"role": "user", "content": user_content}
        ]
    )

    raw = response.choices[0].message.content.strip()
    result = json.loads(_strip_json_fences(raw))
    return _patch_timestamps(result.get("steps", []), frames)


def _call_vision_gemini(client, model: str, frames: list, step_offset: int) -> list:
    """Analyze a batch of frames with Google Gemini Vision."""
    from google.genai import types

    prompt_text = f"""Analyze these {len(frames)} sequential Oracle Fusion Cloud screenshots (frames {step_offset+1} to {step_offset+len(frames)}).

For EACH screenshot IN ORDER, extract:
- step_no: integer starting at {step_offset+1}
- timestamp: string like "01:23"
- screen_name: exact Oracle Fusion screen/page name
- navigation_path: full Navigator > ... path or empty string
- action: what the user did (imperative, specific)
- ui_element: exact Oracle button/field/link/tab label
- test_data_entered: specific value entered or null
- observed_state: what the screen shows after the action
- is_meaningful: true if distinct user action, false if loading/duplicate

Return ONLY: {{"steps": [...]}}"""

    contents = [prompt_text]
    for f in frames:
        contents.append(types.Part.from_bytes(
            data=base64.b64decode(f["base64"]),
            mime_type="image/jpeg",
        ))
        contents.append(f"[Screenshot at {f['timestamp']}]")

    response = client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=VISION_SYSTEM_PROMPT,
            max_output_tokens=4096,
        ),
    )

    raw = response.text.strip()
    result = json.loads(_strip_json_fences(raw))
    return _patch_timestamps(result.get("steps", []), frames)


def analyze_frames_with_vision(
    client, provider: str, model: str, frames: list,
    batch_size: int = 4, progress_fn: Optional[Callable] = None
) -> list:
    """Send frames to vision API in batches and collect all steps."""
    all_steps = []
    total_batches = (len(frames) + batch_size - 1) // batch_size

    for batch_idx in range(total_batches):
        batch = frames[batch_idx * batch_size : (batch_idx + 1) * batch_size]
        step_offset = len(all_steps)

        if progress_fn:
            progress_fn(batch_idx + 1, total_batches)

        logger.info(f"Analyzing batch {batch_idx+1}/{total_batches} ({len(batch)} frames)")

        try:
            if provider == "anthropic":
                steps = _call_vision_anthropic(client, model, batch, step_offset)
            elif provider == "gemini":
                steps = _call_vision_gemini(client, model, batch, step_offset)
            else:  # openai or groq
                steps = _call_vision_openai(client, model, batch, step_offset)

            meaningful = [s for s in steps if s.get("is_meaningful", True)]
            all_steps.extend(meaningful)

        except Exception as e:
            logger.warning(f"Batch {batch_idx+1} failed: {e}. Skipping.")
            # Add minimal placeholder steps for failed batch
            for i, f in enumerate(batch):
                all_steps.append({
                    "step_no": step_offset + i + 1,
                    "timestamp": f["timestamp"],
                    "screen_name": "Unknown",
                    "navigation_path": "",
                    "action": f"Frame at {f['timestamp']} — analysis failed",
                    "ui_element": "",
                    "test_data_entered": None,
                    "observed_state": "",
                    "is_meaningful": True,
                })

        # Rate limit courtesy pause between batches
        if batch_idx < total_batches - 1:
            time.sleep(1)

    # Renumber steps sequentially
    for i, step in enumerate(all_steps):
        step["step_no"] = i + 1

    return all_steps


TC_SCHEMA = """{
  "test_case_name": "<descriptive name: Module - Process e.g. Procurement - Create Standard Purchase Order>",
  "oracle_module": "<auto-detected Oracle module>",
  "process_name": "<business process name observed in video>",
  "test_type": "Positive|Negative|Regression",
  "priority": "P1|P2|P3",
  "preconditions": [
    "<specific Oracle prerequisite: e.g. Logged in as Procurement Manager>",
    "<data precondition: e.g. Active supplier ACME Corp exists>"
  ],
  "steps": [
    {
      "step_no": 1,
      "timestamp": "00:00",
      "action": "<exact user action>",
      "navigation_path": "Navigator > ... > ...",
      "ui_element": "<exact Oracle UI element label>",
      "test_data": "<specific value or null>",
      "expected_result": "<what Oracle shows after this step>"
    }
  ],
  "test_data_summary": {
    "<field name>": "<value used>"
  },
  "expected_final_outcome": "<final state of the system after all steps complete>",
  "actual_result_from_video": "Pass|Fail|Inconclusive",
  "video_duration": "<total duration>",
  "total_steps": 0,
  "automation_feasibility": "High|Medium|Low",
  "automation_notes": "<what makes this suitable or unsuitable for automation>",
  "notes": "<any observations, issues, or deviations noticed in the video>"
}"""


def consolidate_to_test_case(
    client, provider: str, model: str, raw_steps: list, params: dict
) -> dict:
    """Consolidate raw vision steps into a clean structured test case."""
    from .test_generator import call_ai, _strip_json_fences, _parse_json_with_recovery, _call_with_retry

    steps_text = json.dumps(raw_steps, indent=2)

    user_prompt = f"""These raw steps were extracted from an Oracle Fusion Cloud screen recording video.
Video filename: {params.get('filename', 'recording.mp4')}
Total raw steps observed: {len(raw_steps)}

RAW STEPS FROM VIDEO:
{steps_text[:20000]}

Consolidate these into a professional Oracle Fusion test case:
1. Remove duplicate, loading, or redundant steps
2. Combine micro-steps (e.g. "click field" + "type value" = "Enter value in field")
3. Add missing preconditions based on what the video shows
4. Write precise expected results for each step
5. Determine if the test shows a positive (happy path) or negative (error) scenario
6. Extract all test data values into test_data_summary

Return ONLY this exact JSON structure (no markdown):
{TC_SCHEMA}"""

    def _call():
        return call_ai(client, provider, model, CONSOLIDATION_SYSTEM_PROMPT, user_prompt, max_tokens=6000)

    raw = _call_with_retry(_call)
    return _parse_json_with_recovery(raw, client, provider, model, CONSOLIDATION_SYSTEM_PROMPT, max_tokens=6000, user_prompt=user_prompt)


def analyze_video(
    client, provider: str, model: str, video_path: str,
    params: dict, progress_fn: Optional[Callable] = None
) -> dict:
    """
    Full pipeline: extract frames -> vision analysis -> consolidate test case.
    progress_fn(stage: str, pct: int, message: str)
    """
    if not check_vision_support(provider):
        raise ValueError(f"Vision analysis requires Anthropic, OpenAI, Gemini, OpenRouter, or Together AI. Provider '{provider}' does not support image input.")

    interval = float(params.get("frame_interval", 2.0))
    max_frames = int(params.get("max_frames", 60))

    # Step 1: Extract frames
    if progress_fn:
        progress_fn("extracting", 10, "Extracting key frames from video...")

    frames = extract_frames(video_path, interval_secs=interval, max_frames=max_frames)
    if not frames:
        raise ValueError("No frames could be extracted from the video. Please check the file is a valid video.")

    logger.info(f"Extracted {len(frames)} frames for analysis")

    # Step 2: Vision analysis
    batch_size = 4
    total_batches = (len(frames) + batch_size - 1) // batch_size

    def _batch_progress(batch_idx, total):
        if progress_fn:
            pct = 15 + int((batch_idx / total) * 55)
            progress_fn("analyzing", pct, f"Analyzing frames — batch {batch_idx} of {total}...")

    raw_steps = analyze_frames_with_vision(client, provider, model, frames, batch_size=batch_size, progress_fn=_batch_progress)

    if not raw_steps:
        raise ValueError("No test steps could be extracted from the video frames.")

    logger.info(f"Extracted {len(raw_steps)} raw steps from vision analysis")

    # Step 3: Consolidate to test case
    if progress_fn:
        progress_fn("consolidating", 75, f"Consolidating {len(raw_steps)} steps into structured test case...")

    test_case = consolidate_to_test_case(client, provider, model, raw_steps, params)

    # Attach raw steps and metadata
    test_case["raw_steps"] = raw_steps
    test_case["frames_analyzed"] = len(frames)
    test_case["total_steps"] = len(test_case.get("steps", raw_steps))

    return test_case
