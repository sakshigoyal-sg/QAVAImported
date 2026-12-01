"""
Oracle Autonomous Agent — CLI Launcher
Continuously monitors InfoBeans QAVA, evaluates test quality,
ingests Oracle Fusion / OIC knowledge, and self-improves via training.

Usage:
  python run_agent.py                                # one-shot run
  python run_agent.py --schedule 30                  # run every 30 minutes
  python run_agent.py --manager                      # one-shot run using ManagerAgent (orchestrated sub-agents)
  python run_agent.py --manager --schedule 30        # ManagerAgent on a recurring schedule
  python run_agent.py --ingest-url <url>             # ingest a URL then exit
  python run_agent.py --ingest-text                  # ingest pasted text (stdin) then exit
  python run_agent.py --ingest-file <path>           # ingest a file (PDF/Excel/Word/video)
  python run_agent.py --ingest-dir <dir>             # ingest all files in a directory
  python run_agent.py --review-config <path>         # parse & review a config workbook
  python run_agent.py --generate-config-tests <path> # generate test cases from config workbook
  python run_agent.py --impact-analysis <path>       # release impact analysis on config workbook
  python run_agent.py --diff-configs <old> <new>     # diff two config workbook versions
  python run_agent.py --report                       # print latest insights report then exit
  python run_agent.py --status                       # print agent memory stats then exit

Agent memory namespace (SEC-070):
  --project <id>       read/write only that project's agent memory
  --platform-global    the platform-global namespace (operational stats, Oracle reference
                       knowledge); this is also the default when neither flag is given
  Commands that store customer-derived content (--ingest-file, --ingest-dir, --ingest-text,
  --review-config) refuse to run until one of the two flags is given explicitly.
"""

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root
load_dotenv(Path(__file__).parent / ".env")

# ── Logging ────────────────────────────────────────────────────────────────────
Path("agent_memory").mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("agent_memory/agent.log", mode="a"),
    ],
)
# Quieten noisy libraries
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("anthropic").setLevel(logging.WARNING)
logger = logging.getLogger("run_agent")


_DEFAULT_MODELS = {
    "anthropic":  "claude-opus-4-6",
    "gemini":     "gemini-2.0-flash",
    "groq":       "openai/gpt-oss-120b",  # llama-3.3-70b-versatile retired from Groq's catalog (2026-09-27)
    "openrouter": "google/gemma-4-31b-it:free",
    "openai":     "gpt-4o",
    "cerebras":   "gpt-oss-120b",
    "togetherai": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
}

_API_KEY_ENV = {
    "anthropic":  "ANTHROPIC_API_KEY",
    "gemini":     "GOOGLE_API_KEY",
    "groq":       "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "openai":     "OPENAI_API_KEY",
    "cerebras":   "CEREBRAS_API_KEY",
    "togetherai": "TOGETHER_API_KEY",
}

# Priority order for auto-cascade mode
_CASCADE_ORDER = ["anthropic", "gemini", "groq", "cerebras", "openrouter"]


def _get_config() -> dict:
    """Load config from environment variables."""
    provider = os.getenv("AGENT_PROVIDER", "anthropic").lower()
    cfg = {
        "portal_url":       os.getenv("PORTAL_URL", "http://localhost:8000"),
        "portal_email":     os.getenv("AGENT_PORTAL_EMAIL", ""),
        "portal_password":  os.getenv("AGENT_PORTAL_PASSWORD", ""),
        "provider":         provider,
        "model":            os.getenv("AGENT_MODEL", ""),
        "memory_dir":       os.getenv("AGENT_MEMORY_DIR", "agent_memory"),
        "interval_minutes": int(os.getenv("AGENT_RUN_INTERVAL_MIN", "30")),
        "api_key":          "",
    }
    missing = []
    if not cfg["portal_email"]:
        missing.append("AGENT_PORTAL_EMAIL")
    if not cfg["portal_password"]:
        missing.append("AGENT_PORTAL_PASSWORD")

    if provider != "auto":
        key_env = _API_KEY_ENV.get(provider, "ANTHROPIC_API_KEY")
        cfg["api_key"] = os.getenv(key_env, "")
        if not cfg["api_key"]:
            missing.append(key_env)
        if not cfg["model"]:
            cfg["model"] = _DEFAULT_MODELS.get(provider, "claude-opus-4-6")

    if missing:
        logger.error("Missing required env vars: %s", ", ".join(missing))
        sys.exit(1)

    if provider == "auto":
        logger.info("Agent provider: auto-cascade %s", " → ".join(_CASCADE_ORDER))
    else:
        logger.info("Agent provider: %s | model: %s", provider, cfg["model"])
    return cfg


