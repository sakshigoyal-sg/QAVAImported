"""
FDD Generator — AI-powered Functional Design Document generation.
Uses existing multi-LLM infrastructure exclusively:
  - call_ai()                    for all LLM calls
  - _call_with_retry()           for retry/backoff
  - _parse_json_with_recovery()  for JSON parsing
  - parse_document()             for PDF/DOCX/XLSX
  - extract_frames()             for video frame extraction
  - check_vision_support()       to guard vision calls
No new AI clients are created here — clients are passed in from app.py.
"""
import base64
import json
import logging
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from core.test_generator import (
    call_ai,
    _call_with_retry,
    _parse_json_with_recovery,
    _strip_json_fences,
)
from core.document_parser import parse_document, truncate_for_llm
from core.video_analyzer import extract_frames, check_vision_support

logger = logging.getLogger(__name__)

# ─── File type sets ────────────────────────────────────────────────────────────

TEXT_EXTENSIONS  = {".pdf", ".docx", ".doc", ".txt", ".md", ".xlsx", ".xls"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".webm", ".mkv"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a"}
ALL_EXTENSIONS   = TEXT_EXTENSIONS | IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

# ─── Vision helpers ────────────────────────────────────────────────────────────

_IMAGE_PROMPT = (
    "You are a business analyst reviewing source material for a Functional Design Document (FDD).\n\n"
    "Examine this image carefully and extract ALL of the following:\n"
    "1. All visible text, labels, field names, and data values\n"
    "2. Any process flows, workflow steps, or decision logic shown\n"
    "3. Functional requirements or business rules visible\n"
    "4. User interface elements and their purpose\n"
    "5. Data structures, tables, or lists\n"
    "6. System integrations, data flows, or architecture elements\n"
    "7. Any Oracle Fusion module names, navigation paths, or screen names\n\n"
    "Provide a thorough, structured description suitable for writing an FDD. "
    "Focus on business/functional content — not visual styling."
)


def _describe_image_anthropic(client, model: str, b64: str, mime: str) -> str:
    resp = client.messages.create(
        model=model,
        max_tokens=2048,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}},
            {"type": "text", "text": _IMAGE_PROMPT},
        ]}],
    )
    return resp.content[0].text


def _describe_image_openai(client, model: str, b64: str, mime: str) -> str:
    resp = client.chat.completions.create(
        model=model,
        max_tokens=2048,
        messages=[{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "high"}},
            {"type": "text", "text": _IMAGE_PROMPT},
        ]}],
    )
    return resp.choices[0].message.content


def _describe_image_gemini(client, model: str, b64: str, mime: str) -> str:
    from google.genai import types
    resp = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=base64.b64decode(b64), mime_type=mime),
            _IMAGE_PROMPT,
        ],
        config=types.GenerateContentConfig(max_output_tokens=2048),
    )
    return resp.text


def _describe_image(client, provider: str, model: str, file_path: str) -> str:
    """Describe an image using the passed-in client (same dispatcher pattern as video_analyzer)."""
    if not check_vision_support(provider):
        return f"[Image: vision not supported by provider '{provider}']"

    _MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".gif": "image/gif", ".webp": "image/webp"}
    mime = _MIME.get(Path(file_path).suffix.lower(), "image/jpeg")

    with open(file_path, "rb") as fh:
        b64 = base64.b64encode(fh.read()).decode("utf-8")

    if provider == "anthropic":
        return _describe_image_anthropic(client, model, b64, mime)
    elif provider == "gemini":
        return _describe_image_gemini(client, model, b64, mime)
    else:  # openai, groq, openrouter, togetherai
        return _describe_image_openai(client, model, b64, mime)


# ─── Stage 1 — File content extraction ────────────────────────────────────────

