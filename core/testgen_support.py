"""
Small, side-effect-free helpers for the test-generation job routes in app.py.

Kept out of app.py on purpose (hot shared file): everything here is pure
logic that can be unit-tested without a server.

  friendly_generation_error()   exception -> what failed + what to try
  reviewable_cases()            which generated cases are worth an SME's time
  relevant_starter_cases()      relevance filter for the Scenario Builder's
                                module "starter library" cases
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Tuple


# ─── User-facing failure messages ─────────────────────────────────────────────

# (compiled pattern, message). First match wins, so the specific conditions
# (auth, credit, daily quota) come before the generic ones (rate limit, size).
_ERROR_RULES = [
    (re.compile(r"authentication_error|invalid x-api-key|invalid[ _]api[ _]key|incorrect api key|"
                r"api key not valid|permission_denied|unauthorized|\b401\b|\b403\b", re.I),
     "The AI provider rejected the API key (authentication failed). Check the key in Settings, "
     "or choose a different provider."),
    (re.compile(r"credit balance is too low|insufficient_quota|payment required|\bbilling\b|\b402\b", re.I),
     "The AI provider account has no remaining credit. Add credit or choose a different provider."),
    (re.compile(r"tokens per day|requests per day|per[ -]?day|daily|you exceeded your current quota|resource_exhausted", re.I),
     "The AI provider's quota is used up for now. Try again later or choose a different provider."),
    (re.compile(r"request too large|too large|\b413\b|context[ _]length|maximum context|prompt is too long|"
                r"too many tokens|reduce the length", re.I),
     "The document section was too large for this model's request limit. Try a provider/model with a "
     "larger limit (for example Anthropic or OpenAI) or split the document into smaller files."),
    (re.compile(r"rate[_ ]?limit|too many requests|overloaded|\b429\b|\b503\b|\b529\b|service unavailable|"
                r"temporarily unavailable", re.I),
     "The AI provider is rate-limiting or overloaded. Wait a minute and retry, or choose a different provider."),
    (re.compile(r"timed? ?out|timeout", re.I),
     "The AI provider took too long to respond. Retry; if it keeps happening, choose a different provider."),
    (re.compile(r"connection (?:error|refused|reset|aborted)|name or service not known|getaddrinfo|"
                r"temporary failure in name resolution|\bssl\b|certificate verify|remote(?:ly)? disconnected", re.I),
     "Could not reach the AI provider (network error). Check the server's internet access and retry."),
    (re.compile(r"model_not_found|decommissioned|model .{0,60}(?:does not exist|not found)|unknown model|invalid model", re.I),
     "The selected model is not available at this provider. Leave the model blank to use the default, "
     "or pick another model."),
    (re.compile(r"jsondecodeerror|expecting value|unterminated string|not valid json|expected a json object", re.I),
     "The AI returned a response that could not be read as structured test cases. Retry; if it "
     "persists, try a different model."),
]

_GENERIC = ("Test generation failed unexpectedly. Please retry; if it keeps failing, "
            "contact support and quote the job id.")
_SAFE_PASSTHROUGH = re.compile(r"^[^\\/\n]{1,300}$")      # one short line, no path separators


def friendly_generation_error(exc: BaseException) -> str:
    """Turn an exception from a generation job into a message that says what
    failed and what the user can do. The full exception is logged by the caller;
    only recognised conditions are described, and an unrecognised one gets a
    fixed generic message rather than its raw text (provider response bodies,
    file paths and SQL do not belong in a job result — see CLAUDE.md "Errors")."""
    from core.document_parser import DocumentParseError
    if isinstance(exc, DocumentParseError):
        return str(exc)
    try:
        from core.test_generator import GenerationCancelled
        if isinstance(exc, GenerationCancelled):
            return "Cancelled by user."
    except Exception:
        pass
    text = f"{type(exc).__name__}: {exc}"
    for pattern, message in _ERROR_RULES:
        if pattern.search(text):
            return message
    # Our own validation errors (bad provider name, missing optional package,
    # malformed OCI config) are written to be read by the user.
    if isinstance(exc, (ValueError, ImportError)) and _SAFE_PASSTHROUGH.match(str(exc) or ""):
        return str(exc)
    return _GENERIC


# ─── What reaches the SME review queue ────────────────────────────────────────

# quality_gate_reasons that mean the case cannot be executed / is not the
# customer's data. (validation/applicability_quality_gate.py wording.)
_UNREVIEWABLE_REASONS = (
    "No steps generated",
    "has no expected_result",
    "Possible KB-example data leak",
    "Unfilled template placeholder",
)


def reviewable_cases(test_data: dict) -> Tuple[dict, int]:
    """Return (test_data without unusable cases, number removed).

    Everything generated used to be queued for SME approval. A case with no
    steps / no expected results, an unadapted copy of another customer's
    example data, or literal template text is not something a reviewer can
    meaningfully approve — it only costs review time and risks an "approve
    all" promoting junk into the knowledge base. They stay in the job's Excel /
    JSON output (flagged by the quality gate); they just don't enter the queue."""
    kept, removed = [], 0
    for tc in test_data.get("test_cases", []) or []:
        if isinstance(tc, dict) and tc.get("quality_gate_verdict") == "UNKNOWN_REQUIRES_REVIEW":
            reasons = " ".join(str(r) for r in (tc.get("quality_gate_reasons") or []))
            if any(marker in reasons for marker in _UNREVIEWABLE_REASONS):
                removed += 1
                continue
        kept.append(tc)
    return {**test_data, "test_cases": kept}, removed