def _build_agent(cfg: dict, provider=None, api_key=None, model=None):
    from agent.agent import OracleAgent
    p = provider or cfg["provider"]
    k = api_key or cfg["api_key"]
    m = model or cfg["model"] or _DEFAULT_MODELS.get(p, "claude-opus-4-6")
    return OracleAgent(
        portal_url=cfg["portal_url"],
        portal_email=cfg["portal_email"],
        portal_password=cfg["portal_password"],
        api_key=k,
        model=m,
        provider=p,
        memory_dir=cfg["memory_dir"],
        memory_scope=cfg.get("memory_scope"),
    )


def _build_manager_agent(cfg: dict, provider=None, api_key=None, model=None):
    """Build a ManagerAgent from the loaded config (mirrors _build_agent)."""
    from agent.manager_agent import ManagerAgent
    p = provider or cfg["provider"]
    k = api_key or cfg["api_key"]
    m = model or cfg["model"] or _DEFAULT_MODELS.get(p, "claude-opus-4-6")
    return ManagerAgent(
        portal_url=cfg["portal_url"],
        portal_email=cfg["portal_email"],
        portal_password=cfg["portal_password"],
        api_key=k,
        model=m,
        provider=p,
        memory_dir=cfg["memory_dir"],
        memory_scope=cfg.get("memory_scope"),
    )


def _open_memory(cfg: dict):
    """AgentMemory in the namespace the operator declared (default: platform-global)."""
    from agent.memory import AgentMemory
    return AgentMemory(memory_dir=cfg["memory_dir"], scope=cfg.get("memory_scope"))


# Commands whose output is customer-derived (local files, pasted text, config
# workbooks): they must not silently land in the platform-global namespace.
_EXPLICIT_SCOPE_COMMANDS = ("ingest_file", "ingest_dir", "ingest_text", "review_config")


def resolve_memory_scope(args) -> tuple:
    """Return (MemoryScope, error_message_or_None) for parsed CLI args.

    --project <id> -> that project's namespace; --platform-global -> global;
    neither -> global, except for _EXPLICIT_SCOPE_COMMANDS, which get an error.
    The CLI runs as an operator with direct filesystem access, so the project id is
    format-validated here; it is not checked against a portal user's visibility."""
    from agent.memory import MemoryScope, MemoryScopeError
    project = getattr(args, "project", None)
    platform_global = bool(getattr(args, "platform_global", False))
    if project is not None and platform_global:
        return None, "--project and --platform-global are mutually exclusive"
    if project is not None:
        try:
            return MemoryScope.project(project), None
        except MemoryScopeError as e:
            return None, str(e)
    if not platform_global:
        needs = [c for c in _EXPLICIT_SCOPE_COMMANDS if getattr(args, c, None)]
        if needs:
            flag = "--" + needs[0].replace("_", "-")
            return None, (
                f"{flag} stores customer-derived content in agent memory: pass "
                "--project <id> (that project's namespace) or --platform-global explicitly"
            )
    return MemoryScope.global_(), None


def _cascade_providers(cfg: dict) -> list:
    """Return list of (provider, api_key, model) for available providers in priority order."""
    result = []
    for p in _CASCADE_ORDER:
        key = os.getenv(_API_KEY_ENV[p], "").strip()
        if key:
            m = _DEFAULT_MODELS[p]
            result.append((p, key, m))
            logger.debug("Cascade: %s available (model: %s)", p, m)
        else:
            logger.debug("Cascade: %s skipped (no API key)", p)
    if not result:
        logger.error("No API keys found for any provider. Set at least one of: %s",
                     ", ".join(_API_KEY_ENV[p] for p in _CASCADE_ORDER))
        sys.exit(1)
    return result


