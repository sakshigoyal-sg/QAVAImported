"""AI Output Validation — feature-flagged via ENABLE_AI_VALIDATION env var."""
from .validator import validate_test_output, validate_impact_output, validate_kb_entry, ValidationResult

__all__ = [
    "validate_test_output",
    "validate_impact_output",
    "validate_kb_entry",
    "ValidationResult",
]
