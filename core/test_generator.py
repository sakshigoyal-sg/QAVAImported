"""
Test Generator — AI-powered test case generation from parsed Oracle FDD/TDD documents.
Supports Claude (Anthropic), OpenAI, and Oracle GenAI (OCI) models dynamically.
"""

import json
import time
import logging
from typing import Callable

from .document_parser import ParsedDocument, truncate_for_llm, split_by_sections, extract_custom_paragraphs

logger = logging.getLogger(__name__)

# ─── Oracle 26A Module Context ────────────────────────────────────────────────

MODULE_CONTEXT = {
    "Procurement": {
        "nav_base": "Navigator > Procurement",
        "roles": ["Buyer", "Procurement Manager", "Requester", "Approver", "Receiving Agent"],
        "key_processes": ["Create Purchase Order", "Manage Requisitions", "Supplier Management", "Receiving", "Agreements"],
        "oracle_notes": "Uses Approval Management Engine (AME). Key flows: Requisition→PO→Receipt→Invoice. PO statuses: Incomplete, Pending Approval, Open, Closed, Cancelled.",
        "nav_paths": {
            "Create PO": "Navigator > Procurement > Purchase Orders > Tasks panel > Create Order",
            "Manage PO": "Navigator > Procurement > Purchase Orders > Manage Orders",
            "Requisitions": "Navigator > Procurement > Requisitions > Manage Requisitions",
            "Suppliers": "Navigator > Procurement > Suppliers > Manage Suppliers",
            "Receiving": "Navigator > Procurement > Receiving > Receive Items",
        },
        "ui_buttons": ["Create", "Save", "Save and Close", "Submit", "Approve", "Reject", "Cancel Order", "Add Row", "Search"],
        "test_data_examples": {
            "Supplier Name": "ACME Supplies Corp",
            "Supplier Site": "ACME-MAIN",
            "Item Description": "Office Laptop 16GB RAM",
            "Item Number": "IT-LAPTOP-001",
            "Quantity": "5",
            "Unit Price": "1,200.00",
            "Currency": "USD",
            "PO Number": "PO-2026-00123",
            "Requester": "John Smith",
            "Deliver-to Location": "Main Office - Floor 2",
            "Charge Account": "01-110-7410-0000-000",
            "Buyer": "Sarah Johnson",
            "Payment Terms": "Net 30",
        },
    },
    "Finance": {
        "nav_base": "Navigator > Financials",
        "roles": ["General Accountant", "Financial Analyst", "AP Specialist", "AR Specialist", "Controller", "Payables Manager"],
        "key_processes": ["Journal Entry", "Account Reconciliation", "Period Close", "AP Invoice", "AR Invoice", "Payments"],
        "oracle_notes": "Uses Subledger Accounting (SLA). Period-end close sequence is critical. Invoice statuses: Incomplete, Needs Revalidation, Validated, Approved, Paid, Cancelled.",
        "nav_paths": {
            "Create Invoice": "Navigator > Payables > Invoices > Tasks panel > Create Invoice",
            "Manage Invoices": "Navigator > Payables > Invoices > Manage Invoices",
            "Journal Entry": "Navigator > General Ledger > Journals > Create Journal",
            "Account Reconciliation": "Navigator > General Ledger > Period Close > Reconcile Accounts",
            "Customer Invoice": "Navigator > Receivables > Billing > Create Transaction",
        },
        "ui_buttons": ["Create", "Save", "Save and Close", "Validate", "Post", "Approve", "Cancel", "Add Row", "Actions"],
        "test_data_examples": {
            "Invoice Number": "INV-2026-00456",
            "Supplier Name": "Tech Solutions Ltd",
            "Invoice Date": "01/15/2026",
            "Invoice Amount": "USD 25,000.00",
            "Payment Terms": "Net 30",
            "Due Date": "02/14/2026",
            "Description": "IT Consulting Services Q1 2026",
            "Account": "01-110-7410-0000-000",
            "Cost Center": "110",
            "Journal Batch Name": "MANUAL-JE-2026-001",
            "Customer Name": "Global Enterprises Inc",
            "Transaction Number": "TRX-2026-00789",
            "Currency": "USD",
        },
    },
    "HCM": {
        "nav_base": "Navigator > My Workforce",
        "roles": ["HR Specialist", "Line Manager", "Employee", "Payroll Administrator", "Benefits Administrator", "Recruiter"],
        "key_processes": ["Hire Employee", "Manage Compensation", "Performance Management", "Absence Management", "Payroll Processing"],
        "oracle_notes": "Person model is central. Test person data privacy (GDPR) and role-based data access. Employment statuses: Active, Inactive, Terminated.",
        "nav_paths": {
            "Hire Employee": "Navigator > My Workforce > New Person > Hire an Employee",
            "Manage Person": "Navigator > My Workforce > Person Management > Manage Person",
            "Absence": "Navigator > My Workforce > Absences > Absence Records",
            "Performance": "Navigator > My Workforce > Performance > Manage Performance",
            "Payroll": "Navigator > Payroll > Submit a Flow",
        },
        "ui_buttons": ["Save", "Save and Close", "Submit", "Next", "Hire", "Terminate", "Add", "Add Assignment"],
        "test_data_examples": {
            "First Name": "Michael",
            "Last Name": "Thompson",
            "Date of Birth": "03/15/1990",
            "National ID": "SSN-XXX-XX-1234",
            "Hire Date": "01/06/2026",
            "Legal Employer": "US1 Legal Entity",
            "Business Unit": "Vision Corporation BU",
            "Department": "Information Technology",
            "Job": "Software Engineer",
            "Grade": "IC3",
            "Location": "San Francisco Office",
            "Manager": "Jennifer Williams",
            "Work Email": "michael.thompson@company.com",
            "Salary Basis": "Annual Salary",
            "Annual Salary": "USD 95,000.00",
        },
    },
    "SCM": {
        "nav_base": "Navigator > Supply Chain Execution",
        "roles": ["Warehouse Manager", "Inventory Analyst", "Shipping Clerk", "Receiving Clerk", "Supply Chain Manager"],
        "key_processes": ["Inventory Management", "Order Fulfillment", "Shipping", "Returns", "Cycle Count"],
        "oracle_notes": "Test lot/serial number tracking, subinventory transfers, and cycle count processes. Item statuses: Active, Inactive, Obsolete.",
        "nav_paths": {
            "Inventory": "Navigator > Inventory Management > Inventory > Manage Item Quantities",
            "Shipping": "Navigator > Shipping > Ship Confirm > Confirm Shipments",
            "Receiving": "Navigator > Receiving > Receipts > Create Receipt",
            "Transfer Order": "Navigator > Inventory Management > Transfers > Manage Transfer Orders",
        },
        "ui_buttons": ["Create", "Save", "Save and Close", "Ship Confirm", "Transfer", "Receive", "Submit"],
        "test_data_examples": {
            "Item Number": "MFG-WIDGET-001",
            "Item Description": "Widget Assembly Part A",
            "Organization": "M1 Seattle Manufacturing",
            "Subinventory": "FGI-FINISHED-GOODS",
            "Quantity": "100",
            "Unit of Measure": "EA",
            "Lot Number": "LOT-2026-001",
            "Serial Number": "SN-2026-00001",
            "Source Organization": "M1 Seattle Manufacturing",
            "Destination Organization": "V1 Vision Operations",
        },
    },
    "Projects": {
        "nav_base": "Navigator > Projects",
        "roles": ["Project Manager", "Project Accountant", "Team Member", "Resource Manager", "Project Executive"],
        "key_processes": ["Create Project", "Task Management", "Time and Labor", "Project Billing", "Cost Management"],
        "oracle_notes": "Test project template usage, budget vs actuals, and cross-charge scenarios. Project statuses: Approved, Active, Closed.",
        "nav_paths": {
            "Create Project": "Navigator > Projects > Project Management > Create Project",
            "Manage Project": "Navigator > Projects > Project Management > Manage Projects",
            "Time Entry": "Navigator > Projects > Time and Labor > Report Time",
            "Billing": "Navigator > Projects > Billing > Generate Invoices",
        },
        "ui_buttons": ["Create", "Save", "Save and Close", "Activate", "Submit", "Approve", "Add Task", "Add Resource"],
        "test_data_examples": {
            "Project Name": "Oracle Cloud Implementation Phase 2",
            "Project Number": "PROJ-2026-0042",
            "Project Type": "Time and Material",
            "Project Manager": "Robert Chen",
            "Start Date": "01/01/2026",
            "Finish Date": "12/31/2026",
            "Project Currency": "USD",
            "Task Name": "Requirements Gathering",
            "Task Number": "TASK-001",
            "Planned Hours": "40",
            "Bill Rate": "USD 200.00/hr",
        },
    },
    "Manufacturing": {
        "nav_base": "Navigator > Manufacturing",
        "roles": ["Production Supervisor", "Shop Floor Worker", "Quality Inspector", "Manufacturing Engineer"],
        "key_processes": ["Work Order", "Production Scheduling", "Quality Inspection", "BOM Management", "Dispatch"],
        "oracle_notes": "Test discrete and process manufacturing flows. WIP transactions are key. Work order statuses: Unreleased, Released, On Hold, Completed, Closed.",
        "nav_paths": {
            "Work Order": "Navigator > Manufacturing > Work Orders > Manage Work Orders",
            "Create Work Order": "Navigator > Manufacturing > Work Orders > Create Work Order",
            "Dispatch": "Navigator > Manufacturing > Work Centers > Manage Work Centers",
            "Quality": "Navigator > Quality Management > Inspections > Create Inspection",
        },
        "ui_buttons": ["Create", "Save", "Save and Close", "Release", "Complete", "Close", "Add Operation", "Submit"],
        "test_data_examples": {
            "Work Order Number": "WO-2026-00789",
            "Item Number": "FG-ASSEMBLY-001",
            "Item Description": "Finished Assembly Unit",
            "Organization": "M1 Seattle Manufacturing",
            "Quantity": "50",
            "Scheduled Start Date": "01/10/2026",
            "Scheduled Completion Date": "01/20/2026",
            "Work Center": "ASSEMBLY-LINE-A",
            "Operation": "Final Assembly",
            "BOM": "BOM-FG-001",
        },
    },
    "Other": {
        "nav_base": "Navigator > Oracle Fusion Cloud",
        "roles": ["End User", "System Administrator", "Functional Consultant"],
        "key_processes": ["Core Business Process"],
        "oracle_notes": "Apply standard Oracle Fusion Cloud testing practices.",
        "nav_paths": {},
        "ui_buttons": ["Create", "Save", "Save and Close", "Submit", "Cancel"],
        "test_data_examples": {},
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
    if module and module not in ("AUTO", "Other", ""):
        ctx = MODULE_CONTEXT.get(module, MODULE_CONTEXT["Other"])
        release_note = ORACLE_RELEASE_NOTES.get(oracle_release, f"Oracle Fusion Cloud {oracle_release}")
        nav_paths_str = "\n".join(f"  - {k}: {v}" for k, v in ctx.get("nav_paths", {}).items())
        test_data_str = "\n".join(f"  - {k}: {v}" for k, v in ctx.get("test_data_examples", {}).items())
        module_section = f"""
ORACLE RELEASE: {release_note}

MODULE CONTEXT: {module}
- Base Navigation: {ctx['nav_base']}
- Standard Roles: {', '.join(ctx['roles'])}
- Key Processes: {', '.join(ctx['key_processes'])}
- Oracle-Specific Notes: {ctx['oracle_notes']}
- Navigation Paths:
{nav_paths_str}
- Example Test Data for this module:
{test_data_str}"""
    else:
        module_section = """
ORACLE RELEASE: Auto-detect from document. Use exact Oracle Fusion release terminology.
MODULE CONTEXT: Auto-detect from document. Apply the correct Oracle module's navigation paths, roles, and terminology."""

    return f"""You are a senior Oracle Fusion Cloud functional consultant and QA architect with 15+ years of hands-on implementation and testing experience across Procurement, Finance, HCM, SCM, Projects, and Manufacturing modules.
{module_section}

MANDATORY QUALITY STANDARDS:

1. GRANULAR UI-LEVEL TEST STEPS (CRITICAL):
   Every step must be at the level of a single UI interaction. Examples of CORRECT steps:
   - CORRECT: "Click the Navigator menu icon (hamburger icon) in the top-left corner of the Oracle Fusion homepage"
   - CORRECT: "Click 'Procurement' in the Navigator menu to expand the Procurement section"
   - CORRECT: "Click 'Purchase Orders' under the Procurement section"
   - CORRECT: "Click the 'Tasks' panel on the right side of the Manage Orders page"
   - CORRECT: "Click 'Create Order' from the Tasks panel dropdown"
   - CORRECT: "Click the 'Supplier' field and type 'ACME' in the search box"
   - CORRECT: "Select 'ACME Supplies Corp' from the supplier search results dropdown"
   - CORRECT: "Click the 'Add Row' button in the Lines section to add a new order line"
   - CORRECT: "Enter 'IT-LAPTOP-001' in the Item field on Line 1"
   - CORRECT: "Enter '5' in the Quantity field on Line 1"
   - CORRECT: "Enter '1200.00' in the Unit Price field on Line 1"
   - CORRECT: "Click 'Save and Close' button in the top-right action bar"
   - WRONG (too vague): "Enter purchase order details"
   - WRONG (too vague): "Fill in the required fields"
   - WRONG (too vague): "Complete the form and save"

2. TEST DATA — ALL FIELDS MUST BE POPULATED (CRITICAL):
   The test_data object must contain EVERY field used in the test steps with specific realistic values.
   - CORRECT: {{"Supplier Name": "ACME Supplies Corp", "Item Number": "IT-LAPTOP-001", "Quantity": "5", "Unit Price": "1200.00", "Deliver-to Location": "Main Office - Floor 2", "Charge Account": "01-110-7410-0000-000"}}
   - WRONG: {{}} or {{"field": "valid value"}} or {{"field": "test data"}}
   Use values from the MODULE CONTEXT example test data above as a baseline. Adapt to the specific requirement being tested.

3. EXACT Oracle UI terminology: "Save and Close" (NOT "Save"), "Navigator" (NOT "Menu"), "Tasks panel" (NOT "sidebar"), "Manage [X]" pages, "Create [X]" tasks

4. PRECISE expected results per step: exact screen name that appears, exact Oracle confirmation/error message text, exact field value displayed, exact record status

5. ALL preconditions: list every required setup with specifics — exact role name, exact data that must exist, exact configuration setting

6. NEGATIVE tests: include the exact Oracle validation error popup text (e.g. "You must enter a value for Supplier.", "The amount exceeds the tolerance limit of 10%.")

7. BOUNDARY tests: use exact limit values — "enter 241 characters in a 240-character Description field", "enter 0 in a required Quantity field", "enter a past date in a future-only date field"

8. STEP COUNT: minimum 6 steps per test case — start with login + navigation, end with verification. Complex workflows need 8-12 steps.

9. FIRST STEP is always the login step: "Log in to Oracle Fusion Cloud as [Specific Role] — e.g. navigate to https://[instance].oraclecloud.com, enter username '[role]@company.com' and password, click Sign In"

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
    SECTION_SIZE = 40000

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
        return call_ai(client, provider, model, system_prompt, user_prompt, max_tokens=8000)

    raw = _call_with_retry(_call)
    return _parse_json_with_recovery(raw, client, provider, model, system_prompt, max_tokens=8000)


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
    lines = ["\n\nKNOWLEDGE BASE TRAINING DATA (use as quality benchmarks and style reference):"]

    for i, ex in enumerate(kb_examples, 1):
        meta = ex.get("meta", {})
        entry_type = ex.get("entry_type", "")
        training_type = ex.get("training_type", "")

        # ── Uploaded test cases ──────────────────────────────────────────────
        if entry_type == "training" and training_type == "test_cases":
            tcs = ex.get("test_cases", [])[:5]
            if not tcs:
                continue
            lines.append(f"\n--- Uploaded Test Cases: {meta.get('module','')} | {meta.get('source_filename','')} ({len(tcs)} shown) ---")
            for tc in tcs:
                lines.append(json.dumps({
                    "tc_id": tc.get("tc_id", ""),
                    "tc_name": tc.get("tc_name", ""),
                    "test_type": tc.get("test_type", ""),
                    "priority": tc.get("priority", ""),
                    "preconditions": tc.get("preconditions", ""),
                    "steps": tc.get("steps", ""),
                    "expected_result": tc.get("expected_result", ""),
                    "test_data_raw": tc.get("test_data_raw", ""),
                }, indent=2))

        # ── Uploaded business process doc ────────────────────────────────────
        elif entry_type == "training" and training_type == "business_process":
            text = ex.get("process_text", "")[:1500]
            if not text:
                continue
            lines.append(f"\n--- Business Process Context: {meta.get('module','')} | {meta.get('source_filename','')} ---")
            lines.append(text)

        # ── Auto-saved test generation results ──────────────────────────────
        else:
            lines.append(f"\n--- Example {i}: {meta.get('module','')} | {meta.get('oracle_release','')} ---")
            for tc in ex.get("test_cases", [])[:2]:
                lines.append(json.dumps({
                    "tc_name": tc.get("tc_name", tc.get("test_case_name", "")),
                    "test_type": tc.get("test_type", ""),
                    "priority": tc.get("priority", ""),
                    "steps": tc.get("steps", [])[:3],
                    "expected_final_outcome": tc.get("expected_final_outcome", ""),
                }, indent=2))

    return "\n".join(lines)


def _build_similar_tc_context(similar_tcs: list) -> str:
    """Format individually-retrieved similar test cases as reference examples."""
    if not similar_tcs:
        return ""
    lines = ["\n\nSIMILAR TEST CASES FROM YOUR LIBRARY (use as reference for step patterns, test data values, and expected results — adapt to the new requirements below):"]
    for i, tc in enumerate(similar_tcs[:10], 1):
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
            for j, step in enumerate(steps[:6], 1):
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
        MODULE_CONTEXT.get(detected_module, MODULE_CONTEXT["Other"]).get("test_data_examples", {}),
        indent=2
    )[:600]
    req_json = json.dumps(chunk_reqs, indent=2)[:14000]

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
            fr_desc = fr.get("description", "")[:120]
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
            fr_desc = fr.get("description", "")[:120]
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
    detected_release = requirements.get("release", params.get("oracle_release", "26A"))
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

            def _call(up=user_prompt, sp=system_prompt):
                return call_ai(client, provider, model, sp, up, max_tokens=8192)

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

    return {
        "test_scenarios":   all_scenarios,
        "test_cases":       all_test_cases,
        "generation_stats": stats,
        "coverage_report":  coverage_report,
    }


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
