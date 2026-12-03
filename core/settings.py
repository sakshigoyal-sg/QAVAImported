"""
Centralised application settings — single source of truth for all constants.

Usage:
    from core.settings import settings

    print(settings.max_file_size_mb)
    print(settings.job_expiry_seconds)

All values can be overridden via environment variables (case-insensitive).
Example: MAX_FILE_SIZE_MB=100 uvicorn app:app
"""
from __future__ import annotations

import os
from core.env import env_value
from pathlib import Path
from typing import Set

from core.version import APP_VERSION as _APP_VERSION

# ---------------------------------------------------------------------------
# Simple settings class (avoids adding pydantic-settings as a new dep while
# still providing a single, typed, importable config object).
# ---------------------------------------------------------------------------

# Wave 1 Packet 1.1 (ADR-039/049): per-domain database backend selection —
# see core/repository.py's RepositoryRouter/DatabaseDomain. "postgres" was
# added in Packet 1.4 (ADR-055) once core/repository.py's
# PostgresConnectionProvider actually implements it for the IDENTITY domain.
# Every domain still DEFAULTS to "sqlite" — DATABASE_BACKEND_IDENTITY must be
# explicitly set to "postgres" to opt in; the live app is unaffected until
# that env var is set and the process restarted.
_VALID_DATABASE_BACKENDS = {"sqlite", "postgres"}


def _load_database_backend_map() -> dict:
    m = {
        "identity":   os.environ.get("DATABASE_BACKEND_IDENTITY", "sqlite").strip().lower(),
        "jobs":       os.environ.get("DATABASE_BACKEND_JOBS", "sqlite").strip().lower(),
        "automation": os.environ.get("DATABASE_BACKEND_AUTOMATION", "sqlite").strip().lower(),
        "knowledge":  os.environ.get("DATABASE_BACKEND_KNOWLEDGE", "sqlite").strip().lower(),
        "system":     os.environ.get("DATABASE_BACKEND_SYSTEM", "sqlite").strip().lower(),
        "governance": os.environ.get("DATABASE_BACKEND_GOVERNANCE", "sqlite").strip().lower(),
    }
    bad = {k: v for k, v in m.items() if v not in _VALID_DATABASE_BACKENDS}
    if bad:
        raise ValueError(
            f"Unrecognized DATABASE_BACKEND_* value(s): {bad} — valid: {_VALID_DATABASE_BACKENDS}"
        )
    return m