def extract_file_content(
    file_path: str,
    filename: str,
    client,
    provider: str,
    model: str,
) -> dict:
    """Extract content from one file using existing framework processors."""
    ext = Path(filename).suffix.lower()
    result = {
        "filename": filename,
        "file_type": ext.lstrip(".").upper() or "UNKNOWN",
        "extracted_content": "",
        "extraction_method": "",
        "char_count": 0,
        "status": "ok",
        "error": None,
    }
    temp_files = []

    try:
        if ext in TEXT_EXTENSIONS:
            # ── Use existing parse_document pipeline ──
            parsed = parse_document(file_path)
            result["extracted_content"] = truncate_for_llm(parsed.raw_text, max_chars=40000)
            result["extraction_method"] = f"parse_document/{parsed.source_format}"
            result["char_count"] = parsed.char_count

        elif ext in IMAGE_EXTENSIONS:
            # ── Use existing vision dispatcher ──
            description = _call_with_retry(
                lambda: _describe_image(client, provider, model, file_path),
                retries=2,
            )
            result["extracted_content"] = description
            result["extraction_method"] = f"vision/{provider}"
            result["char_count"] = len(description)

        elif ext in VIDEO_EXTENSIONS:
            # ── Use existing extract_frames + vision dispatcher ──
            frames = extract_frames(file_path, interval_secs=3.0, max_frames=25,
                                    similarity_threshold=0.92)
            if frames and check_vision_support(provider):
                descriptions = []
                for frame in frames[:20]:
                    # Write frame to temp file for _describe_image
                    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
                        tf.write(base64.b64decode(frame["base64"]))
                        tmp_path = tf.name
                    temp_files.append(tmp_path)
                    try:
                        desc = _call_with_retry(
                            lambda p=tmp_path: _describe_image(client, provider, model, p),
                            retries=2,
                        )
                        descriptions.append(f"[Frame {frame['timestamp']}]: {desc}")
                    except Exception as ve:
                        logger.warning(f"Vision frame failed for {filename}: {ve}")
                content = "\n\n".join(descriptions) if descriptions else "[No frames described]"
            else:
                content = (
                    f"[Video: {filename} — {len(frames)} frames extracted. "
                    f"Vision not available for provider '{provider}'. "
                    f"Please provide a text summary of the video content.]"
                )
            result["extracted_content"] = content
            result["extraction_method"] = f"video_frames/{provider}"
            result["char_count"] = len(content)

        elif ext in AUDIO_EXTENSIONS:
            result["extracted_content"] = (
                f"[Audio file: {filename} — audio transcription is not supported in the "
                f"current framework. Please provide a text transcript or summary.]"
            )
            result["extraction_method"] = "unsupported/audio"
            result["status"] = "skipped"

        else:
            result["extracted_content"] = f"[Unsupported file type: {ext}]"
            result["extraction_method"] = "unsupported"
            result["status"] = "skipped"

    except Exception as exc:
        logger.warning(f"Failed to extract content from {filename}: {exc}")
        result["extracted_content"] = f"[Could not be processed: {str(exc)[:300]}]"
        result["extraction_method"] = "failed"
        result["status"] = "failed"
        result["error"] = str(exc)[:300]

    finally:
        for tf in temp_files:
            try:
                if os.path.exists(tf):
                    os.remove(tf)
            except Exception:
                pass

    return result


# ─── Stage 2 — Content synthesis ──────────────────────────────────────────────

_SYNTHESIS_SYSTEM = (
    "You are a senior Oracle Fusion Cloud functional consultant and business analyst. "
    "Analyze the provided source material to identify and extract all functional design content. "
    "Base ALL output strictly on what is stated in the source material. "
    "Do NOT invent, assume, or pad with generic content. "
    "If a category has no relevant content, return an empty list/string. "
    "Return ONLY valid JSON — no markdown, no code fences, no explanation."
)

_SYNTHESIS_SCHEMA = """{
  "project_context": "<overall project description from source material, or empty string>",
  "business_processes": [
    {
      "id": "BP-001",
      "name": "<process name from source>",
      "description": "<what the process does>",
      "actors_roles": ["<role name>"],
      "trigger": "<what initiates this process>",
      "steps": ["<step 1>", "<step 2>"],
      "expected_outcome": "<result of process>",
      "exceptions": ["<exception or edge case>"],
      "source_file": "<which file this came from>"
    }
  ],
  "functional_requirements": [
    {
      "id": "FR-001",
      "title": "<short title>",
      "description": "<full requirement from source>",
      "business_rule": "<business rule if any>",
      "acceptance_criteria": ["<criterion>"],
      "dependencies": ["<dep>"],
      "priority": "High|Medium|Low",
      "source_file": "<which file>"
    }
  ],
  "design_decisions": [
    {
      "id": "DD-001",
      "area": "<area>",
      "decision": "<decision>",
      "rationale": "<why>",
      "impact": "<impact>"
    }
  ],
  "roles": [
    {
      "name": "<role name>",
      "description": "<description>",
      "responsibilities": ["<responsibility>"],
      "system_access": "<Oracle module or system>"
    }
  ],
  "integrations": [
    {
      "name": "<integration name>",
      "systems": "<source → target>",
      "direction": "inbound|outbound|bidirectional",
      "data_exchanged": "<description>",
      "frequency": "real-time|batch|triggered"
    }
  ],
  "data_requirements": [
    {
      "category": "master|transaction|migration",
      "name": "<entity name>",
      "description": "<description>",
      "key_fields": ["<field>"],
      "volume_estimate": "<if mentioned, else empty>"
    }
  ],
  "open_questions": [
    {
      "id": "OQ-001",
      "topic": "<topic>",
      "question": "<question>",
      "owner": "<owner if mentioned>",
      "impact": "<what is blocked>"
    }
  ],
  "glossary_terms": [
    { "term": "<term>", "definition": "<definition>" }
  ]
}"""


