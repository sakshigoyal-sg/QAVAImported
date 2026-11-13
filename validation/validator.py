"""
AI Output Validator — schema + confidence gate.

Feature flag: ENABLE_AI_VALIDATION (default: false)

Usage:
    result = validate_test_output(raw_result)
    if not result.valid:
        logger.warning("Validation failed: %s", result.errors)
        return result.fallback   # never raises

All validators return ValidationResult. They are no-ops when the flag is off.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any, Optional

from .hallucination_detector import detect_hallucinations

logger = logging.getLogger(__name__)

# ── Feature flag ───────────────────────────────────────────────────────────────

def _enabled() -> bool:
    return os.environ.get("ENABLE_AI_VALIDATION", "false").lower() in ("1", "true", "yes")

def _confidence_threshold() -> float:
    return float(os.environ.get("AI_VALIDATION_CONFIDENCE", "0.7"))


# ── Result dataclass ───────────────────────────────────────────────────────────

@dataclass
class ValidationResult:
    valid: bool
    confidence: float
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fallback: Optional[Any] = None  # returned instead of raising when invalid


# ── Internal helpers ───────────────────────────────────────────────────────────

def _require_keys(data: dict, keys: list[str], label: str) -> list[str]:
    return [f"[{label}] Missing required key: {k!r}" for k in keys if k not in data]


def _score_test_output(result: dict) -> float:
    """Heuristic confidence 0–1 for test generation output."""
    score = 1.0
    tcs = result.get("test_cases") or []
    if not tcs:
        return 0.0
    avg_steps = sum(len(tc.get("steps") or []) for tc in tcs) / len(tcs)
    if avg_steps < 3:
        score -= 0.3
    elif avg_steps < 6:
        score -= 0.1
    has_types = all(tc.get("test_type") for tc in tcs)
    if not has_types:
        score -= 0.15
    coverage = result.get("coverage_report") or {}
    if not coverage:
        score -= 0.1
    return max(0.0, min(1.0, score))


def _score_impact_output(result: dict) -> float:
    """Heuristic confidence 0–1 for impact analysis output."""
    score = 1.0
    modules = result.get("impacted_modules") or []
    if not modules:
        return 0.0
    has_severity = all(m.get("severity") for m in modules)
    if not has_severity:
        score -= 0.2
    if result.get("risk_score", 0) == 0:
        score -= 0.15
    if not result.get("executive_summary"):
        score -= 0.1
    return max(0.0, min(1.0, score))


# ── Public validators ──────────────────────────────────────────────────────────

def validate_test_output(result: dict) -> ValidationResult:
    """Gate test generation output. Returns ValidationResult (never raises)."""
    if not _enabled():
        return ValidationResult(valid=True, confidence=1.0)
    try:
        return _validate_test_output(result)
    except Exception as exc:   # the module contract: validation never crashes the job
        # It used to: _score_test_output / detect_hallucinations call .get() on
        # every test case and impact module, so one malformed entry raised an
        # AttributeError out of generate_test_cases() AFTER all the LLM spend.
        logger.warning("[Validator] test_output check could not run (%s) — passing output through", exc)
        return ValidationResult(valid=True, confidence=0.0,
                                warnings=[f"Validation could not be completed: {type(exc).__name__}"])


def _validate_test_output(result: dict) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    # Schema check
    errors += _require_keys(result, ["test_cases", "test_scenarios", "generation_stats"], "test_output")

    # Hallucination check
    for field_path, reason in detect_hallucinations(result, context="test_generation"):
        warnings.append(f"Hallucination signal [{field_path}]: {reason}")

    # Confidence score
    confidence = _score_test_output(result)
    threshold = _confidence_threshold()
    if confidence < threshold:
        errors.append(f"Confidence {confidence:.2f} below threshold {threshold}")

    valid = len(errors) == 0
    if not valid:
        logger.warning("[Validator] test_output FAILED — errors=%s", errors)
    elif warnings:
        logger.info("[Validator] test_output OK with warnings: %s", warnings)

    fallback = result if not valid else None  # pass through on failure (don't crash)
    return ValidationResult(valid=valid, confidence=confidence, errors=errors,
                            warnings=warnings, fallback=fallback)


def validate_impact_output(result: dict) -> ValidationResult:
    """Gate impact analysis output. Returns ValidationResult (never raises)."""
    if not _enabled():
        return ValidationResult(valid=True, confidence=1.0)
    try:
        return _validate_impact_output(result)
    except Exception as exc:
        logger.warning("[Validator] impact_output check could not run (%s) — passing output through", exc)
        return ValidationResult(valid=True, confidence=0.0,
                                warnings=[f"Validation could not be completed: {type(exc).__name__}"])


def _validate_impact_output(result: dict) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    errors += _require_keys(result, ["impacted_modules", "risk_score", "executive_summary"], "impact_output")

    for field_path, reason in detect_hallucinations(result, context="impact_analysis"):
        warnings.append(f"Hallucination signal [{field_path}]: {reason}")

    confidence = _score_impact_output(result)
    threshold = _confidence_threshold()
    if confidence < threshold:
        errors.append(f"Confidence {confidence:.2f} below threshold {threshold}")

    valid = len(errors) == 0
    if not valid:
        logger.warning("[Validator] impact_output FAILED — errors=%s", errors)
    elif warnings:
        logger.info("[Validator] impact_output OK with warnings: %s", warnings)

    fallback = result if not valid else None
    return ValidationResult(valid=valid, confidence=confidence, errors=errors,
                            warnings=warnings, fallback=fallback)


def validate_kb_entry(entry: dict) -> ValidationResult:
    """Gate KB writes. Returns ValidationResult (never raises)."""
    if not _enabled():
        return ValidationResult(valid=True, confidence=1.0)

    errors: list[str] = []
    errors += _require_keys(entry, ["kb_id", "entry_type", "created_at"], "kb_entry")

    meta = entry.get("meta") or {}
    if not meta.get("module"):
        errors.append("[kb_entry] meta.module is empty")

    # KB entries don't have a heuristic confidence score — binary schema check
    confidence = 0.0 if errors else 1.0
    valid = len(errors) == 0

    if not valid:
        logger.warning("[Validator] kb_entry BLOCKED — errors=%s", errors)

    return ValidationResult(valid=valid, confidence=confidence, errors=errors)
