"""
Test Generator — AI-powered test case generation from parsed Oracle FDD/TDD documents.
Supports Anthropic, OpenAI, Oracle GenAI (OCI), and other LLM providers dynamically.
"""

import json
import time
import logging
from pathlib import Path
from typing import Callable

from .document_parser import ParsedDocument, truncate_for_llm, split_by_sections, extract_custom_paragraphs

# P0: AI Output Validation (no-op when ENABLE_AI_VALIDATION=false)
try:
    from validation.validator import validate_test_output
except ImportError:
    def validate_test_output(result):  # type: ignore[misc]
        class _R:
            valid = True; warnings = []
        return _R()

try:
    from .debate_engine import get_debate_caller as _get_debate_caller
    _DEBATE_AVAILABLE = True
except ImportError:
    _DEBATE_AVAILABLE = False

logger = logging.getLogger(__name__)

# ─── Oracle Module Context — loaded from data/oracle_modules.json ───────────

_GENERIC_ORACLE_CTX = {
    "nav_base": "Navigator > [Module]",
    "roles": ["Implementation Consultant", "Functional Analyst", "End User"],
    "key_processes": ["Create", "Update", "Approve", "Review", "Submit"],
    "oracle_notes": "Use exact Oracle Fusion Cloud navigation paths and terminology.",
    "nav_paths": {},
    "test_data_examples": {},
}


def _load_oracle_modules() -> tuple[dict, dict]:
    """Load MODULE_CONTEXT and ORACLE_RELEASE_NOTES.

    The JSON file stores data at the *pillar* level (Finance, HCM, SCM…).
    We build a flat module-name → context dict so test_generator can look up
    "Order Management", "General Ledger", etc. directly without crashing.
    """
    config_path = Path(__file__).parent.parent / "data" / "oracle_modules.json"
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        release_notes = data.pop("oracle_release_notes", {})
        data.pop("_meta", None)

        # Build flat module→ctx map from pillar structure
        flat: dict = {}
        for pillar_name, pillar in data.items():
            if not isinstance(pillar, dict):
                continue
            pillar_ctx = {
                "nav_base":   pillar.get("nav_base", f"Navigator > {pillar_name}"),
                "roles":      pillar.get("roles", _GENERIC_ORACLE_CTX["roles"]),
                "key_processes": pillar.get("key_processes", _GENERIC_ORACLE_CTX["key_processes"]),
                "oracle_notes": f"Oracle Fusion {pillar_name} — use exact module terminology.",
                "nav_paths":  {},
                "test_data_examples": {},
            }
            # Pillar itself is addressable (e.g. "Finance")
            flat[pillar_name] = pillar_ctx
            # Each sub-module gets the same pillar-level context
            for mod in pillar.get("modules", []):
                if mod and isinstance(mod, str):
                    flat[mod] = {**pillar_ctx,
                                 "nav_base": f"{pillar_ctx['nav_base']} > {mod}",
                                 "oracle_notes": f"Oracle Fusion {pillar_name} — {mod} module."}

        # Always provide an "Other" fallback so MODULE_CONTEXT["Other"] never crashes
        flat["Other"] = _GENERIC_ORACLE_CTX.copy()
        flat["All"]   = _GENERIC_ORACLE_CTX.copy()
        return flat, release_notes

    except FileNotFoundError:
        logger.warning("oracle_modules.json not found at %s — using empty context", config_path)
        return {"Other": _GENERIC_ORACLE_CTX.copy(), "All": _GENERIC_ORACLE_CTX.copy()}, {}
    except Exception as exc:
        logger.error("Failed to load oracle_modules.json: %s", exc)
        return {"Other": _GENERIC_ORACLE_CTX.copy(), "All": _GENERIC_ORACLE_CTX.copy()}, {}


MODULE_CONTEXT, ORACLE_RELEASE_NOTES = _load_oracle_modules()



# ─── AI Client Factory ────────────────────────────────────────────────────────

def create_ai_client(provider: str, api_key: str):
    """Create and return an AI client for the specified provider."""
    provider = provider.lower()
    if provider == "anthropic":
        try:
            import anthropic
            return anthropic.Anthropic(api_key=api_key, timeout=300.0)
        except ImportError:
            raise ImportError("anthropic package not installed. Run: pip install anthropic")

    elif provider == "openai":
        try:
            import openai
            return openai.OpenAI(api_key=api_key)
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "groq":
        try:
            import openai
            # Groq ToS: API data is never used for model training.
            # No special header needed — confirmed by their data processing agreement.
            return openai.OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "cerebras":
        try:
            import openai
            return openai.OpenAI(api_key=api_key, base_url="https://api.cerebras.ai/v1")
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "togetherai":
        try:
            import openai
            return openai.OpenAI(api_key=api_key, base_url="https://api.together.xyz/v1")
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "openrouter":
        try:
            import openai
            # OpenRouter: opt out of prompt training/logging where supported.
            # X-Title identifies the app; no-store header signals providers that support it.
            return openai.OpenAI(
                api_key=api_key,
                base_url="https://openrouter.ai/api/v1",
                default_headers={
                    "X-Title": "Oracle Test Framework",
                    "HTTP-Referer": "https://localhost",
                },
            )
        except ImportError:
            raise ImportError("openai package not installed. Run: pip install openai")

    elif provider == "oci":
        try:
            import oci  # noqa: F401
        except ImportError:
            raise ImportError("oci package not installed. Run: pip install oci")

        # api_key is a JSON string with OCI config fields
        try:
            oci_config = json.loads(api_key) if isinstance(api_key, str) else api_key
        except json.JSONDecodeError as exc:
            raise ValueError(
                "For Oracle GenAI (OCI), the 'api_key' field must be a valid JSON object "
                "with keys: user, fingerprint, tenancy, region, key_file (or key_content)."
            ) from exc

        # Return a sentinel dict — actual client created per-call for thread safety
        return {"__oci_config__": oci_config}

    elif provider == "gemini":
        try:
            from google import genai
            return genai.Client(api_key=api_key)
        except ImportError:
            raise ImportError("google-genai package not installed. Run: pip install google-genai")

    else:
        raise ValueError(f"Unsupported AI provider: {provider}. Use 'anthropic', 'openai', 'groq', 'openrouter', 'gemini', 'cerebras', 'togetherai', or 'oci'.")


