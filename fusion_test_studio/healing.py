"""Governed self-healing decisions; healing never overwrites locator history."""

from dataclasses import dataclass, field
from typing import Callable, List, Optional

from .contracts import LocatorCandidate, SENSITIVE_ACTIONS
from .locators import locator_score


@dataclass(frozen=True)
class HealingProposal:
    step_id: str
    failed_locator: str
    candidate: LocatorCandidate
    confidence: float
    disposition: str
    may_continue_this_run: bool
    requires_human_review: bool
    reason: str
    # Audit context only -- never influences the disposition/confidence
    # decision above. Optional/defaulted so every pre-existing constructor
    # call (tests, api.py's reconstruction from a stored dict) keeps working.
    page_url: str = ""
    ancestor_context: List[str] = field(default_factory=list)


def propose_healing(step_id: str, action: str, failed_locator: str,
                    candidates: List[LocatorCandidate], production_environment: bool = False,
                    scorer: Optional[Callable[[LocatorCandidate], float]] = None,
                    page_url: str = "", ancestor_context: Optional[List[str]] = None) -> HealingProposal:
    """scorer defaults to locators.locator_score (unchanged behavior for every
    existing caller). A caller doing context-aware rediscovery ranking (see
    browser_agent.py's _attempt_healing) may pass locators.locator_score_with_context
    bound to the specific recorded/current ancestor context via functools.partial
    -- ancestor context still only ever breaks ties within the same governed
    thresholds below, it never bypasses them. page_url/ancestor_context here are
    purely audit context attached to the returned proposal for human review (e.g.
    the Healing Centre UI) -- never read back into the decision itself."""
    if not candidates:
        raise ValueError("healing requires at least one candidate")
    scorer = scorer or locator_score
    ranked = sorted(candidates, key=scorer, reverse=True)
    best = ranked[0]
    confidence = scorer(best)
    sensitive = action in SENSITIVE_ACTIONS
    if sensitive or production_environment:
        disposition = "REVIEW_REQUIRED"
        may_continue = False
        reason = "sensitive action or production environment requires human confirmation"
    elif confidence >= 0.95 and best.match_count == 1:
        disposition = "RUNTIME_RECOVERY"
        may_continue = True
        reason = "unique, very-high-confidence candidate may be used for this run only"
    elif confidence >= 0.80:
        disposition = "REVIEW_REQUIRED"
        may_continue = False
        reason = "candidate is plausible but must be reviewed before use"
    else:
        disposition = "REJECTED_LOW_CONFIDENCE"
        may_continue = False
        reason = "candidate confidence is below the governed threshold"
    return HealingProposal(
        step_id, failed_locator, best, confidence, disposition, may_continue,
        True, reason, page_url, list(ancestor_context or []),
    )

