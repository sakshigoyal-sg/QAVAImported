"""
Test Generator — AI-powered test case generation from parsed Oracle FDD/TDD documents.
Supports Claude (Anthropic), OpenAI, and Oracle GenAI (OCI) models dynamically.
"""

import json
import time
import logging
from typing import Callable

from .document_parser import ParsedDocument, truncate_for_llm

logger = logging.getLogger(__name__)

# ─── Oracle 26A Module Context ────────────────────────────────────────────────

MODULE_CONTEXT = {
    "Procurement": {
        "nav_base": "Navigator > Procurement",
        "roles": ["Buyer", "Procurement Manager", "Requester", "Approver"],
        "key_processes": ["Create Purchase Order", "Manage Requisitions", "Supplier Management", "Receiving"],
        "oracle_notes": "Uses Approval Management Engine (AME). Key flows: Requisition→PO→Receipt→Invoice.",
    },
    "Finance": {
        "nav_base": "Navigator > Financials",
        "roles": ["General Accountant", "Financial Analyst", "AP Specialist", "AR Specialist", "Controller"],
        "key_processes": ["Journal Entry", "Account Reconciliation", "Period Close", "AP Invoice", "AR Invoice"],
        "oracle_notes": "Uses Subledger Accounting (SLA). Period-end close sequence is critical for testing.",
    },
    "HCM": {
        "nav_base": "Navigator > My Workforce",
        "roles": ["HR Specialist", "Line Manager", "Employee", "Payroll Administrator", "Benefits Administrator"],
        "key_processes": ["Hire Employee", "Manage Compensation", "Performance Management", "Absence Management"],
        "oracle_notes": "Person model is central. Test person data privacy (GDPR) and role-based data access.",
    },
    "SCM": {
        "nav_base": "Navigator > Supply Chain Execution",
        "roles": ["Warehouse Manager", "Inventory Analyst", "Shipping Clerk", "Receiving Clerk"],
        "key_processes": ["Inventory Management", "Order Fulfillment", "Shipping", "Returns"],
        "oracle_notes": "Test lot/serial number tracking, subinventory transfers, and cycle count processes.",
    },
    "Projects": {
        "nav_base": "Navigator > Projects",
        "roles": ["Project Manager", "Project Accountant", "Team Member", "Resource Manager"],
        "key_processes": ["Create Project", "Task Management", "Time and Labor", "Project Billing", "Cost Management"],
        "oracle_notes": "Test project template usage, budget vs actuals, and cross-charge scenarios.",
    },
    "Manufacturing": {
        "nav_base": "Navigator > Manufacturing",
        "roles": ["Production Supervisor", "Shop Floor Worker", "Quality Inspector"],
        "key_processes": ["Work Order", "Production Scheduling", "Quality Inspection", "BOM Management"],
        "oracle_notes": "Test discrete and process manufacturing flows. WIP transactions are key.",
    },
    "Other": {
        "nav_base": "Navigator > Oracle Fusion Cloud",
        "roles": ["End User", "System Administrator", "Functional Consultant"],
        "key_processes": ["Core Business Process"],
        "oracle_notes": "Apply standard Oracle Fusion Cloud testing practices.",
    },
}