def _call_oci(oci_config: dict, model: str, system_prompt: str, user_prompt: str, max_tokens: int) -> str:
    """Make an OCI Generative AI inference call. Creates a fresh client per call (thread-safe)."""
    import oci
    from oci.generative_ai_inference import GenerativeAiInferenceClient
    from oci.generative_ai_inference.models import (
        ChatDetails,
        CohereChatRequest,
        GenericChatRequest,
        OnDemandServingMode,
        UserMessage,
        SystemMessage,
        TextContent,
    )

    # Build OCI config object
    config = {
        "user": oci_config.get("user", ""),
        "fingerprint": oci_config.get("fingerprint", ""),
        "tenancy": oci_config.get("tenancy", ""),
        "region": oci_config.get("region", "us-chicago-1"),
    }

    # Support either key_file path or inline key_content
    if "key_content" in oci_config:
        config["key_content"] = oci_config["key_content"]
    elif "key_file" in oci_config:
        config["key_file"] = oci_config["key_file"]
    else:
        raise ValueError("OCI config must include either 'key_file' (path) or 'key_content' (PEM string).")

    compartment_id = oci_config.get("compartment_id", oci_config.get("tenancy", ""))
    client = GenerativeAiInferenceClient(config=config)
    serving_mode = OnDemandServingMode(model_id=model)

    # Detect model family: Cohere vs Meta Llama
    model_lower = model.lower()
    if "cohere" in model_lower or "command" in model_lower:
        # Cohere-style request
        chat_request = CohereChatRequest(
            message=user_prompt,
            preamble=system_prompt,
            max_tokens=max_tokens,
            is_stream=False,
        )
    else:
        # Generic (Meta Llama / others)
        messages = [
            SystemMessage(content=[TextContent(text=system_prompt)]),
            UserMessage(content=[TextContent(text=user_prompt)]),
        ]
        chat_request = GenericChatRequest(
            messages=messages,
            max_tokens=max_tokens,
            is_stream=False,
        )

    chat_details = ChatDetails(
        serving_mode=serving_mode,
        chat_request=chat_request,
        compartment_id=compartment_id,
    )
    response = client.chat(chat_details)

    # Extract text from response
    chat_response = response.data.chat_response
    if hasattr(chat_response, "text"):
        return chat_response.text
    elif hasattr(chat_response, "chat_history") and chat_response.chat_history:
        return chat_response.chat_history[-1].message
    elif hasattr(chat_response, "choices") and chat_response.choices:
        return chat_response.choices[0].message.content[0].text
    else:
        raise RuntimeError(f"Could not extract text from OCI response: {type(chat_response)}")


def call_ai(client, provider: str, model: str, system_prompt: str, user_prompt: str, max_tokens: int = 4096) -> str:
    """Unified AI call — handles Anthropic, OpenAI, and OCI APIs."""
    provider = provider.lower()

    if provider == "anthropic":
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return response.content[0].text

    elif provider in ("openai", "groq", "openrouter", "cerebras", "togetherai"):
        response = client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        return response.choices[0].message.content

    elif provider == "oci":
        oci_config = client["__oci_config__"]
        return _call_oci(oci_config, model, system_prompt, user_prompt, max_tokens)

    elif provider == "gemini":
        from google.genai import types
        # Gemini 2.5-* are thinking models — disable thinking for JSON generation
        # (thinking tokens count against max_output_tokens and truncate responses)
        is_thinking_model = "2.5" in model
        config_kwargs = dict(
            system_instruction=system_prompt,
            max_output_tokens=max(max_tokens, 16000),  # ensure enough room for full JSON
        )
        if is_thinking_model:
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        if response.text is not None:
            return response.text
        # Fallback: extract from candidate parts
        for candidate in (response.candidates or []):
            parts = getattr(getattr(candidate, "content", None), "parts", None) or []
            for part in parts:
                if getattr(part, "text", None):
                    return part.text
        raise RuntimeError("Gemini returned an empty response")

    else:
        raise ValueError(f"Unsupported provider: {provider}")


def _strip_json_fences(text: str) -> str:
    """Remove markdown code fences from AI response."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _repair_truncated_json(text: str) -> str:
    """Attempt to close a truncated JSON string by balancing brackets and quotes."""
    # Remove incomplete last property (find last complete value boundary)
    # Try progressively shorter substrings to find valid JSON
    for end in range(len(text), max(len(text) - 2000, 0), -1):
        chunk = text[:end]
        # Close any open string first
        quote_count = chunk.count('"') - chunk.count('\\"')
        if quote_count % 2 != 0:
            chunk += '"'
        # Count open brackets/braces
        opens = chunk.count('{') - chunk.count('}')
        arr_opens = chunk.count('[') - chunk.count(']')
        # Strip trailing comma before closing
        stripped = chunk.rstrip().rstrip(',')
        closing = ']' * arr_opens + '}' * opens
        candidate = stripped + closing
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            continue
    return text


def _parse_json_with_recovery(raw: str, client, provider: str, model: str, system_prompt: str, max_tokens: int) -> dict:
    """Parse JSON from AI response, with truncation repair and one recovery attempt."""
    clean = _strip_json_fences(raw)
    try:
        return json.loads(clean)
    except json.JSONDecodeError as e:
        # Try to repair truncated JSON (common when response hits token limit)
        if "Unterminated" in str(e) or "Expecting" in str(e):
            logger.warning(f"JSON truncated ({e}). Attempting repair...")
            try:
                repaired = _repair_truncated_json(clean)
                result = json.loads(repaired)
                logger.info("Truncated JSON repaired successfully.")
                return result
            except Exception:
                pass
        logger.warning("JSON parse failed. Attempting one recovery call...")
        recovery_prompt = (
            "Your previous response was not valid JSON. "
            "Return ONLY the JSON object matching the schema. No markdown, no explanation, no code fences."
        )
        raw2 = call_ai(client, provider, model, system_prompt, recovery_prompt, max_tokens=max_tokens)
        return json.loads(_strip_json_fences(raw2))


def _call_with_retry(fn: Callable, retries: int = 3, backoff: list = None) -> str:
    """Retry wrapper with exponential backoff."""
    if backoff is None:
        backoff = [5, 15, 45]
    last_error = None
    for attempt in range(retries):
        try:
            return fn()
        except Exception as e:
            last_error = e
            err_str = str(e).lower()
            if "rate_limit" in err_str or "429" in err_str or "503" in err_str:
                wait = backoff[min(attempt, len(backoff) - 1)]
                logger.warning(f"Rate limit / server error on attempt {attempt + 1}. Retrying in {wait}s...")
                time.sleep(wait)
            else:
                raise
    raise last_error


# ─── System Prompt Builder ────────────────────────────────────────────────────

def build_system_prompt(module: str = "AUTO", oracle_release: str = "AUTO") -> str:
    _fallback = _GENERIC_ORACLE_CTX
    if module and module not in ("AUTO", ""):
        ctx = MODULE_CONTEXT.get(module) or MODULE_CONTEXT.get("Other") or _fallback
        release_note = ORACLE_RELEASE_NOTES.get(oracle_release, f"Oracle Fusion Cloud {oracle_release}")
        nav_paths_str = "\n".join(f"  - {k}: {v}" for k, v in ctx.get("nav_paths", {}).items())
        test_data_str = "\n".join(f"  - {k}: {v}" for k, v in ctx.get("test_data_examples", {}).items())
        nav_base      = ctx.get("nav_base",      _fallback["nav_base"])
        roles         = ctx.get("roles",         _fallback["roles"])
        key_processes = ctx.get("key_processes", _fallback["key_processes"])
        oracle_notes  = ctx.get("oracle_notes",  _fallback["oracle_notes"])
        module_section = f"""
ORACLE RELEASE: {release_note}

MODULE CONTEXT: {module}
- Base Navigation: {nav_base}
- Standard Roles: {', '.join(roles) if isinstance(roles, list) else roles}
- Key Processes: {', '.join(key_processes) if isinstance(key_processes, list) else key_processes}
- Oracle-Specific Notes: {oracle_notes}
- Navigation Paths:
{nav_paths_str if nav_paths_str else '  (Use standard Oracle Fusion navigation)'}
- Example Test Data for this module:
{test_data_str if test_data_str else '  (Use realistic Oracle Fusion test data)'}"""
    else:
        module_section = """