class _Settings:
    # ── Paths ──────────────────────────────────────────────────────────────
    base_dir: Path = Path(__file__).parent.parent
    upload_dir: Path = base_dir / "uploads"
    output_dir: Path = base_dir / "outputs"
    data_dir: Path = base_dir / "data"
    config_dir: Path = base_dir / "config"

    # ── File limits ────────────────────────────────────────────────────────
    max_file_size_mb: int = int(os.environ.get("MAX_FILE_SIZE_MB", 150))
    video_max_file_size_mb: int = int(os.environ.get("VIDEO_MAX_FILE_SIZE_MB", 500))
    fdd_max_file_size_mb: int = int(os.environ.get("FDD_MAX_FILE_SIZE_MB", 200))

    # ── Allowed file extensions ────────────────────────────────────────────
    allowed_extensions: Set[str] = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".xlsm", ".csv", ".apk", ".zip"}
    video_allowed_extensions: Set[str] = {".mp4", ".mov", ".avi", ".mkv", ".webm"}

    _fdd_text_ext:       Set[str] = {".pdf", ".docx", ".doc", ".txt", ".md", ".xlsx", ".xls"}
    _fdd_transcript_ext: Set[str] = {".vtt", ".srt"}   # Teams/Zoom call transcripts
    _fdd_image_ext:      Set[str] = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    _fdd_video_ext:      Set[str] = {".mp4", ".mov", ".avi", ".webm", ".mkv"}
    _fdd_audio_ext:      Set[str] = {".mp3", ".wav", ".m4a"}

    @property
    def fdd_all_extensions(self) -> Set[str]:
        return (self._fdd_text_ext | self._fdd_transcript_ext | self._fdd_image_ext
                | self._fdd_video_ext | self._fdd_audio_ext)

    # ── Job store ──────────────────────────────────────────────────────────
    job_expiry_seconds: int = int(os.environ.get("JOB_EXPIRY_SECONDS", 172800))   # 2 days
    max_job_store_size: int = int(os.environ.get("MAX_JOB_STORE_SIZE", 500))
    cleanup_interval_seconds: int = int(os.environ.get("CLEANUP_INTERVAL_SECONDS", 1800))  # 30 min
    # A job that logs nothing for this long is auto-failed (its background task died).
    job_stall_seconds: int = int(os.environ.get("JOB_STALL_SECONDS", 3600))  # 1 h of silence
    # Temp upload files (uploads/<uuid>_<name>) older than this are deleted by the cleanup loop.
    upload_retention_seconds: int = int(os.environ.get("UPLOAD_RETENTION_HOURS", 24)) * 3600

    # ── Background retraining ──────────────────────────────────────────────
    retrain_interval_seconds: int = int(os.environ.get("RETRAIN_INTERVAL_SECONDS", 86400))  # 24 h

    # ── Allowed AI providers ───────────────────────────────────────────────
    allowed_providers: Set[str] = {
        "anthropic", "openai", "groq", "openrouter",
        "gemini", "oci", "cerebras", "togetherai",
    }

    # ── Cost control (P0) ─────────────────────────────────────────────────
    max_tokens_per_request: int = int(os.environ.get("MAX_TOKENS_PER_REQUEST", 8000))
    max_daily_cost_usd: float = float(os.environ.get("MAX_DAILY_COST_USD", 50.0))
    rate_limit_rpm: int = int(os.environ.get("RATE_LIMIT_RPM", 60))

    # ── Feature flags (P0) ─────────────────────────────────────────────────
    # ENABLE_AI_VALIDATION: validate LLM output schema + confidence before write/return
    # ENABLE_REDIS:         hybrid agent memory (Redis TTL cache + JSON persistence)
    enable_ai_validation: bool = os.environ.get("ENABLE_AI_VALIDATION", "false").lower() in ("1", "true", "yes")
    enable_redis: bool = os.environ.get("ENABLE_REDIS", "false").lower() in ("1", "true", "yes")
    use_new_agents: bool = os.environ.get("USE_NEW_AGENTS", "false").lower() in ("1", "true", "yes")

    # ── Debate mode (P1) ───────────────────────────────────────────────────
    # ENABLE_DEBATE_MODE: call N providers in parallel, cross-critique, synthesize
    # DEBATE_PROVIDERS:   comma-separated providers to add as debate participants
    #                     e.g. "groq,openai"  (primary provider is always included)
    enable_debate_mode: bool = os.environ.get("ENABLE_DEBATE_MODE", "false").lower() in ("1", "true", "yes")
    debate_providers: str = os.environ.get("DEBATE_PROVIDERS", "groq")

    # ── Navigation Resolver (additive, upstream of test generation) ─────────
    # ENABLE_NAV_RESOLVER: resolve+verify Oracle Fusion Redwood navigation via
    # retrieval (core/nav_resolver.py) before generation, instead of letting
    # the generator invent navigation from general model knowledge. Off by
    # default — doubles LLM calls per chunk when on. See
    # .claude/plans/crystalline-drifting-sloth.md.
    enable_nav_resolver: bool = os.environ.get("ENABLE_NAV_RESOLVER", "false").lower() in ("1", "true", "yes")
    # Wave 3 Packet 1A (ADR-076): fail-closed kb_tc_index retrieval gating.
    # Default false (Stage A — schema/service ship inert). Only set true
    # after scripts/backfill_kb_eligibility.py's dry-run shows zero
    # regression and the apply has been run — the app refuses to start
    # (see app.py's lifespan()) if this is true but
    # core.kb_eligibility.check_eligibility_readiness() is not ready. This
    # is the ALL-MODULE ("global") enforcement mode — still requires
    # repository-wide readiness. See kb_eligibility_enforced_modules below
    # for the narrower, per-module mode that doesn't require every other
    # module to be classified first.
    enforce_kb_eligibility: bool = os.environ.get("ENFORCE_KB_ELIGIBILITY", "false").lower() in ("1", "true", "yes")
    # Wave 3 Packet 1A operationalization: module-scoped enforcement.
    # KB_ELIGIBILITY_ENFORCED_MODULES="Transportation Management,Some Other Module"
    # — raw operator-typed names (any casing/known alias; canonicalized at
    # read time via core/kb_eligibility.py::resolve_canonical_module()
    # against data/oracle_module_registry.json, same alias_index this repo
    # already uses elsewhere — never a hardcoded module list here). Ignored
    # entirely when enforce_kb_eligibility (global) is true, since global
    # already covers every module. app.py's lifespan() refuses to start if
    # any listed module isn't module-level ready (zero PENDING_REVIEW rows
    # for that module) — same fail-closed posture as the global gate, just
    # scoped narrower.
    kb_eligibility_enforced_modules: list = [
        m.strip() for m in os.environ.get("KB_ELIGIBILITY_ENFORCED_MODULES", "").split(",") if m.strip()
    ]

    # ── Testing Evidence & Execution Foundation (Phase 4) ───────────────────
    # ENABLE_EVIDENCE_ENGINE: deterministic evidence-status queries + project
    #   attention queue (core/evidence_engine.py). Read-only, no LLM calls —
    #   safe on by default.
    # ENABLE_FUSION_EXECUTION: the real Playwright-driven Oracle Fusion
    #   execution adapter (automation/). Off by default — Playwright is
    #   imported lazily only when this is true, so the base install never
    #   requires it.
    # ENABLE_EVIDENCE_AI_SUMMARY: optional LLM narration layer over already-
    #   assembled deterministic findings (core/evidence_explainer.py) — never
    #   alters status/classification/ordering, narration only. Off by default.
    enable_evidence_engine: bool = os.environ.get("ENABLE_EVIDENCE_ENGINE", "true").lower() in ("1", "true", "yes")
    enable_fusion_execution: bool = os.environ.get("ENABLE_FUSION_EXECUTION", "false").lower() in ("1", "true", "yes")
    enable_evidence_ai_summary: bool = os.environ.get("ENABLE_EVIDENCE_AI_SUMMARY", "false").lower() in ("1", "true", "yes")

    # ── Quarterly Release Cycle pilot (2026-09-27, core/release_cycle.py) ───
    # ENABLE_RELEASE_CYCLE gates the whole feature off by default. Even when
    # on, RELEASE_CYCLE_PILOT_PROJECT_IDS (comma-separated project ids) must
    # also list a project before it sees anything — every project not on the
    # list gets exactly today's behavior, unchanged.
    enable_release_cycle: bool = os.environ.get("ENABLE_RELEASE_CYCLE", "false").lower() in ("1", "true", "yes")
    release_cycle_pilot_project_ids: set = {
        int(p) for p in os.environ.get("RELEASE_CYCLE_PILOT_PROJECT_IDS", "").split(",") if p.strip().isdigit()
    }

    # ── Execution webhook security (Wave 0 / Packet 0.1 v2, ADR-047) ────────
    # Per-source secrets live in the webhook_sources DB table (provisioned via
    # scripts/create_webhook_source.py), not a single global env-var secret —
    # authorization (which project/provider a signature is valid for) comes
    # from that row, never from the request. HMAC-over-raw-body was chosen
    # over mTLS because it doesn't require client-certificate infrastructure;
    # this is a first-version *custom-runner protocol* — no verified
    # compatibility claim is made for Jira Xray/Zephyr Scale/qTest's own
    # signed-webhook conventions, which may differ and would need their own
    # source-specific adapters, not assumed compatible with this one.
    execution_webhook_timestamp_tolerance_seconds: int = int(
        os.environ.get("EXECUTION_WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS", 300)
    )
    execution_webhook_max_body_bytes: int = int(
        os.environ.get("EXECUTION_WEBHOOK_MAX_BODY_BYTES", 65536)
    )
    execution_webhook_rate_limit_per_minute: int = int(
        os.environ.get("EXECUTION_WEBHOOK_RATE_LIMIT_PER_MINUTE", 60)
    )
    execution_webhook_secret_rotation_grace_seconds: int = int(
        os.environ.get("EXECUTION_WEBHOOK_SECRET_ROTATION_GRACE_SECONDS", 86400)
    )
    execution_webhook_stale_processing_seconds: int = int(
        os.environ.get("EXECUTION_WEBHOOK_STALE_PROCESSING_SECONDS", 300)
    )

    # ── Database backend (Wave 1 Packet 1.1, ADR-039/049) ────────────────────
    # Per-domain, not a single global flag — see core/repository.py's
    # RepositoryRouter/DatabaseDomain docstrings for why. Every domain is
    # "sqlite" today; keyed by DatabaseDomain.value ("identity", "jobs",
    # "automation", "knowledge", "system"). Evaluated once at class-body
    # (import) time, same as every other setting here — an unrecognized
    # value raises ValueError immediately on import, not on first query.
    database_backend_map: dict = _load_database_backend_map()

    # ── Durable job envelope (Wave 1 Packet 1.5, ADR-056) ───────────────────
    # Off by default — core/job_queue.py's PostgreSQL-backed job envelope
    # (creation + terminal-state bookkeeping + startup orphan recovery) is
    # additive and best-effort; JOB_STORE (app.py) remains the only source
    # of truth for a job's live progress either way. Only meaningful once
    # DATABASE_BACKEND_IDENTITY=postgres-style PostgreSQL access is already
    # configured (POSTGRES_* env vars) — see core/job_queue.py.
    enable_durable_job_queue: bool = os.environ.get("ENABLE_DURABLE_JOB_QUEUE", "false").lower() in ("1", "true", "yes")

    # Wave 2 Packet 2.2 (ADR-043/060): gates core/capability_gate.py's
    # environment-ceiling enforcement in app.py::run_execution_job. Default
    # false — no environment_profiles rows exist yet for any live project
    # (existing demo1/demo2 data pre-dates this table), so enforcing the
    # gate before any profile has been created/seeded would reject every
    # real execution and break current users. Turn on only after profiles
    # are seeded for the projects that need real automation execution.
    enable_environment_capability_gate: bool = os.environ.get("ENABLE_ENVIRONMENT_CAPABILITY_GATE", "false").lower() in ("1", "true", "yes")

    # Wave 2 Packet 2.6 (ADR-042/062): gates core/evidence_service.py's
    # PostgreSQL evidence-metadata writes from automation/runner.py. Default
    # false — this table (Packet 1.6) has zero producers wired anywhere in
    # the live app before this packet; execution_steps' existing
    # screenshot_path/trace_path/log_path columns remain the durable record
    # either way, so turning this on is additive, never a dependency.
    enable_evidence_metadata_service: bool = os.environ.get("ENABLE_EVIDENCE_METADATA_SERVICE", "false").lower() in ("1", "true", "yes")

    # Wave 2 Packet 2.5 (ADR-063): gates core/assurance_engine.py's
    # PostgreSQL-backed canonical assurance state machine. Default false —
    # no route calls this module yet in this packet's scope (rewiring
    # core/readiness_engine.py/export builders to consume it is deliberate
    # follow-on work, not done in this packet — see that module's docstring).
    enable_assurance_state_machine: bool = os.environ.get("ENABLE_ASSURANCE_STATE_MACHINE", "false").lower() in ("1", "true", "yes")

    # ── CORS ───────────────────────────────────────────────────────────────
    @property
    def allowed_origins(self) -> list[str]:
        raw = os.environ.get(
            "ALLOWED_ORIGINS",
            "http://localhost:8000,http://127.0.0.1:8000",
        )
        return [o.strip() for o in raw.split(",") if o.strip()]

    # ── Environment ────────────────────────────────────────────────────────
    @property
    def env(self) -> str:
        return env_value("development")

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def api_docs_enabled(self) -> bool:
        """Swagger, ReDoc and /openapi.json list every route (admin, config-platform
        and Studio ones included) to anonymous callers. On in development, off in
        production unless ENABLE_API_DOCS=true is set explicitly."""
        flag = os.environ.get("ENABLE_API_DOCS", "").strip().lower()
        if flag:
            return flag in ("1", "true", "yes")
        return not self.is_production

    # ── Application metadata ───────────────────────────────────────────────
    # OPS-027: the VERSION file is the single source of truth (core/version.py).
    app_version: str = _APP_VERSION
    app_title: str = "InfoBeans QAVA"
    app_description: str = (
        "AI-powered test case generation and release impact analysis "
        "for Oracle Fusion Cloud"
    )

    def __repr__(self) -> str:
        return (
            f"<Settings env={self.env} max_file_size_mb={self.max_file_size_mb} "
            f"job_expiry={self.job_expiry_seconds}s>"
        )


settings = _Settings()