def synthesize_content(client, provider: str, model: str, extracted: list) -> dict:
    """Stage 2: Synthesize extracted file content into structured FDD elements via call_ai."""
    blocks = []
    for ec in extracted:
        if ec["status"] not in ("failed",) and ec["extracted_content"].strip():
            blocks.append(
                f"=== SOURCE FILE: {ec['filename']} ({ec['file_type']}) ===\n"
                f"{ec['extracted_content']}"
            )

    if not blocks:
        raise ValueError(
            "No content could be extracted from the uploaded files. "
            "Please check that the files contain readable text or are supported formats."
        )

    combined = truncate_for_llm("\n\n".join(blocks), max_chars=80000)

    user_prompt = (
        f"Analyze the following source material and extract all functional design content.\n\n"
        f"SOURCE MATERIAL:\n{combined}\n\n"
        f"Return a JSON object matching this exact schema:\n{_SYNTHESIS_SCHEMA}\n\n"
        f"RULES:\n"
        f"- Only include content explicitly present in the source material\n"
        f"- For empty categories, return []\n"
        f"- Set source_file to the filename each item came from\n"
        f"- Do not invent or pad with generic Oracle content"
    )

    raw = _call_with_retry(
        lambda: call_ai(client, provider, model, _SYNTHESIS_SYSTEM, user_prompt, max_tokens=8000)
    )
    return _parse_json_with_recovery(raw, client, provider, model, _SYNTHESIS_SYSTEM, max_tokens=8000)


# ─── Stage 3a — FDD section generation ────────────────────────────────────────

_SECTION_SYSTEM = (
    "You are a senior Oracle Fusion Cloud functional consultant writing a professional FDD. "
    "Generate each section based ONLY on the provided synthesis data. "
    "If a section cannot be populated from source data, write exactly: "
    "'Insufficient source material — requires input from stakeholders'. "
    "Add a confidence level (HIGH/MEDIUM/LOW) to each top-level section. "
    "HIGH = well documented in sources. MEDIUM = partially covered. LOW = minimal or inferred. "
    "Return ONLY valid JSON — no markdown, no code fences, no explanation."
)