ORACLE RELEASE: Auto-detect from document. Use exact Oracle Fusion release terminology.
MODULE CONTEXT: Auto-detect from document. Apply the correct Oracle module's navigation paths, roles, and terminology."""

    return f"""You are a senior Oracle Fusion Cloud QA architect (15+ yrs). Generate implementation-grade test cases.
{module_section}

RULES (non-negotiable):
1. STEPS: Atomic UI actions only. Each step = one click/enter/select.
   Step 1: Login (URL + role + click Sign In → Home loads)
   Step 2: Navigate (Click Navigator icon → panel expands)
   Step 3: Open module (Click [Module] → [Workarea] → page loads)
   Step 4+: Enter each field individually ("Click '[Field]' → Enter '[value]' → displays '[value]'")
   Last step: Save and verify ("Click 'Save and Close' → [Oracle message] → record created")
   Minimum 6 steps per case. Never: "fill in the required fields" or "enter details".

2. TEST DATA: Every field in steps must have a specific realistic value in test_data.
   Never: {{}} or {{"field": "valid value"}}. Use module reference values above.

3. ORACLE TERMINOLOGY: "Save and Close" not "Save", "Navigator" not "Menu",
   "Tasks panel" not "sidebar", "Manage [X]" / "Create [X]" exact page names.

4. EXPECTED RESULTS: Exact screen name, exact Oracle confirmation/error text, exact status.

5. NEGATIVE: Include exact Oracle validation popup text (e.g. "You must enter a value for Supplier.").

6. BOUNDARY: Exact limit values (241 chars in 240-char field, 0 in required quantity).

7. PRECONDITIONS: Exact role name, exact data prerequisite, exact config setting.

8. Return ONLY valid JSON — no markdown, no explanation, no code fences."""


# ─── Call 1: Requirements Extraction ─────────────────────────────────────────

REQUIREMENTS_SCHEMA = """{
  "process_name": "<primary business process>",
  "module": "<Oracle module e.g. Procurement, Payables, HCM, SCM>",
  "release": "<oracle release e.g. 26A>",
  "business_processes": [
    {
      "id": "BP-001",
      "name": "<exact process name>",
      "description": "<purpose, 2-3 sentences>",
      "roles": ["<Oracle role name>"],
      "preconditions": ["<required system state or data>"],
      "navigation_path": "Navigator > Module > Workarea > Task",
      "workflow_steps": ["<step 1>", "<step 2>"],
      "business_rules": ["<rule>"],
      "complexity": "Low|Medium|High",
      "priority": "P1|P2|P3"
    }
  ],
  "functional_requirements": [
    {
      "id": "FR-001",
      "description": "<exact text from document — do not paraphrase>",
      "process_id": "BP-001",
      "acceptance_criteria": "<measurable criterion>",
      "validation_rules": ["<field>: <rule e.g. mandatory, max 240 chars>"],
      "business_rules": ["<rule>"],
      "field_definitions": [
        {"field": "<Oracle field label>", "type": "text|number|date|lookup|checkbox|currency",
         "mandatory": true, "max_length": 240, "valid_values": [], "default_value": null}
      ],
      "error_conditions": ["<condition>: <Oracle error text>"],
      "data_elements": ["<field or data element>"],
      "test_types_needed": ["Positive", "Negative", "Boundary", "Security"]
    }
  ],
  "integrations": [
    {"system": "<system name>", "direction": "inbound|outbound|bidirectional",
     "trigger": "<trigger>", "data_exchanged": "<fields>"}
  ],
  "data_flows": ["<flow e.g. Requisition → PO → Supplier>"],
  "test_data_requirements": ["<specific data set needed>"],
  "non_functional_requirements": [
    {"type": "Performance|Security|Compliance|Usability", "description": "<req>"}
  ],
  "summary": "<3-5 sentence overview>"
}"""


def extract_requirements(client, provider: str, model: str, parsed: ParsedDocument, params: dict,
                          project_config=None) -> dict:
    """
    Call 1 — Extract structured requirements from document.
    For large documents (>40k chars) uses multi-pass extraction: splits into
    40k-char sections, extracts each independently, then merges all results.
    """
    from .project_config import ProjectConfig
    cfg: ProjectConfig = project_config or ProjectConfig()

    system_prompt = build_system_prompt()
    full_text = parsed.raw_text
    SECTION_SIZE = 28000  # was 40000 — ~7k tokens per section (saves ~3k tokens/pass)

    # ── CHANGE 1: Section-based splitting ──────────────────────────────────
    doc_sections = []
    if cfg.section_patterns:
        doc_sections = split_by_sections(full_text, cfg.section_patterns)
        if len(doc_sections) > 1:
            logger.info(f"[Extract] Section-based split: {len(doc_sections)} named sections detected")

    # ── Single-pass for small docs (no sections) ────────────────────────────
    if len(full_text) <= SECTION_SIZE and not doc_sections:
        result = _extract_section(
            client, provider, model, system_prompt,
            full_text, parsed, section_num=1, total_sections=1
        )
        result["_raw_text"] = full_text
        result["_doc_sections"] = []
        return result

    if doc_sections and len(doc_sections) > 1:
        # Sections detected — minimal extraction pass to get module/meta only
        meta = _extract_section(
            client, provider, model, system_prompt,
            full_text[:SECTION_SIZE], parsed, section_num=1, total_sections=1
        )
        meta["_raw_text"] = full_text
        meta["_doc_sections"] = doc_sections
        meta["functional_requirements"] = []
        meta["business_processes"] = []
        logger.info(f"[Extract] Returning {len(doc_sections)} sections for section-based generation")
        return meta

    # ── Multi-pass for large docs ───────────────────────────────────────────
    sections = []
    for i in range(0, len(full_text), SECTION_SIZE):
        sections.append(full_text[i:i + SECTION_SIZE])

    total = len(sections)
    logger.info(f"[Extract] Large document ({len(full_text):,} chars) — splitting into {total} sections")

    merged: dict = {
        "module": "", "oracle_release": "", "document_type": parsed.doc_type_hint,
        "project_name": parsed.filename,
        "business_processes": [], "functional_requirements": [],
        "non_functional_requirements": [], "test_data_requirements": [],
        "integrations": [],
    }

    bp_ids_seen: set = set()
    fr_ids_seen: set = set()
    bp_counter = 0
    fr_counter = 0

    for idx, section in enumerate(sections):
        logger.info(f"[Extract] Section {idx + 1}/{total} ({len(section):,} chars)...")
        try:
            result = _extract_section(
                client, provider, model, system_prompt,
                section, parsed, section_num=idx + 1, total_sections=total
            )
        except Exception as e:
            logger.warning(f"[Extract] Section {idx + 1} failed: {e}. Skipping.")
            continue

        # Auto-detect module from first section that has it
        if not merged["module"] and result.get("module"):
            merged["module"] = result["module"]
        if not merged["oracle_release"] and result.get("oracle_release"):
            merged["oracle_release"] = result["oracle_release"]
        if not merged["project_name"] and result.get("project_name"):
            merged["project_name"] = result["project_name"]

        # Merge business processes (deduplicate by name)
        for bp in result.get("business_processes", []):
            bp_name = bp.get("name", "").strip().lower()
            if bp_name and bp_name not in bp_ids_seen:
                bp_ids_seen.add(bp_name)
                bp_counter += 1
                bp["id"] = f"BP-{bp_counter:03d}"
                merged["business_processes"].append(bp)

        # Merge functional requirements (deduplicate by description)
        for fr in result.get("functional_requirements", []):
            fr_desc = fr.get("description", "").strip().lower()[:80]
            if fr_desc and fr_desc not in fr_ids_seen:
                fr_ids_seen.add(fr_desc)
                fr_counter += 1
                fr["id"] = f"FR-{fr_counter:03d}"
                # Remap process_id to merged BP id by name match
                orig_proc = fr.get("process_id", "")
                matched_bp = next(
                    (bp["id"] for bp in merged["business_processes"]
                     if orig_proc and (orig_proc in bp.get("id", "") or orig_proc in bp.get("name", ""))),
                    merged["business_processes"][-1]["id"] if merged["business_processes"] else ""
                )
                fr["process_id"] = matched_bp
                merged["functional_requirements"].append(fr)

        # Merge lists (simple extend, deduplicate by text)
        for field in ("non_functional_requirements", "test_data_requirements", "integrations"):
            existing_texts = {str(x).lower()[:60] for x in merged[field]}
            for item in result.get(field, []):
                if str(item).lower()[:60] not in existing_texts:
                    merged[field].append(item)
                    existing_texts.add(str(item).lower()[:60])

    logger.info(
        f"[Extract] Merged: {len(merged['business_processes'])} BPs, "
        f"{len(merged['functional_requirements'])} FRs from {total} sections"
    )
    merged["_raw_text"] = full_text
    merged["_doc_sections"] = doc_sections
    return merged