ORACLE_RELEASE_NOTES = {
    "26A": "Oracle Fusion Cloud 26A (released January 2026). Key features: Enhanced AI suggestions, updated approval workflows, refreshed UI components.",
    "25D": "Oracle Fusion Cloud 25D (released October 2025). Key features: Expanded analytics, process automation improvements.",
    "25C": "Oracle Fusion Cloud 25C (released July 2025). Key features: Mobile enhancements, new REST API endpoints.",
    "25B": "Oracle Fusion Cloud 25B (released April 2025). Key features: Performance improvements, new configuration options.",
}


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
            return openai.OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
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
        raise ValueError(f"Unsupported AI provider: {provider}. Use 'anthropic', 'openai', 'groq', 'gemini', or 'oci'.")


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

    elif provider in ("openai", "groq"):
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
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                max_output_tokens=max_tokens,
            ),
        )
        return response.text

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
    if module and module not in ("AUTO", "Other", ""):
        ctx = MODULE_CONTEXT.get(module, MODULE_CONTEXT["Other"])
        release_note = ORACLE_RELEASE_NOTES.get(oracle_release, f"Oracle Fusion Cloud {oracle_release}")
        module_section = f"""
ORACLE RELEASE: {release_note}

MODULE CONTEXT: {module}
- Base Navigation: {ctx['nav_base']}
- Standard Roles: {', '.join(ctx['roles'])}
- Key Processes: {', '.join(ctx['key_processes'])}
- Oracle-Specific Notes: {ctx['oracle_notes']}
- Use full navigation paths: {ctx['nav_base']} > Workarea > Task"""
    else:
        module_section = """
ORACLE RELEASE: Auto-detect from document. Use exact Oracle Fusion release terminology.
MODULE CONTEXT: Auto-detect from document. Apply the correct Oracle module's navigation paths, roles, and terminology."""

    return f"""You are a senior Oracle Fusion Cloud functional consultant and QA architect with 15+ years of hands-on implementation and testing experience across Procurement, Finance, HCM, SCM, Projects, and Manufacturing modules.
{module_section}

MANDATORY QUALITY STANDARDS:
1. EXACT Oracle UI terminology: "Save and Close" (NOT "Save"), "Navigator" (NOT "Menu"), "Manage" pages, "Create" tasks
2. SPECIFIC test data: use realistic values (e.g. "PO-2026-00123", "INV-TEST-001", "John Smith", "USD 15,000.00") — never "valid value" or "test data"
3. DETAILED steps: minimum 4 steps per test case, up to 10 for complex scenarios
4. PRECISE expected results: exact Oracle message text, field values, record statuses — never "process succeeds"
5. ALL preconditions: list every required setup (user role, data, configuration, prior transactions)
6. For NEGATIVE tests: include the exact Oracle validation error popup text or warning message
7. For BOUNDARY tests: use exact limit values (e.g. "enter 240 characters in a 240-char field", "enter 0 in a required numeric field")
8. Test categories: Smoke, Regression, Integration, UAT, Security
9. Priority: P1 (business-critical, blocks go-live), P2 (high, major functional gap), P3 (medium, minor issue)
10. Return ONLY valid JSON — absolutely no markdown, no explanation, no code fences"""


# ─── Call 1: Requirements Extraction ─────────────────────────────────────────

REQUIREMENTS_SCHEMA = """{
  "process_name": "<primary business process name — be specific>",
  "module": "<auto-detected Oracle module e.g. Procurement, Payables, General Ledger, HCM, SCM>",
  "release": "<oracle release if mentioned e.g. 26A, else 26A>",
  "business_processes": [
    {
      "id": "BP-001",
      "name": "<exact process name from document>",
      "description": "<what this process does and its business purpose — 2-3 sentences>",
      "roles": ["<Oracle role name e.g. Procurement Manager, AP Specialist>"],
      "preconditions": ["<system state or data required before starting>"],
      "navigation_path": "Navigator > Module > Workarea > Task",
      "workflow_steps": ["<step 1: actor does action>", "<step 2>"],
      "business_rules": ["<rule: e.g. PO amount > 10000 requires VP approval>"],
      "complexity": "Low|Medium|High",
      "priority": "P1|P2|P3"
    }
  ],
  "functional_requirements": [
    {
      "id": "FR-001",
      "description": "<exact requirement text from document — do not paraphrase>",
      "process_id": "BP-001",
      "acceptance_criteria": "<specific measurable criterion — what exact outcome proves this works>",
      "validation_rules": [
        "<field name>: <rule e.g. mandatory, max 240 chars, must be future date, unique>"
      ],
      "business_rules": ["<rule applying to this requirement>"],
      "field_definitions": [
        {
          "field": "<exact Oracle field label>",
          "type": "text|number|date|lookup|checkbox|currency",
          "mandatory": true,
          "max_length": 240,
          "valid_values": ["<val1>", "<val2 or null if free text>"],
          "default_value": "<default or null>"
        }
      ],
      "error_conditions": [
        "<condition that causes error>: <expected Oracle error message text>"
      ],
      "data_elements": ["<field or data element involved>"],
      "test_types_needed": ["Positive", "Negative", "Boundary", "Security"]
    }
  ],
  "integrations": [
    {
      "system": "<external system or Oracle module name>",
      "direction": "inbound|outbound|bidirectional",
      "trigger": "<what triggers this integration>",
      "data_exchanged": "<what data fields are sent/received>"
    }
  ],
  "data_flows": ["<data flow: e.g. Requisition approved → PO auto-created → Sent to Supplier>"],
  "test_data_requirements": [
    "<specific data set needed: e.g. Active supplier with bank account, Item with price list, Budget period open>"
  ],
  "non_functional_requirements": [
    {"type": "Performance|Security|Compliance|Usability", "description": "<requirement>"}
  ],
  "summary": "<3-5 sentence overview: what this document covers, key processes, critical areas, integration points>"
}"""