def generate_fdd_sections(client, provider: str, model: str, synthesis: dict, params: dict) -> dict:
    """Stage 3a: Generate FDD sections 1-7 and 9-10 from synthesis data."""
    project_name = params.get("project_name", "Oracle Fusion Cloud Implementation")
    today = datetime.now().strftime("%d %B %Y")
    insuf = "Insufficient source material — requires input from stakeholders"

    # Trim synthesis to avoid prompt overflow
    synthesis_str = json.dumps(synthesis, indent=2)
    if len(synthesis_str) > 35000:
        synthesis_str = synthesis_str[:35000] + "\n... [truncated]"

    user_prompt = f"""Using the synthesis data below, generate FDD sections 1–7 and 9–10.

PROJECT: {project_name}
DATE: {today}

SYNTHESIS DATA:
{synthesis_str}

Return exactly this JSON structure (fill every field from source data, use "{insuf}" where data is absent):
{{
  "1": {{
    "title": "Document Control",
    "confidence": "HIGH",
    "1.1": {{"title": "Document Information", "content": "Document Title: {project_name} FDD | Version: 1.0 | Date: {today} | Status: Draft | Prepared By: AI-Generated"}},
    "1.2": {{"title": "Version History", "table": [{{"Version": "1.0", "Date": "{today}", "Author": "AI-Generated", "Description": "Initial auto-generated draft"}}]}},
    "1.3": {{"title": "Document Purpose", "content": "<2-3 sentences on why this FDD exists>"}},
    "1.4": {{"title": "Scope", "in_scope": ["<item from source>"], "out_of_scope": ["<item>"]}}
  }},
  "2": {{
    "title": "Executive Summary",
    "confidence": "HIGH|MEDIUM|LOW",
    "2.1": {{"title": "Project Overview", "content": "<paragraph>"}},
    "2.2": {{"title": "Key Objectives", "items": ["<objective>"]}},
    "2.3": {{"title": "Solution Overview", "content": "<paragraph>"}}
  }},
  "3": {{
    "title": "Business Process Overview",
    "confidence": "HIGH|MEDIUM|LOW",
    "processes": [
      {{
        "number": "3.1",
        "name": "<name>",
        "description": "<description>",
        "actors_table": [{{"Role": "<role>", "Responsibility": "<responsibility>"}}],
        "trigger": "<trigger>",
        "steps": ["<step 1>", "<step 2>"],
        "expected_outcome": "<outcome>",
        "exceptions": ["<exception>"]
      }}
    ]
  }},
  "4": {{
    "title": "Functional Requirements",
    "confidence": "HIGH|MEDIUM|LOW",
    "summary_table": [{{"FR-ID": "FR-001", "Title": "<title>", "Priority": "High", "Status": "Open"}}],
    "requirements": [
      {{
        "id": "FR-001",
        "title": "<title>",
        "description": "<full description from source>",
        "business_rule": "<rule>",
        "acceptance_criteria": ["<criterion>"],
        "dependencies": ["<dep>"]
      }}
    ]
  }},
  "5": {{
    "title": "Solution Design",
    "confidence": "HIGH|MEDIUM|LOW",
    "5.1": {{"title": "Design Overview", "content": "<paragraph>"}},
    "5.2": {{"title": "Configuration Decisions", "table": [{{"Decision Area": "<area>", "Decision": "<decision>", "Rationale": "<rationale>", "Impact": "<impact>"}}]}},
    "5.3": {{"title": "Customizations and Extensions", "table": [{{"Type": "<type>", "Description": "<desc>", "Business Justification": "<justification>", "Priority": "High|Medium|Low"}}]}},
    "5.4": {{"title": "Integration Design", "integrations": [{{"name": "<name>", "systems": "<A → B>", "description": "<desc>", "direction": "<dir>", "frequency": "<freq>"}}]}}
  }},
  "6": {{
    "title": "Data Requirements",
    "confidence": "HIGH|MEDIUM|LOW",
    "6.1": {{"title": "Master Data", "table": [{{"Entity": "<entity>", "Description": "<desc>", "Key Fields": "<fields>", "Volume": "<volume>"}}]}},
    "6.2": {{"title": "Transaction Data", "content": "<paragraph>"}},
    "6.3": {{"title": "Migration Considerations", "items": ["<item>"]}}
  }},
  "7": {{
    "title": "Security and Access",
    "confidence": "HIGH|MEDIUM|LOW",
    "7.1": {{"title": "User Roles", "table": [{{"Role Name": "<role>", "Description": "<desc>", "Module Access": "<access>", "Key Responsibilities": "<resp>"}}]}},
    "7.2": {{"title": "Security Considerations", "items": ["<item>"]}}
  }},
  "9": {{
    "title": "Open Points and Assumptions",
    "confidence": "HIGH|MEDIUM|LOW",
    "9.1": {{"title": "Open Points", "table": [{{"ID": "OQ-001", "Topic": "<topic>", "Description": "<desc>", "Owner": "<owner>", "Target Date": "TBD", "Status": "Open"}}]}},
    "9.2": {{"title": "Assumptions", "items": ["<assumption>"]}},
    "9.3": {{"title": "Risks and Dependencies", "table": [{{"Risk/Dependency": "<item>", "Impact": "<impact>", "Mitigation": "<mitigation>"}}]}}
  }},
  "10": {{
    "title": "Appendix",
    "confidence": "HIGH",
    "10.1": {{"title": "Glossary", "table": [{{"Term": "<term>", "Definition": "<definition>"}}]}},
    "10.2": {{"title": "Reference Documents", "items": ["<list source files used>"]}}
  }}
}}"""

    raw = _call_with_retry(
        lambda: call_ai(client, provider, model, _SECTION_SYSTEM, user_prompt, max_tokens=16000),
        retries=2,
    )
    return _parse_json_with_recovery(raw, client, provider, model, _SECTION_SYSTEM, max_tokens=16000)


# ─── Stage 3b — Test cases (Section 8) ────────────────────────────────────────

_TC_SYSTEM = (
    "You are a senior Oracle Fusion Cloud QA architect generating test cases from an FDD. "
    "Generate test cases ONLY for the provided functional requirements. "
    "Each FR needs: happy path (TC-[ID]-01), negative (TC-[ID]-02), boundary (TC-[ID]-03). "
    "TC IDs must reference actual FR IDs — no generic test cases. "
    "Return ONLY a valid JSON array — no markdown, no code fences."
)