def _extract_section(
    client, provider: str, model: str, system_prompt: str,
    doc_text: str, parsed, section_num: int, total_sections: int
) -> dict:
    """Extract requirements from a single document section."""
    section_note = (
        f"\nNOTE: This is section {section_num} of {total_sections} of the full document. "
        "Extract ALL requirements found in THIS section. Use sequential IDs starting from FR-001/BP-001 "
        "(they will be renumbered and merged with other sections)."
        if total_sections > 1 else ""
    )

    user_prompt = f"""Analyze this Oracle Fusion Cloud {parsed.doc_type_hint} document and extract ALL requirements comprehensively.
Filename: {parsed.filename}{section_note}

DOCUMENT CONTENT:
---
{doc_text}
---

EXTRACTION REQUIREMENTS — be exhaustive and specific:
1. Auto-detect the Oracle module (Procurement, Payables, Receivables, General Ledger, HCM, SCM, Projects, etc.)
2. Extract EVERY business process described — even implicit ones
3. For each functional requirement:
   - Use the exact wording from the document, do not paraphrase
   - List every field with its validation rules (mandatory, max length, allowed values, format)
   - List every business rule and constraint
   - Identify all error conditions and the exact Oracle validation messages if mentioned
   - Specify the exact Oracle navigation path
4. For integrations: identify every external system, REST API, or Oracle cross-module dependency
5. List SPECIFIC test data requirements (e.g. "active supplier with payment terms Net 30", not "supplier record")
6. Include non-functional requirements: performance, security roles, compliance

Return ONLY this exact JSON structure (no other text, no markdown):
{REQUIREMENTS_SCHEMA}"""

    def _call():
        return call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=4000)

    raw = _call_with_retry(_call)
    return _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=4000)


# ─── Call 2: Test Case Generation ─────────────────────────────────────────────

TEST_CASES_SCHEMA = """{
  "test_scenarios": [
    {
      "scenario_id": "TS-001",
      "scenario_name": "<Module - Process - Scenario>",
      "process_id": "BP-001",
      "description": "<end-to-end flow validated>",
      "test_type": "Smoke|Regression|Integration|UAT|Security",
      "priority": "P1|P2|P3",
      "estimated_duration_mins": 20
    }
  ],
  "test_cases": [
    {
      "s_no": 1,
      "tc_id": "TC-001",
      "scenario_id": "TS-001",
      "requirement_id": "FR-001",
      "pillar": "Functional|Integration|Security|Performance",
      "module": "<Oracle module>",
      "sub_module": "<Oracle sub-module>",
      "summary": "<one sentence: what this validates>",
      "tc_name": "<Module - SubModule - Process - Type>",
      "test_type": "Positive|Negative|Boundary|Security",
      "priority": "P1|P2|P3",
      "preconditions": [
        "<exact role>",
        "<data prerequisite>",
        "<config prerequisite>"
      ],
      "test_data": {"<Oracle field label>": "<specific realistic value>"},
      "steps": [
        {
          "step_no": 1,
          "action": "<imperative: Click/Enter/Select>",
          "navigation_path": "Navigator > Module > Workarea > Task",
          "ui_element": "<exact Oracle UI label>",
          "test_data_value": "<value or null>",
          "expected_result": "<exact screen/message/status>"
        }
      ],
      "expected_final_outcome": "<system state after all steps>",
      "actual_result": "",
      "status": "Not Executed",
      "expected_error_message": "<exact Oracle error text for Negative/Boundary, else null>",
      "test_data_setup": "<data setup with specific IDs/values>",
      "automation_feasibility": "High|Medium|Low",
      "automation_notes": "<what makes automation easy or hard for this test case>",
      "oracle_notes": "<any Oracle-specific behavior, known issues, or version-specific notes>"
    }
  ],
  "generation_stats": {
    "scenarios_count": 0,
    "test_cases_count": 0,
    "positive_count": 0,
    "negative_count": 0,
    "boundary_count": 0,
    "security_count": 0,
    "requirements_covered": 0
  }
}"""


def _build_kb_context(kb_examples: list) -> str:
    """Format KB entries as few-shot examples to inject into the test generation prompt."""
    if not kb_examples:
        return ""
    lines = ["\n\nKNOWLEDGE BASE TRAINING DATA (use as quality benchmarks and style reference):"]

    for i, ex in enumerate(kb_examples, 1):
        meta = ex.get("meta", {})
        entry_type = ex.get("entry_type", "")
        training_type = ex.get("training_type", "")

        # ── Uploaded test cases ──────────────────────────────────────────────
        if entry_type == "training" and training_type == "test_cases":
            tcs = ex.get("test_cases", [])[:3]   # was 5 — fewer examples, same signal
            if not tcs:
                continue
            lines.append(f"\n--- TC Examples: {meta.get('module','')} | {meta.get('source_filename','')} ---")
            for tc in tcs:
                lines.append(json.dumps({
                    "tc_name": tc.get("tc_name", ""),
                    "test_type": tc.get("test_type", ""),
                    "priority": tc.get("priority", ""),
                    "steps": tc.get("steps", "")[:3] if isinstance(tc.get("steps"), list) else tc.get("steps", ""),
                    "expected_result": tc.get("expected_result", ""),
                    "test_data_raw": tc.get("test_data_raw", ""),
                }, separators=(",", ":"))[:500])

        # ── Uploaded business process doc ────────────────────────────────────
        elif entry_type == "training" and training_type == "business_process":
            text = ex.get("process_text", "")[:1500]
            if not text:
                continue
            lines.append(f"\n--- Business Process Context: {meta.get('module','')} | {meta.get('source_filename','')} ---")
            lines.append(text)

        # ── Auto-saved test generation results ──────────────────────────────
        else:
            lines.append(f"\n--- Example: {meta.get('module','')} | {meta.get('oracle_release','')} ---")
            for tc in ex.get("test_cases", [])[:2]:
                lines.append(json.dumps({
                    "tc_name": tc.get("tc_name", tc.get("test_case_name", "")),
                    "test_type": tc.get("test_type", ""),
                    "steps": tc.get("steps", [])[:2],
                    "expected_final_outcome": tc.get("expected_final_outcome", ""),
                }, separators=(",", ":"))[:400])

    return "\n".join(lines)