async def _run_cascade_once(cfg: dict) -> dict:
    """Try each provider in priority order; return first success."""
    providers = _cascade_providers(cfg)
    last_error = None
    for provider, api_key, model in providers:
        logger.info("[Cascade] Trying provider: %s (model: %s)", provider, model)
        try:
            agent = _build_agent(cfg, provider=provider, api_key=api_key, model=model)
            result = await agent.run_once()
            logger.info("[Cascade] Success with provider: %s", provider)
            result["provider_used"] = provider
            return result
        except Exception as e:
            last_error = e
            logger.warning("[Cascade] Provider %s failed: %s — trying next", provider, e)
    raise RuntimeError(f"All providers failed. Last error: {last_error}")


# ── Commands ───────────────────────────────────────────────────────────────────

async def cmd_run_once(cfg: dict):
    """Run one monitoring cycle."""
    logger.info("=== Oracle Agent: Single Run ===")
    if cfg["provider"] == "auto":
        result = await _run_cascade_once(cfg)
    else:
        agent = _build_agent(cfg)
        result = await agent.run_once()
    print("\n" + "=" * 60)
    print("Agent Run Complete")
    print("=" * 60)
    if result.get("provider_used"):
        print(f"  Provider     : {result['provider_used']}")
    print(f"  Status       : {result.get('status')}")
    print(f"  Jobs Analysed: {result.get('jobs_analysed', 0)}")
    print(f"  Improvements : {result.get('improvements', 0)}")
    print(f"  Iterations   : {result.get('iterations', 0)}")
    print(f"  Elapsed      : {result.get('elapsed_seconds', 0)}s")
    print()
    if result.get("final_message"):
        print("Agent Report:")
        print("-" * 60)
        print(result["final_message"])


async def cmd_run_manager_once(cfg: dict):
    """Run one monitoring cycle using the ManagerAgent (orchestrated sub-agents)."""
    logger.info("=== Oracle Agent: Manager Mode — Single Run ===")
    manager = _build_manager_agent(cfg)
    result = await manager.run_once()

    print("\n" + "=" * 60)
    print("ManagerAgent Run Complete")
    print("=" * 60)
    print(f"  Status       : {result.get('status')}")
    print(f"  Elapsed      : {result.get('elapsed_seconds', 0)}s")
    print()
    print("Sub-agent Summary:")
    print("-" * 60)
    for agent_name, summary in result.get("agents", {}).items():
        print(
            f"  {agent_name:<12} status={summary.get('status'):<15} "
            f"iterations={summary.get('iterations', 0):>2}  "
            f"tool_calls={summary.get('tool_calls_made', 0):>2}"
        )
    print()
    if result.get("report"):
        print("Insights Report:")
        print("-" * 60)
        print(result["report"])


async def cmd_schedule(cfg: dict, interval_minutes: int):
    """Run on a recurring schedule, cycling through providers on failure."""
    logger.info("=== Oracle Agent: Scheduled Mode (every %d min) ===", interval_minutes)
    if cfg["provider"] == "auto":
        logger.info("[Cascade] Provider order: %s", " → ".join(_CASCADE_ORDER))
        run_count = 0
        while True:
            run_count += 1
            logger.info("[Cascade] === Scheduled run #%d ===", run_count)
            try:
                result = await _run_cascade_once(cfg)
                logger.info("[Cascade] Run #%d done — provider=%s jobs=%d improvements=%d elapsed=%ss",
                            run_count, result.get("provider_used"), result.get("jobs_analysed", 0),
                            result.get("improvements", 0), result.get("elapsed_seconds", 0))
            except Exception as e:
                logger.exception("[Cascade] Run #%d: all providers failed: %s", run_count, e)
            await asyncio.sleep(interval_minutes * 60)
    else:
        agent = _build_agent(cfg)
        await agent.run_scheduled(interval_minutes=interval_minutes)


async def cmd_ingest_url(cfg: dict, url: str, module: str = "", upload_to_kb: bool = False):
    """Fetch and ingest a URL."""
    agent = _build_agent(cfg)
    logger.info("Ingesting URL: %s (module=%s)", url, module or "auto-detect")
    result = await agent.ingest_url(url, module=module, upload_to_kb=upload_to_kb)
    print(json.dumps(result, indent=2))


