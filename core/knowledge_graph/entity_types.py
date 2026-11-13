from enum import Enum


class EntityType(str, Enum):
    MODULE       = "module"        # Oracle Fusion module (e.g. General Ledger)
    PROCESS      = "process"       # Business process (e.g. Period Close)
    TEST_CASE    = "test_case"     # Individual test case
    REQUIREMENT  = "requirement"   # Functional requirement
    RELEASE      = "release"       # Oracle release (e.g. 26A, 26B)
    CHANGE       = "change"        # A specific change in a release
    AI_AGENT     = "ai_agent"      # Oracle AI agent (e.g. Ledger Agent)
    INTEGRATION  = "integration"   # System integration point (OIC flow, REST API)
    KB_ENTRY     = "kb_entry"      # Knowledge base entry
    E2E_SCENARIO = "e2e_scenario"  # End-to-end test scenario
    EXECUTION_RUN = "execution_run"  # One automated test-execution run (Phase 4)
    # Configuration execution platform (2026-11-01) — project-scoped
    DOCUMENT        = "document"         # customer design document (FDD/TDD/KDD), one version
    CONFIG_ITEM     = "config_item"      # one Fusion setup object/field a requirement specifies
    CONFIG_CHANGE   = "config_change"    # one change request
    CONFIG_SNAPSHOT = "config_snapshot"  # one Fusion configuration read
    ENVIRONMENT     = "environment"      # one Fusion pod registered for a project
    VERIFICATION_CHECK = "verification_check"  # one recorded check (core/verification_status.py)