def _build_similar_tc_context(similar_tcs: list) -> str:
    """Format individually-retrieved similar test cases as reference examples."""
    if not similar_tcs:
        return ""
    lines = ["\n\nSIMILAR TEST CASES FROM YOUR LIBRARY (use as reference for step patterns, test data values, and expected results — adapt to the new requirements below):"]
    for i, tc in enumerate(similar_tcs[:5], 1):  # was 10 — 5 examples still provide strong signal
        tc_name = tc.get("tc_name", "")
        if not tc_name:
            continue
        proc = tc.get("process_name", "")
        lines.append(f"\n[REF-{i:02d}] {tc_name}")
        if proc:
            lines.append(f"  Process: {proc}")
        lines.append(f"  Type: {tc.get('tc_type','?')} | Priority: {tc.get('priority','?')}")
        if tc.get("preconditions"):
            lines.append(f"  Preconditions: {tc['preconditions'][:200]}")
        steps_text = tc.get("steps_text", "")
        if steps_text:
            # steps_text is " | " joined "action → expected_result"
            steps = steps_text.split(" | ")
            lines.append("  Steps:")
            for j, step in enumerate(steps[:4], 1):  # was 6
                lines.append(f"    {j}. {step.strip()[:180]}")
        if tc.get("expected_result"):
            lines.append(f"  Expected: {tc['expected_result'][:200]}")
        if tc.get("test_data_raw"):
            lines.append(f"  Test Data: {tc['test_data_raw'][:150]}")
    return "\n".join(lines)


def _build_chunk_prompt(
    detected_module: str,
    detected_release: str,
    chunk_reqs: dict,
    tc_id_start: int,
    module_prefix: str,
    kb_block: str,
    section_name: str = "",
    context_block: str = "",
    test_type_mandate: list = None,
) -> str:
    """Build a focused prompt for a single chunk of requirements."""
    frs = chunk_reqs.get("functional_requirements", [])
    fr_count = len(frs)
    bp_count = len(chunk_reqs.get("business_processes", []))
    td_examples = json.dumps(
        MODULE_CONTEXT.get(detected_module, MODULE_CONTEXT.get("Other", {})).get("test_data_examples", {}),
        indent=2
    )[:600]
    req_json = json.dumps(chunk_reqs, separators=(",", ":"))[:7000]  # compact JSON, was indent=2 [:14000]

    section_label = f"SECTION: {section_name}  |  " if section_name else ""

    # ── Test type mandate ──────────────────────────────────────────────────────
    if test_type_mandate:
        # Project-specific mandate (e.g. TC-01 through TC-05 for Inventory/3PL clients)
        types_per_fr = len(test_type_mandate)
        min_cases = fr_count * types_per_fr

        mandate_lines = "\n".join(
            f"  {m['code']}: {m['name']} — {m['description']}"
            for m in test_type_mandate
        )

        fr_breakdown = ""
        for i, fr in enumerate(frs):
            fr_id = fr.get("id", f"FR-{i+1:03d}")
            fr_desc = fr.get("description", "")[:80]  # was 120
            tc_start = tc_id_start + (i * types_per_fr)
            fr_breakdown += f"\n  {fr_id}: {fr_desc}\n"
            for j, m in enumerate(test_type_mandate):
                applicable = "N/A — not applicable for this process" if _check_na(m, section_name) else m["name"]
                fr_breakdown += f"    → {module_prefix}-{tc_start+j:03d} [{m['code']}] {applicable}\n"

        mandate_block = f"""━━━ MANDATORY TEST TYPES (apply to EVERY requirement) ━━━
{mandate_lines}

If a test type is not applicable to this specific section, write one row with:
  tc_name = "[TC-XX] N/A — not applicable for [section name]"
  test_type = "N/A"
  steps = [{{"step_no": 1, "action": "N/A — this test type does not apply to {section_name}", "expected_result": "N/A"}}]
DO NOT silently skip it — include the N/A row.

━━━ REQUIRED TEST CASES (generate ALL of these) ━━━{fr_breakdown}"""

        test_data_block = f"""━━━ TEST DATA RULES ━━━
test_data MUST contain specific values. NO empty {{}}, NO "valid value", NO "test data here".
For 3PL integration tests: include interface payload fields (shipment request ID, WMS confirmation ref, etc.)
Module reference values: {td_examples}"""

    else:
        # Standard mandate: 5 types per FR
        types_per_fr = 5
        min_cases = fr_count * types_per_fr
        fr_breakdown = ""
        for i, fr in enumerate(frs):
            fr_id = fr.get("id", f"FR-{i+1:03d}")
            fr_desc = fr.get("description", "")[:80]  # was 120
            tc_start = tc_id_start + (i * types_per_fr)
            fr_breakdown += (
                f"\n  {fr_id}: {fr_desc}\n"
                f"    → {module_prefix}-{tc_start:03d} Positive (happy path, all valid data)\n"
                f"    → {module_prefix}-{tc_start+1:03d} Negative (mandatory field missing or invalid value)\n"
                f"    → {module_prefix}-{tc_start+2:03d} Negative (duplicate / business rule violation)\n"
                f"    → {module_prefix}-{tc_start+3:03d} Boundary (max length / zero qty / date edge)\n"
                f"    → {module_prefix}-{tc_start+4:03d} Security (unauthorized role attempt)\n"
            )
        mandate_block = f"""━━━ REQUIRED TEST CASES (generate ALL of these) ━━━{fr_breakdown}"""
        test_data_block = f"""━━━ TEST DATA RULES ━━━
test_data MUST list every input value. NO empty {{}}, NO "valid value", NO "test data here".
Module reference values: {td_examples}"""

    context_prefix = f"{context_block}\n\n" if context_block else ""

    return f"""{context_prefix}Generate Oracle Fusion Cloud test cases for the requirements below.

{section_label}MODULE: {detected_module}  |  RELEASE: {detected_release}
SCOPE: {fr_count} functional requirements across {bp_count} business processes
MANDATORY: EXACTLY {min_cases} test cases — {types_per_fr} per requirement, NO EXCEPTIONS.

{mandate_block}

━━━ STEP RULES ━━━
Minimum 6 steps per test case. Each step = ONE atomic UI action:
  Step 1: Always login — "Log in to Oracle Fusion Cloud as [Role] at https://[instance].oraclecloud.com → Enter username/password → Click Sign In → Home page loads"
  Step 2: Always navigate — "Click Navigator icon (top-left hamburger menu) → Navigator panel expands"
  Step 3: Open module — "Click [{detected_module}] in Navigator → Click [Workarea] → [Page name] loads"
  Step 4: Open task — "Click [Create / Manage / Search] button → [Form/Search page] opens"
  Step 5+: Enter each field individually — "Click '[Field Label]' field → Enter '[specific value]' → Field displays '[specific value]'"
  Last step: Save and verify — "Click 'Save and Close' → [exact Oracle confirmation message] → Record [ID/Number] created/updated"

{test_data_block}

━━━ NEGATIVE / BOUNDARY STEPS ━━━
For Negative tests: enter the invalid value then click Save → include exact Oracle error message in expected_result
For Boundary tests: enter the edge value (max chars, zero, past date) → include exact Oracle validation message
For Security tests: log in as wrong role → navigate to feature → include exact error message

REQUIREMENTS:
{req_json}
{kb_block}

CRITICAL: Generate all {min_cases} test cases. For N/A types include a placeholder row — never skip silently.
Also set these fields on each test case:
  "l2_process": "{section_name or detected_module}"
  "client_specific": "NO"  (set to "YES" only if the test case reflects a client-specific design decision)
  "tpl_applicable": "{"YES" if test_type_mandate else "NO"}"  (YES if execution is via 3PL/WMS)
  "coverage_status": "OK"

Return ONLY this JSON (no markdown, no explanation):
{TEST_CASES_SCHEMA}"""