async def cmd_ingest_text(cfg: dict, module: str = ""):
    """Read text from stdin and ingest it."""
    agent = _build_agent(cfg)
    print("Paste Oracle Fusion / OIC content below, then press Ctrl+D (EOF):")
    print("-" * 60)
    try:
        text = sys.stdin.read()
    except KeyboardInterrupt:
        print("\nAborted.")
        return
    if not text.strip():
        print("No content provided.")
        return
    title = (await asyncio.to_thread(input, "Enter a title for this knowledge entry: ")).strip() or "Manual Oracle Knowledge"
    if not module:
        module = (await asyncio.to_thread(input, "Module (P2P/O2C/HCM/SCM/Finance/OIC/Security/general): ")).strip() or "general"
    result = await agent.ingest_text(text, title=title, module=module)
    print(json.dumps(result, indent=2))


async def cmd_ingest_file(cfg: dict, path: str, module: str = ""):
    """Ingest a single PDF, Excel, Word, or video file."""
    from pathlib import Path as _Path
    from agent.knowledge_ingester import KnowledgeIngester
    p = _Path(path)
    if not p.exists():
        print(f"Error: File not found: {path}")
        return
    memory = _open_memory(cfg)
    ingester = KnowledgeIngester(memory, None)
    logger.info("Ingesting file: %s (module=%s)", p.name, module or "auto-detect")
    result = await ingester.ingest_file(str(p), module=module)
    print(json.dumps(result, indent=2))
    if result.get("success"):
        print(f"\n✓ Ingested: {result.get('facts_added',0)} facts, "
              f"{result.get('practices_added',0)} practices "
              f"(module: {result.get('module','?')})")


async def cmd_ingest_dir(cfg: dict, directory: str, module: str = ""):
    """Ingest all supported files from a directory recursively."""
    from pathlib import Path as _Path
    from agent.knowledge_ingester import KnowledgeIngester
    supported = {".pdf", ".xlsx", ".xls", ".docx", ".doc", ".mp4", ".mov", ".avi", ".mkv"}
    d = _Path(directory)
    if not d.exists():
        print(f"Error: Directory not found: {directory}")
        return
    files = [f for f in d.rglob("*") if f.suffix.lower() in supported]
    if not files:
        print(f"No supported files found in {directory}")
        print(f"Supported types: {', '.join(sorted(supported))}")
        return
    print(f"Found {len(files)} files to ingest...")
    memory = _open_memory(cfg)
    ingester = KnowledgeIngester(memory, None)
    total_facts = 0
    total_practices = 0
    failed = []
    for f in files:
        result = await ingester.ingest_file(str(f), module=module)
        if result.get("success"):
            facts = result.get("facts_added", 0)
            practices = result.get("practices_added", 0)
            total_facts += facts
            total_practices += practices
            print(f"  ✓ {f.name:<50} {facts:>3} facts  {practices:>3} practices  [{result.get('module','?')}]")
        else:
            failed.append(f.name)
            print(f"  ✗ {f.name:<50} {result.get('error','unknown error')}")
    print(f"\n{'='*60}")
    print(f"Ingestion complete:")
    print(f"  Files processed : {len(files) - len(failed)}/{len(files)}")
    print(f"  Total facts     : {total_facts}")
    print(f"  Total practices : {total_practices}")
    if failed:
        print(f"  Failed          : {', '.join(failed)}")
    print(f"{'='*60}")