def extract_requirements(client, provider: str, model: str, parsed: ParsedDocument, params: dict) -> dict:
    """Call 1 — Extract structured requirements from document."""
    system_prompt = build_system_prompt()  # generic — module auto-detected from content
    doc_text = truncate_for_llm(parsed.raw_text)

    user_prompt = f"""Analyze this Oracle Fusion Cloud {parsed.doc_type_hint} document and extract ALL requirements comprehensively.
Filename: {parsed.filename}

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
        return call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=6000)

    raw = _call_with_retry(_call)
    return _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=6000)


# ─── Call 2: Test Case Generation ─────────────────────────────────────────────

TEST_CASES_SCHEMA = """{
  "test_scenarios": [
    {
      "scenario_id": "TS-001",
      "scenario_name": "<descriptive name including Oracle module and process>",
      "process_id": "BP-001",
      "description": "<what end-to-end flow this scenario validates>",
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
      "module": "<exact Oracle module name e.g. Procurement, Payables, HCM>",
      "sub_module": "<Oracle sub-module or functional area e.g. Purchase Orders, Supplier Management>",
      "summary": "<one sentence: what this test validates and why it matters>",
      "tc_name": "<Module - SubModule - Process - Test Type e.g. Procurement - PO - Create Standard PO - Positive>",
      "test_type": "Positive|Negative|Boundary|Security",
      "priority": "P1|P2|P3",
      "preconditions": [
        "<explicit Oracle setup: e.g. Logged in as Procurement Manager role>",
        "<data prerequisite: e.g. Supplier ACME Corp exists with status Active>",
        "<configuration: e.g. Approval rules configured for PO amount > 10000>"
      ],
      "test_data": {
        "<Oracle field label>": "<specific realistic value>",
        "<field 2>": "<specific value — not 'test data' or 'valid value'>"
      },
      "steps": [
        {
          "step_no": 1,
          "action": "<exact user action in imperative form: Click, Enter, Select, Navigate>",
          "navigation_path": "Navigator > Module > Workarea > Task",
          "ui_element": "<exact Oracle UI button/field/link label>",
          "test_data_value": "<specific value to enter or select, or null>",
          "expected_result": "<exact observable outcome: exact screen name, message text, field value, record status>"
        }
      ],
      "expected_final_outcome": "<what the system state should be after all steps complete>",
      "actual_result": "",
      "status": "Not Executed",
      "expected_error_message": "<for Negative/Boundary tests: exact Oracle validation or error popup text, else null>",
      "test_data_setup": "<specific data setup steps before test, including Oracle transaction IDs or values>",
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
    lines = ["\n\nKNOWLEDGE BASE EXAMPLES (use as quality benchmarks — do NOT copy IDs or data literally):"]
    for i, ex in enumerate(kb_examples, 1):
        meta = ex.get("meta", {})
        lines.append(f"\n--- Example {i}: {meta.get('module','')} | {meta.get('oracle_release','')} | {meta.get('doc_type','')} ---")
        for tc in ex.get("test_cases", [])[:2]:
            lines.append(json.dumps({
                "tc_name": tc.get("tc_name", tc.get("test_case_name", "")),
                "test_type": tc.get("test_type", ""),
                "priority": tc.get("priority", ""),
                "steps": tc.get("steps", [])[:3],
                "expected_final_outcome": tc.get("expected_final_outcome", ""),
            }, indent=2))
    return "\n".join(lines)


def generate_test_cases(client, provider: str, model: str, requirements: dict, params: dict, kb_examples=None) -> dict:
    """Call 2 — Generate full test cases from extracted requirements."""
    # Use AI-detected module from requirements for richer module context
    detected_module = requirements.get("module", params.get("module", "AUTO"))
    detected_release = requirements.get("release", params.get("oracle_release", "26A"))
    system_prompt = build_system_prompt(detected_module, detected_release)

    req_json = json.dumps(requirements, indent=2)
    module_prefix = (detected_module[:3] if detected_module and detected_module != "AUTO" else "TC").upper()
    fr_count = len(requirements.get("functional_requirements", []))

    kb_block = _build_kb_context(kb_examples or [])

    user_prompt = f"""Generate comprehensive Oracle Fusion test cases from the following requirements analysis.

MODULE: {detected_module}  |  RELEASE: {detected_release}
REQUIREMENTS: {fr_count} functional requirements across {len(requirements.get('business_processes', []))} business processes

FOR EACH functional requirement, generate ALL applicable test types:
1. POSITIVE test case — complete happy path with valid data, authorized role, all steps to successful completion
2. NEGATIVE test case — one or more failure scenarios: mandatory field missing, invalid data format, duplicate record, unauthorized role attempting restricted action
3. BOUNDARY test case — test exact field limits: max length values, min/max numeric ranges, date boundary conditions, zero values in required numeric fields
4. SECURITY test case — where the requirement involves roles/permissions: test that unauthorized role cannot perform the action

QUALITY REQUIREMENTS:
- Use SPECIFIC, REALISTIC test data from the document context (not generic placeholders)
- Include EXACT Oracle navigation paths (Navigator > Module > Workarea > Task)
- For negative tests: state the EXACT Oracle error/validation message expected
- Each test case must have at minimum 4 steps; complex workflows must have 6-10 steps
- Preconditions must be explicit and actionable (role, data, configuration)
- TC IDs: {module_prefix}-001, {module_prefix}-002, etc.

REQUIREMENTS ANALYSIS:
{req_json[:32000]}
{kb_block}
Return ONLY this exact JSON structure (no other text, no markdown):
{TEST_CASES_SCHEMA}"""

    def _call():
        return call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=8192)

    raw = _call_with_retry(_call)
    result = _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8192)

    # Stamp s_no, created_date, status on each test case
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    tcs = result.get("test_cases", [])
    for i, tc in enumerate(tcs):
        tc["s_no"] = i + 1
        tc.setdefault("created_date", today)
        tc.setdefault("actual_result", "")
        tc.setdefault("status", "Not Executed")
        tc.setdefault("pillar", "Functional")
        tc.setdefault("module", requirements.get("module", ""))
        tc.setdefault("sub_module", "")
        tc.setdefault("summary", tc.get("tc_name", ""))

    # Ensure stats are accurate
    stats = result.get("generation_stats", {})
    stats["test_cases_count"] = len(tcs)
    stats["scenarios_count"] = len(result.get("test_scenarios", []))
    stats["positive_count"] = sum(1 for tc in tcs if tc.get("test_type") == "Positive")
    stats["negative_count"] = sum(1 for tc in tcs if tc.get("test_type") == "Negative")
    stats["boundary_count"] = sum(1 for tc in tcs if tc.get("test_type") == "Boundary")
    stats["security_count"] = sum(1 for tc in tcs if tc.get("test_type") == "Security")
    reqs = requirements.get("functional_requirements", [])
    stats["requirements_covered"] = min(len(tcs) // 3 + 1, len(reqs)) if reqs else len(tcs) // 3
    result["generation_stats"] = stats

    return result


# ─── Default Model per Provider ───────────────────────────────────────────────

DEFAULT_MODELS = {
    "anthropic": "claude-opus-4-5",
    "openai": "gpt-4o",
    "groq": "llama-3.3-70b-versatile",
    "gemini": "gemini-2.0-flash",
    "oci": "cohere.command-r-plus",
}

def get_default_model(provider: str) -> str:
    return DEFAULT_MODELS.get(provider.lower(), "claude-opus-4-5")