# ─── Scenario Builder starter-library relevance ───────────────────────────────

_STOPWORDS = {
    "with", "from", "that", "this", "into", "when", "have", "will", "shall", "must", "should",
    "system", "oracle", "fusion", "cloud", "process", "management", "manage", "test", "case",
    "user", "field", "create", "verify", "validate",
}


def _keywords(text: str) -> set:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in _STOPWORDS}


def relevant_starter_cases(steps_data: dict, scenario_text: str, min_overlap: int = 2) -> dict:
    """Subset of a module's starter library (knowledge_base/test_steps/*.json:
    {tc_name: {sub_module, steps, ...}}) that actually relates to the scenario
    the user typed.

    The Scenario Builder used to prepend EVERY case in the module's library to
    the user's generated cases — dozens of generic, unrelated "KB_VALIDATED"
    rows around one requested scenario. A case is kept only when its name /
    sub-module shares at least `min_overlap` meaningful words with the scenario
    (the same bar the document flow applies to its own starter-library
    fallback). If nothing qualifies, nothing is added."""
    wanted = _keywords(scenario_text)
    if not wanted or not isinstance(steps_data, dict):
        return {}
    out = {}
    for name, info in steps_data.items():
        if not isinstance(info, dict):
            continue
        entry_words = _keywords(name) | _keywords(info.get("sub_module", ""))
        if len(entry_words & wanted) >= min_overlap:
            out[name] = info
    return out

def summarize_published_cases(cases: list, scenario_count: int) -> dict:
    """Count the final case population, including cases added by KB reuse."""
    types = Counter()
    requirements = set()
    for case in cases:
        case_type = case.get("test_type")
        if isinstance(case_type, str):
            types[case_type] += 1
        requirement = case.get("requirement_id")
        if requirement:
            requirements.add(requirement)
    return {
        "test_cases_count": len(cases),
        "scenarios_count": scenario_count,
        "positive_count": types["Positive"],
        "negative_count": types["Validation"],
        "boundary_count": types["Boundary"],
        "security_count": types["Security"],
        "integration_count": types["Integration"],
        "reconciliation_count": types["Reconciliation"],
        "resilience_count": types["Resilience"],
        "requirements_covered": len(requirements),
    }