async def cmd_review_config(cfg: dict, path: str, module: str = "", release_notes: str = ""):
    """Parse and review an Oracle Fusion config workbook."""
    from pathlib import Path as _Path
    from agent.config_workbook_reviewer import ConfigWorkbookReviewer

    p = _Path(path)
    if not p.exists():
        print(f"Error: File not found: {path}")
        return

    memory = _open_memory(cfg)
    reviewer = ConfigWorkbookReviewer(memory)

    print(f"Parsing config workbook: {p.name} ...")
    workbook_data = reviewer.parse_workbook(str(p))
    if not workbook_data.get("success"):
        print(f"Error: {workbook_data.get('error')}")
        return

    detected_module = module or workbook_data.get("module_detected", "General")
    workbook_data["module_detected"] = detected_module

    print(f"Module detected: {detected_module}")
    print(f"Config items found: {workbook_data.get('config_items_count', 0)}")
    print(f"Is config workbook: {workbook_data.get('is_config_workbook')}")

    validation = reviewer.validate_completeness(workbook_data)
    impact = reviewer.analyze_release_impact(workbook_data, release_notes=release_notes) if release_notes else None
    report = reviewer.build_config_report(workbook_data, validation=validation, impact=impact)

    print("\n" + report)

    # Persist to memory — project namespaces only (agent/memory.py refuses global).
    from agent.memory import MemoryScopeError
    try:
        memory.store_config_workbook(
            filename=p.name,
            module=detected_module,
            summary={
                "config_items_count": workbook_data.get("config_items_count", 0),
                "completeness_score": validation.get("completeness_score", 0),
                "tbd_count": validation.get("tbd_count", 0),
                "high_risk_tbd_count": validation.get("high_risk_tbd_count", 0),
                "sheet_names": workbook_data.get("sheet_names", []),
            },
        )
    except MemoryScopeError as e:
        print(f"\nNot stored in agent memory: {e}")
        return
    print(f"\n✓ Config workbook review stored in agent memory ({memory.scope.namespace}).")


async def cmd_generate_config_tests(cfg: dict, path: str, module: str = "", output: str = ""):
    """Generate test cases from a config workbook and save to JSON."""
    from pathlib import Path as _Path
    from agent.config_workbook_reviewer import ConfigWorkbookReviewer

    p = _Path(path)
    if not p.exists():
        print(f"Error: File not found: {path}")
        return

    memory = _open_memory(cfg)
    reviewer = ConfigWorkbookReviewer(memory)
    workbook_data = reviewer.parse_workbook(str(p))
    if not workbook_data.get("success"):
        print(f"Error: {workbook_data.get('error')}")
        return

    if module:
        workbook_data["module_detected"] = module

    test_cases = reviewer.generate_config_test_cases(workbook_data)
    print(f"Generated {len(test_cases)} config test cases (module={workbook_data.get('module_detected')})")

    out_path = output or f"config_tests_{p.stem}.json"
    import json
    with open(out_path, "w") as f:
        json.dump({"test_cases": test_cases, "source": p.name, "module": workbook_data.get("module_detected")}, f, indent=2)
    print(f"✓ Saved to {out_path}")

    for tc in test_cases[:3]:
        print(f"  • [{tc['tc_id']}] {tc['tc_name']} ({tc['test_type']})")
    if len(test_cases) > 3:
        print(f"  ... and {len(test_cases) - 3} more")


async def cmd_impact_analysis(cfg: dict, path: str, module: str = "", release_notes: str = ""):
    """Run release impact analysis on a config workbook."""
    from pathlib import Path as _Path
    from agent.config_workbook_reviewer import ConfigWorkbookReviewer

    p = _Path(path)
    if not p.exists():
        print(f"Error: File not found: {path}")
        return

    memory = _open_memory(cfg)
    reviewer = ConfigWorkbookReviewer(memory)
    workbook_data = reviewer.parse_workbook(str(p))
    if not workbook_data.get("success"):
        print(f"Error: {workbook_data.get('error')}")
        return

    if module:
        workbook_data["module_detected"] = module

    impact = reviewer.analyze_release_impact(workbook_data, release_notes=release_notes)
    print(json.dumps(impact, indent=2))
    print(f"\n{'='*60}")
    print(f"Overall Risk: {impact.get('overall_risk_level')}")
    print(f"Impacted Items: {impact.get('impacted_items_count')} ({impact.get('high_risk_count')} high-risk)")
    for rec in impact.get("recommendations", []):
        print(f"  → {rec}")