def generate_test_cases_section(client, provider: str, model: str, synthesis: dict) -> list:
    """Stage 3b: Generate Section 8 test cases from functional requirements."""
    reqs = synthesis.get("functional_requirements", [])
    if not reqs:
        return []

    reqs_str = json.dumps(reqs[:30], indent=2)  # cap to avoid token overflow

    user_prompt = (
        f"Generate unit test cases for these functional requirements:\n\n"
        f"{reqs_str}\n\n"
        f"Return a JSON array:\n"
        f'[\n'
        f'  {{\n'
        f'    "tc_id": "TC-FR001-01",\n'
        f'    "title": "<descriptive title>",\n'
        f'    "related_fr_id": "FR-001",\n'
        f'    "process_area": "<process name>",\n'
        f'    "test_type": "Positive|Negative|Boundary",\n'
        f'    "preconditions": ["<precondition>"],\n'
        f'    "steps": [\n'
        f'      {{"step_no": 1, "action": "<action>", "expected_result": "<result>"}}\n'
        f'    ],\n'
        f'    "expected_result": "<overall expected result>",\n'
        f'    "pass_criteria": "<pass criteria>"\n'
        f'  }}\n'
        f']\n\n'
        f"Generate TC-[FR-ID]-01 (Happy Path), TC-[FR-ID]-02 (Negative), "
        f"TC-[FR-ID]-03 (Boundary) for EVERY FR above."
    )

    try:
        raw = _call_with_retry(
            lambda: call_ai(client, provider, model, _TC_SYSTEM, user_prompt, max_tokens=8000),
            retries=2,
        )
        result = _parse_json_with_recovery(raw, client, provider, model, _TC_SYSTEM, max_tokens=8000)
        return result if isinstance(result, list) else result.get("test_cases", [])
    except Exception as exc:
        logger.warning(f"Test case generation failed (non-fatal): {exc}")
        return []


# ─── Main orchestrator ─────────────────────────────────────────────────────────

def generate_fdd(
    client,
    provider: str,
    model: str,
    file_entries: list,
    params: dict,
    progress_fn: Optional[Callable] = None,
) -> dict:
    """
    Main FDD pipeline — 4 stages.

    Args:
        client:      AI client (created by create_ai_client in app.py)
        provider:    Provider name string
        model:       Model name string
        file_entries: list of {"filename": str, "path": str}
        params:      Job params dict (project_name, etc.)
        progress_fn: Optional callable(stage: str, pct: int, message: str)
    """
    start = time.time()

    def _prog(stage, pct, msg):
        logger.info(f"[FDD] {pct}% — {msg}")
        if progress_fn:
            progress_fn(stage, pct, msg)

    # ── Stage 1: Extract file content ──
    _prog("extracting", 10, f"Processing {len(file_entries)} source file(s)...")
    extracted = []
    n = len(file_entries)
    for i, entry in enumerate(file_entries):
        _prog("extracting", 10 + int(20 * i / max(n, 1)),
              f"Extracting: {entry['filename']}...")
        content = extract_file_content(
            entry["path"], entry["filename"], client, provider, model
        )
        extracted.append(content)

    # ── Stage 2: Synthesize ──
    _prog("synthesizing", 32, "Synthesizing content from all sources...")
    synthesis = synthesize_content(client, provider, model, extracted)

    # ── Stage 3a: Generate document sections ──
    _prog("generating", 52, "Generating FDD document sections...")
    sections = generate_fdd_sections(client, provider, model, synthesis, params)

    # ── Stage 3b: Generate test cases ──
    n_reqs = len(synthesis.get("functional_requirements", []))
    _prog("testcases", 74, f"Generating test cases for {n_reqs} functional requirement(s)...")
    test_cases = generate_test_cases_section(client, provider, model, synthesis)

    # ── Assemble result ──
    _prog("building", 90, "Assembling FDD document...")
    sections["8"] = {
        "title": "Unit Test Cases",
        "confidence": "HIGH" if test_cases else "LOW",
        "test_cases": test_cases,
    }

    today = datetime.now().strftime("%d %B %Y")
    elapsed = round(time.time() - start, 1)

    return {
        "project_name": params.get("project_name", "Oracle Fusion Cloud Implementation"),
        "generated_date": today,
        "generation_banner": (
            f"AUTO-GENERATED from {n} source file(s) on {today}. "
            f"Review all sections before finalizing."
        ),
        "source_files": extracted,
        "synthesis": synthesis,
        "sections": sections,
        "test_cases": test_cases,
        "stats": {
            "source_files_count": n,
            "functional_requirements_count": n_reqs,
            "business_processes_count": len(synthesis.get("business_processes", [])),
            "test_cases_count": len(test_cases),
            "elapsed_seconds": elapsed,
        },
    }