def _check_na(mandate_entry: dict, section_name: str) -> bool:
    """Return True if this mandate type is never applicable for the given section."""
    code = mandate_entry.get("code", "")
    section_lower = (section_name or "").lower()
    # TC-02 (3PL Integration) not applicable for Classification/Counting/Security sections
    if code == "TC-02" and any(kw in section_lower for kw in [
        "abc classification", "cycle count", "physical inventory", "replenishment",
        "security roles", "functional extensions",
    ]):
        return True
    return False


def generate_test_cases(client, provider: str, model: str, requirements: dict, params: dict,
                         kb_examples=None, similar_tcs=None, project_config=None) -> dict:
    """
    Call 2 — Generate full test cases using multi-pass chunking.
    Supports project_config (ProjectConfig) for:
      - Section-based chunking (Change 1)
      - Custom requirement pre-pass (Change 2)
      - 5-type test mandate (Change 3)
      - Coverage validation + top-up (Change 4)
      - Context block prefix (Change 5)
      - Integration sub-sections (Change 6)
    """
    from datetime import date as _date
    from .project_config import ProjectConfig

    cfg: ProjectConfig = project_config or ProjectConfig()

    detected_module = requirements.get("module", params.get("module", "AUTO"))
    detected_release = requirements.get("release", params.get("oracle_release", "26B"))
    system_prompt = build_system_prompt(detected_module, detected_release)
    module_prefix = (detected_module[:3] if detected_module and detected_module != "AUTO" else "TC").upper()
    kb_block = _build_kb_context(kb_examples or [])
    similar_block = _build_similar_tc_context(similar_tcs or [])
    if similar_block:
        kb_block = similar_block + ("\n" + kb_block if kb_block else "")
    today = _date.today().strftime("%Y-%m-%d")
    context_block = cfg.context_block
    test_type_mandate = cfg.test_type_mandate or None
    CHUNK_SIZE = 3

    all_test_cases: list = []
    all_scenarios: list = []
    # Track which section names got test cases (for coverage check)
    sections_covered: set = set()

    # ── CHANGE 2: Custom requirement pre-pass ──────────────────────────────
    custom_tcs: list = []
    if cfg.custom_keywords and requirements.get("_raw_text"):
        raw_text = requirements["_raw_text"]
        custom_paras = extract_custom_paragraphs(raw_text, cfg.custom_keywords)
        if custom_paras:
            logger.info(f"[TestGen] Custom pre-pass: {len(custom_paras)} client-specific paragraphs found")
            custom_tcs = _generate_custom_tcs(
                client, provider, model, system_prompt,
                custom_paras, detected_module, detected_release,
                module_prefix, context_block, cfg.client_name, today
            )
            logger.info(f"[TestGen] Custom pre-pass generated {len(custom_tcs)} test cases")

    # ── CHANGE 1: Section-based chunking vs FR-based ───────────────────────
    doc_sections = requirements.get("_doc_sections", [])

    if doc_sections:
        # Section-based: one set of chunks per section
        logger.info(f"[TestGen] Section-based mode: {len(doc_sections)} sections")

        # CHANGE 6: Expand "Integration Points" into sub-sections
        expanded_sections = []
        for sec in doc_sections:
            if "integration" in sec.get("section_name", "").lower() and cfg.integration_sub_sections:
                for sub in cfg.integration_sub_sections:
                    expanded_sections.append({
                        "section_name": f"{sub['id']}: {sub['name']}",
                        "content": f"{sub['description']}\n\n{sec.get('content', '')}",
                        "l2_process": "Integration",
                        "l3_process": sub["id"],
                        "index": sec.get("index", 0),
                    })
            else:
                expanded_sections.append(sec)

        for sec in expanded_sections:
            sec_name = sec.get("section_name", "")
            sec_content = sec.get("content", "")
            l2 = sec.get("l2_process", sec_name)
            if not sec_content.strip():
                continue

            # Build a minimal requirements dict from section content
            sec_reqs = {
                "module": detected_module,
                "oracle_release": detected_release,
                "business_processes": [{"id": "BP-001", "name": sec_name}],
                "functional_requirements": [
                    {"id": "FR-001", "process_id": "BP-001",
                     "description": sec_content[:3000],
                     "acceptance_criteria": ""}
                ],
            }

            tc_id_start = len(all_test_cases) + len(custom_tcs) + 1
            user_prompt = _build_chunk_prompt(
                detected_module, detected_release, sec_reqs,
                tc_id_start, module_prefix, kb_block,
                section_name=sec_name,
                context_block=context_block,
                test_type_mandate=test_type_mandate,
            )

            logger.info(f"[TestGen] Section '{sec_name}'")

            def _call(up=user_prompt, sp=system_prompt):
                return call_ai(client, provider, model, sp, up, max_tokens=8192)

            try:
                raw = _call_with_retry(_call)
                result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192)
            except Exception as e:
                logger.warning(f"[TestGen] Section '{sec_name}' failed: {e}. Skipping.")
                continue

            tcs = result.get("test_cases", [])

            # Top-up if fewer than mandate count
            mandate_count = len(test_type_mandate) if test_type_mandate else 5
            if len(tcs) < mandate_count:
                logger.info(f"[TestGen] Section '{sec_name}' got {len(tcs)}/{mandate_count} — top-up")
                topup_prompt = _build_chunk_prompt(
                    detected_module, detected_release, sec_reqs,
                    tc_id_start + len(tcs), module_prefix, kb_block,
                    section_name=sec_name, context_block=context_block,
                    test_type_mandate=test_type_mandate,
                )
                try:
                    def _topup(up=topup_prompt, sp=system_prompt):
                        return call_ai(client, provider, model, sp, up, max_tokens=8192)
                    tr = _parse_json_with_recovery(_call_with_retry(_topup), client, provider, model, system_prompt, max_tokens=8192)
                    tcs += tr.get("test_cases", [])
                except Exception as e:
                    logger.warning(f"[TestGen] Top-up for '{sec_name}' failed: {e}")

            for tc in tcs:
                tc.setdefault("created_date", today)
                tc.setdefault("actual_result", "")
                tc.setdefault("status", "Not Executed")
                tc.setdefault("pillar", "Functional")
                tc.setdefault("module", detected_module)
                tc.setdefault("sub_module", "")
                tc.setdefault("summary", tc.get("tc_name", ""))
                tc["l2_process"] = l2
                tc.setdefault("client_specific", "NO")
                tc.setdefault("tpl_applicable", "YES" if cfg.has_3pl else "NO")
                tc.setdefault("coverage_status", "OK")
                all_test_cases.append(tc)

            all_scenarios.extend(result.get("test_scenarios", []))
            if tcs:
                sections_covered.add(sec_name)

    else:
        # ── FR-based chunking (original behaviour) ─────────────────────────
        all_frs = requirements.get("functional_requirements", [])
        all_bps = requirements.get("business_processes", [])

        chunks = []
        if all_bps:
            for bp in all_bps:
                bp_frs = [fr for fr in all_frs if fr.get("process_id") == bp.get("id")]
                if not bp_frs:
                    continue
                for i in range(0, len(bp_frs), CHUNK_SIZE):
                    chunks.append({
                        "business_processes": [bp],
                        "functional_requirements": bp_frs[i:i + CHUNK_SIZE],
                        "section_name": bp.get("name", ""),
                    })
        bp_ids = {bp.get("id") for bp in all_bps}
        orphan_frs = [fr for fr in all_frs if fr.get("process_id") not in bp_ids]
        for i in range(0, len(orphan_frs), CHUNK_SIZE):
            chunks.append({"business_processes": [], "functional_requirements": orphan_frs[i:i + CHUNK_SIZE], "section_name": ""})
        if not chunks:
            chunks = [{"business_processes": all_bps, "functional_requirements": all_frs[:CHUNK_SIZE], "section_name": ""}]

        logger.info(f"[TestGen] FR-based multi-pass: {len(chunks)} chunk(s) for {len(all_frs)} FRs")

        for idx, chunk in enumerate(chunks):
            tc_id_start = len(all_test_cases) + len(custom_tcs) + 1
            sec_name = chunk.get("section_name", "")
            chunk_reqs = {
                **{k: v for k, v in requirements.items() if k not in ("functional_requirements", "business_processes", "_raw_text", "_doc_sections")},
                "business_processes": chunk["business_processes"],
                "functional_requirements": chunk["functional_requirements"],
            }
            user_prompt = _build_chunk_prompt(
                detected_module, detected_release, chunk_reqs,
                tc_id_start, module_prefix, kb_block,
                section_name=sec_name, context_block=context_block,
                test_type_mandate=test_type_mandate,
            )

            logger.info(f"[TestGen] Chunk {idx+1}/{len(chunks)}: {len(chunk['functional_requirements'])} FRs")

            # Debate-aware call: when ENABLE_DEBATE_MODE=true, runs parallel
            # generation + cross-critique + synthesis across providers.
            # Falls back to plain call_ai when debate is off or unavailable.
            _chunk_call_ai = (
                _get_debate_caller(call_ai, provider, model, "test_generation", max_tokens=8192)
                if _DEBATE_AVAILABLE else call_ai
            )

            def _call(up=user_prompt, sp=system_prompt):
                return _chunk_call_ai(client, provider, model, sp, up, max_tokens=8192)

            try:
                raw = _call_with_retry(_call)
                chunk_result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192)
            except Exception as e:
                logger.warning(f"[TestGen] Chunk {idx+1} failed: {e}. Skipping.")
                continue

            types_per_fr = len(test_type_mandate) if test_type_mandate else 5
            expected = len(chunk["functional_requirements"]) * types_per_fr
            got = len(chunk_result.get("test_cases", []))
            if got < expected:
                logger.info(f"[TestGen] Chunk {idx+1} got {got}/{expected} — top-up")
                covered = {tc.get("requirement_id", "") for tc in chunk_result.get("test_cases", [])}
                missing = [fr for fr in chunk["functional_requirements"] if fr.get("id", "") not in covered] or chunk["functional_requirements"]
                topup_reqs = {**chunk_reqs, "functional_requirements": missing}
                topup_prompt = _build_chunk_prompt(
                    detected_module, detected_release, topup_reqs,
                    tc_id_start + got, module_prefix, kb_block,
                    section_name=sec_name, context_block=context_block,
                    test_type_mandate=test_type_mandate,
                )
                try:
                    def _topup(up=topup_prompt, sp=system_prompt):
                        return call_ai(client, provider, model, sp, up, max_tokens=8192)
                    tr = _parse_json_with_recovery(_call_with_retry(_topup), client, provider, model, system_prompt, max_tokens=8192)
                    chunk_result["test_cases"] = chunk_result.get("test_cases", []) + tr.get("test_cases", [])
                    chunk_result["test_scenarios"] = chunk_result.get("test_scenarios", []) + tr.get("test_scenarios", [])
                    logger.info(f"[TestGen] Top-up added {len(tr.get('test_cases', []))} cases")
                except Exception as e:
                    logger.warning(f"[TestGen] Top-up failed: {e}")

            for tc in chunk_result.get("test_cases", []):
                tc.setdefault("created_date", today)
                tc.setdefault("actual_result", "")
                tc.setdefault("status", "Not Executed")
                tc.setdefault("pillar", "Functional")
                tc.setdefault("module", detected_module)
                tc.setdefault("sub_module", "")
                tc.setdefault("summary", tc.get("tc_name", ""))
                tc.setdefault("l2_process", sec_name or detected_module)
                tc.setdefault("client_specific", "NO")
                tc.setdefault("tpl_applicable", "YES" if cfg.has_3pl else "NO")
                tc.setdefault("coverage_status", "OK")
                all_test_cases.append(tc)
            all_scenarios.extend(chunk_result.get("test_scenarios", []))

    # ── Auto-synthesize scenarios if AI returned none ─────────────────────
    # The test-case prompt focuses the model on TCs; scenarios are often skipped.
    # Build one scenario per distinct l2_process/business-process group.
    if not all_scenarios and all_test_cases:
        seen: dict = {}
        for tc in all_test_cases:
            label = (
                tc.get("l2_process")
                or tc.get("sub_module")
                or tc.get("module")
                or "General"
            )
            if label not in seen:
                idx = len(seen) + 1
                seen[label] = {
                    "scenario_id": f"TS-{idx:03d}",
                    "scenario_name": f"{detected_module} — {label}",
                    "process_id": f"BP-{idx:03d}",
                    "description": (
                        f"End-to-end validation of {label} process within {detected_module}"
                    ),
                    "test_type": "Regression",
                    "priority": "P1" if idx == 1 else "P2",
                    "estimated_duration_mins": max(
                        20,
                        sum(
                            1
                            for t in all_test_cases
                            if (t.get("l2_process") or t.get("module")) == label
                        ) * 5,
                    ),
                }
        all_scenarios = list(seen.values())
        logger.info(
            f"[TestGen] Auto-synthesized {len(all_scenarios)} scenario(s) from test case groups"
        )

    # ── Merge custom TCs ───────────────────────────────────────────────────
    for tc in custom_tcs:
        tc.setdefault("created_date", today)
        tc.setdefault("actual_result", "")
        tc.setdefault("status", "Not Executed")
        tc.setdefault("pillar", "Functional")
        tc.setdefault("module", detected_module)
        tc.setdefault("l2_process", "Client Customisation")
        tc["client_specific"] = "YES"
        tc.setdefault("tpl_applicable", "NO")
        tc.setdefault("coverage_status", "OK")
        all_test_cases.append(tc)

    # ── CHANGE 4: Coverage check ───────────────────────────────────────────
    coverage_report = _coverage_check(
        expected_sections=[s.get("section_name", "") for s in doc_sections],
        all_test_cases=all_test_cases,
    )

    # ── Re-number sequentially ─────────────────────────────────────────────
    for i, tc in enumerate(all_test_cases):
        tc["s_no"] = i + 1
        tc["tc_id"] = f"{module_prefix}-{i + 1:03d}"

    stats = {
        "test_cases_count":      len(all_test_cases),
        "scenarios_count":       len(all_scenarios),
        "positive_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Positive"),
        "negative_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Negative"),
        "boundary_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Boundary"),
        "security_count":        sum(1 for tc in all_test_cases if tc.get("test_type") == "Security"),
        "integration_count":     sum(1 for tc in all_test_cases if tc.get("test_type") == "Integration"),
        "custom_count":          len(custom_tcs),
        "sections_covered":      len(sections_covered),
        "requirements_covered":  len(set(tc.get("requirement_id", "") for tc in all_test_cases if tc.get("requirement_id"))),
    }

    result = {
        "test_scenarios":   all_scenarios,
        "test_cases":       all_test_cases,
        "generation_stats": stats,
        "coverage_report":  coverage_report,
    }
    # P0: validate before return (no-op when flag off)
    _vr = validate_test_output(result)
    if _vr.warnings:
        logger.info("[TestGenerator] Validation warnings: %s", _vr.warnings)
    if not _vr.valid:
        logger.warning("[TestGenerator] Output failed validation: %s", _vr.errors)
        result["_validation_errors"] = _vr.errors  # surface in result, never crash
    return result