async def cmd_diff_configs(cfg: dict, old_path: str, new_path: str):
    """Diff two config workbook versions and identify test script impact."""
    from pathlib import Path as _Path
    from agent.config_workbook_reviewer import ConfigWorkbookReviewer
    from agent.config_diff_engine import ConfigDiffEngine

    for path in (old_path, new_path):
        if not _Path(path).exists():
            print(f"Error: File not found: {path}")
            return

    reviewer = ConfigWorkbookReviewer()
    engine = ConfigDiffEngine()

    print(f"Parsing old workbook: {_Path(old_path).name}")
    old_data = reviewer.parse_workbook(old_path)
    print(f"Parsing new workbook: {_Path(new_path).name}")
    new_data = reviewer.parse_workbook(new_path)

    if not old_data.get("success") or not new_data.get("success"):
        print("Error parsing one or both workbooks.")
        return

    diff = engine.diff_workbook_versions(old_data, new_data)
    impact = engine.identify_test_script_impact(diff)

    print(f"\n{'='*60}")
    print(f"Config Diff: {diff['old_filename']} → {diff['new_filename']}")
    print(f"{'='*60}")
    print(f"  Added   : {diff['added_count']}")
    print(f"  Removed : {diff['removed_count']}  {'⚠️  HIGH RISK' if diff['removed_count'] >= 2 else ''}")
    print(f"  Modified: {diff['modified_count']}")
    print(f"  Overall Risk: {diff['overall_risk']}")
    print()
    print(f"Test Script Impact:")
    print(f"  Must Retest   : {impact['must_retest_count']}")
    print(f"  Should Review : {impact['should_review_count']}")
    print(f"  Low Impact    : {impact['low_impact_count']}")
    print()
    plan = impact.get("regression_plan", {})
    print(f"Regression Plan: {plan.get('recommended_cycle')} — Estimated: {plan.get('total_estimated_effort')}")
    for phase in plan.get("phases", []):
        print(f"  Phase {phase['phase']} [{phase['priority']}] {phase['name']} — {phase['estimated_effort']}")
    print()
    for rec in impact.get("recommendations", []):
        print(f"  → {rec}")

    print(json.dumps({"diff": diff, "impact": impact}, indent=2))


async def cmd_report(cfg: dict):
    """Print latest insights report."""
    from agent.report_builder import build_insights_report

    memory = _open_memory(cfg)
    report = build_insights_report(
        kb_stats={},
        recent_scores=memory.get_recent_quality_scores(5),
        avg_quality=memory.get_average_quality(),
        agent_stats=memory.get_stats(),
        knowledge_summary=memory.get_knowledge_summary(),
        improvements=memory.get_improvement_history(5),
        include_recommendations=True,
    )
    print(report)