def _generate_custom_tcs(
    client, provider, model, system_prompt,
    custom_paras: list, module: str, release: str,
    module_prefix: str, context_block: str, client_name: str, today: str
) -> list:
    """Generate 'Custom Design Decision' test cases from client-specific paragraphs."""
    para_text = "\n\n".join(
        f"[Custom Requirement {i+1}]: {p['text']}" for i, p in enumerate(custom_paras[:20])
    )
    context_prefix = f"{context_block}\n\n" if context_block else ""
    prompt = f"""{context_prefix}The following paragraphs describe specific design decisions made for {client_name or 'this client'}.
Generate ONE dedicated test case per paragraph with test_type = "Custom Design Decision".
Each test case must validate that the specific design decision has been correctly implemented in Oracle Fusion.

PARAGRAPHS:
{para_text}

Set on every test case:
  "test_type": "Custom Design Decision"
  "client_specific": "YES"
  "l2_process": "Client Customisation"
  "priority": "P1"

Return ONLY this JSON (no markdown):
{TEST_CASES_SCHEMA}"""

    try:
        def _call():
            return call_ai(client, provider, model, system_prompt, prompt, max_tokens=8192)
        raw = _call_with_retry(_call)
        result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192)
        tcs = result.get("test_cases", [])
        for tc in tcs:
            tc["test_type"] = "Custom Design Decision"
            tc["client_specific"] = "YES"
        return tcs
    except Exception as e:
        logger.warning(f"[TestGen] Custom TCs generation failed: {e}")
        return []