async def cmd_status(cfg: dict):
    """Print agent memory stats."""
    memory = _open_memory(cfg)
    stats = memory.get_stats()
    knowledge = memory.get_knowledge_summary()
    quality = memory.get_average_quality()

    print("\n" + "=" * 60)
    print("Oracle Autonomous Agent — Status")
    print("=" * 60)
    print(f"\nMemory namespace: {memory.scope.namespace}")
    legacy = memory.legacy_unscoped_summary() if memory.scope.is_global else None
    if legacy and any(v for k, v in legacy.items() if k != "path"):
        print(f"  Legacy unscoped file (kept, not read by any namespace): "
              f"{legacy['facts']} facts, {legacy['quality_scores']} quality scores, "
              f"{legacy['improvement_history']} improvements, {legacy['config_workbooks']} config workbooks")
    print(f"\nAgent Stats:")
    for k, v in stats.items():
        print(f"  {k:<30}: {v}")
    print(f"\nKnowledge Summary:")
    for k, v in knowledge.items():
        print(f"  {k:<30}: {v}")
    if quality:
        print(f"\nAverage Quality Scores:")
        for k, v in quality.items():
            bar = "█" * int(v / 10) + "░" * (10 - int(v / 10))
            print(f"  {k:<30}: {v:5.1f}/100  [{bar}]")
    print()


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Oracle Autonomous Agent — Oracle Fusion & OIC AI Monitor",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--manager", action="store_true",
                        help="Use ManagerAgent (orchestrated sub-agents)")
    parser.add_argument("--schedule", type=int, metavar="MINUTES",
                        help="Run on a recurring schedule every N minutes")
    parser.add_argument("--ingest-url", metavar="URL",
                        help="Fetch and ingest an Oracle documentation URL")
    parser.add_argument("--ingest-text", action="store_true",
                        help="Ingest text from stdin")
    parser.add_argument("--ingest-file", metavar="PATH",
                        help="Ingest a PDF, Excel (.xlsx), Word (.docx), or video file into Oracle KB")
    parser.add_argument("--ingest-dir", metavar="DIR",
                        help="Ingest ALL supported files from a directory (PDF/Excel/Word/video)")
    parser.add_argument("--module", default="",
                        help="Oracle module hint for ingestion (P2P/O2C/HCM/SCM/Finance/OIC/Security)")
    parser.add_argument("--upload-to-kb", action="store_true",
                        help="Upload ingested URL content to portal KB")
    parser.add_argument("--report", action="store_true",
                        help="Print insights report from agent memory and exit")
    parser.add_argument("--status", action="store_true",
                        help="Print agent stats and exit")
    # Config Workbook Review commands
    parser.add_argument("--review-config", metavar="PATH",
                        help="Parse and review an Oracle Fusion config workbook (Excel)")
    parser.add_argument("--generate-config-tests", metavar="PATH",
                        help="Generate test cases from a config workbook and save to JSON")
    parser.add_argument("--impact-analysis", metavar="PATH",
                        help="Run release impact analysis on a config workbook")
    parser.add_argument("--diff-configs", nargs=2, metavar=("OLD_PATH", "NEW_PATH"),
                        help="Diff two config workbook versions and identify test script impact")
    parser.add_argument("--release-notes", default="",
                        help="Release notes text for impact analysis (used with --review-config or --impact-analysis)")
    parser.add_argument("--output", default="",
                        help="Output file path (used with --generate-config-tests)")
    parser.add_argument("--project", metavar="PROJECT_ID", default=None,
                        help="Agent memory namespace: read/write only this project's memory")
    parser.add_argument("--platform-global", action="store_true",
                        help="Agent memory namespace: the platform-global one (default when --project is absent)")
    args = parser.parse_args()

    scope, scope_error = resolve_memory_scope(args)
    if scope_error:
        parser.error(scope_error)

    cfg = _get_config()
    cfg["memory_scope"] = scope
    logger.info("Agent memory namespace: %s", scope.namespace)

    # ── ManagerAgent dispatch (checked before all other commands) ─────────────
    if args.manager:
        if args.schedule:
            logger.info("=== Oracle Agent: Manager Mode — Scheduled (%d min) ===", args.schedule)
            manager = _build_manager_agent(cfg)
            asyncio.run(manager.run_scheduled(interval_minutes=args.schedule))
        else:
            asyncio.run(cmd_run_manager_once(cfg))
        return

    if args.report:
        asyncio.run(cmd_report(cfg))
    elif args.status:
        asyncio.run(cmd_status(cfg))
    elif args.review_config:
        asyncio.run(cmd_review_config(cfg, args.review_config, module=args.module, release_notes=args.release_notes))
    elif args.generate_config_tests:
        asyncio.run(cmd_generate_config_tests(cfg, args.generate_config_tests, module=args.module, output=args.output))
    elif args.impact_analysis:
        asyncio.run(cmd_impact_analysis(cfg, args.impact_analysis, module=args.module, release_notes=args.release_notes))
    elif args.diff_configs:
        asyncio.run(cmd_diff_configs(cfg, args.diff_configs[0], args.diff_configs[1]))
    elif args.ingest_url:
        asyncio.run(cmd_ingest_url(cfg, args.ingest_url, module=args.module, upload_to_kb=args.upload_to_kb))
    elif args.ingest_text:
        asyncio.run(cmd_ingest_text(cfg, module=args.module))
    elif args.ingest_file:
        asyncio.run(cmd_ingest_file(cfg, args.ingest_file, module=args.module))
    elif args.ingest_dir:
        asyncio.run(cmd_ingest_dir(cfg, args.ingest_dir, module=args.module))
    elif args.schedule:
        asyncio.run(cmd_schedule(cfg, interval_minutes=args.schedule))
    else:
        asyncio.run(cmd_run_once(cfg))


if __name__ == "__main__":
    main()