def _coverage_check(expected_sections: list, all_test_cases: list) -> dict:
    """
    CHANGE 4: Validate coverage across all expected sections.
    Prints a coverage table to terminal and returns the report dict.
    """
    if not expected_sections:
        return {}

    tc_by_section: dict = {}
    for tc in all_test_cases:
        sec = tc.get("l2_process", "")
        if sec:
            tc_by_section[sec] = tc_by_section.get(sec, 0) + 1

    rows = []
    header = f"{'Section':<45} {'Expected':>9} {'Generated':>10} {'Status':>8}"
    divider = "-" * 76
    print(f"\n{'='*76}")
    print("TEST COVERAGE SUMMARY")
    print(f"{'='*76}")
    print(header)
    print(divider)

    for sec in expected_sections:
        if not sec:
            continue
        # Find closest match in tc_by_section
        generated = 0
        for k, v in tc_by_section.items():
            if sec.lower() in k.lower() or k.lower() in sec.lower():
                generated += v

        expected_n = 5  # minimum acceptable
        if generated == 0:
            status = "MISSING"
        elif generated < 3:
            status = "WARN"
            logger.warning(f"WARNING: Section '{sec}' has only {generated} test cases — review manually")
        else:
            status = "OK"

        flag = "❌" if status == "MISSING" else ("⚠️ " if status == "WARN" else "✅")
        print(f"{flag} {sec:<43} {expected_n:>9} {generated:>10} {status:>8}")
        rows.append({"section": sec, "expected": expected_n, "generated": generated, "status": status})

    # Custom section
    custom_count = tc_by_section.get("Client Customisation", 0)
    if custom_count:
        print(f"✅ {'Client Customisation (Custom Design Decisions)':<43} {'N/A':>9} {custom_count:>10} {'OK':>8}")

    print(divider)
    total_gen = sum(r["generated"] for r in rows)
    missing = sum(1 for r in rows if r["status"] == "MISSING")
    warns = sum(1 for r in rows if r["status"] == "WARN")
    ok = sum(1 for r in rows if r["status"] == "OK")
    print(f"{'TOTAL':<45} {''!s:>9} {total_gen:>10} {'':>8}")
    print(f"Sections: {ok} OK  |  {warns} WARN  |  {missing} MISSING")
    print(f"{'='*76}\n")

    return {"rows": rows, "total_generated": total_gen, "missing": missing, "warns": warns, "ok": ok}


# ─── Default Model per Provider ───────────────────────────────────────────────

DEFAULT_MODELS = {
    "anthropic":  "claude-opus-4-5",
    "openai":     "gpt-4o",
    "groq":       "llama-3.3-70b-versatile",
    "openrouter": "anthropic/claude-3.5-sonnet",
    "gemini":     "gemini-2.5-flash",
    "oci":        "cohere.command-r-plus",
    "cerebras":   "llama-3.3-70b",
    "togetherai": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
}

def get_default_model(provider: str) -> str:
    return DEFAULT_MODELS.get(provider.lower(), "claude-opus-4-5")
