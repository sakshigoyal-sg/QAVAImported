"""
Agent persistent memory — JSON file backed, atomic writes.
Stores: oracle_knowledge, quality_scores, improvement_history, agent_stats.

Project isolation (SEC-070, 2026-11-08)
---------------------------------------
Every AgentMemory is opened in exactly one namespace (a ``MemoryScope``):

* ``MemoryScope.project("<id>")`` — ``<memory_dir>/projects/<id>/agent_state.json``,
  Redis key ``<env>:agent:state:project:<id>``. Holds anything derived from that
  project's jobs, files or config workbooks.
* ``MemoryScope.global_()`` — ``<memory_dir>/global/agent_state.json``, Redis key
  ``<env>:agent:state:global``. Platform-wide operational state only (run counters,
  quality metrics, Oracle reference knowledge). Project data that has no
  legitimate global meaning (config workbook summaries) is refused here.

A namespace only ever reads its own file and its own Redis key; the state document
is stamped with ``_scope`` on save and a document carrying another namespace's stamp
is never loaded. There is no API that merges or lists namespaces.

The pre-isolation single file ``<memory_dir>/agent_state.json`` is left untouched.
On the first open of the global namespace, only its reference knowledge and run
counters are copied into ``global/``; its facts, quality scores, improvement history
and config workbooks carry no project attribution, so they stay in the legacy file
only (never read by any namespace) — see ``legacy_unscoped_summary()``.

HTTP / mesh callers must not construct a project namespace from an unverified id:
use ``AgentMemory.for_scope_context()`` with a ``core.scope_context.ScopeContext``
(or ``memory_for_user()``, which runs ``resolve_scope`` itself). As of 2026-11-08 no
app.py route and no mesh capability reads AgentMemory; the CLI (run_agent.py)
declares its namespace with ``--project`` / ``--platform-global``.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Union

logger = logging.getLogger(__name__)

_STATE_FILENAME = "agent_state.json"
_GLOBAL_NAMESPACE = "global"
_PROJECT_ID_RE = re.compile(r"^[1-9][0-9]{0,17}$")

# Keys of the legacy unscoped file that are reference knowledge / counters with no
# project content, and therefore safe to seed the global namespace with.
_LEGACY_GLOBAL_SAFE_KNOWLEDGE = ("fusion_modules", "best_practices", "oic_patterns", "module_info")


class MemoryScopeError(ValueError):
    """A memory namespace was malformed, or an operation is not allowed in it."""


@dataclass(frozen=True)
class MemoryScope:
    """One AgentMemory namespace: a single project, or the platform-global one."""
    project_id: Optional[str] = None

    @classmethod
    def global_(cls) -> "MemoryScope":
        return cls(project_id=None)

    @classmethod
    def project(cls, project_id: Union[int, str]) -> "MemoryScope":
        pid = str(project_id).strip() if project_id is not None else ""
        if not _PROJECT_ID_RE.match(pid):
            raise MemoryScopeError(f"malformed project id for agent memory: {project_id!r}")
        return cls(project_id=pid)

    @property
    def is_global(self) -> bool:
        return self.project_id is None

    @property
    def namespace(self) -> str:
        return _GLOBAL_NAMESPACE if self.is_global else f"project:{self.project_id}"

    @property
    def relative_dir(self) -> Path:
        return Path(_GLOBAL_NAMESPACE) if self.is_global else Path("projects") / str(self.project_id)


def coerce_scope(scope: Union[None, str, int, MemoryScope]) -> MemoryScope:
    """None / "global" -> the platform-global namespace; anything else is a project id."""
    if isinstance(scope, MemoryScope):
        return scope
    if scope is None or (isinstance(scope, str) and scope.strip().lower() == _GLOBAL_NAMESPACE):
        return MemoryScope.global_()
    if isinstance(scope, bool):
        raise MemoryScopeError(f"malformed agent memory scope: {scope!r}")
    return MemoryScope.project(scope)

# Retention caps applied on every save (see AgentMemory._trim).
_MAX_FACTS = 10_000
_MAX_IMPROVEMENTS = 2_000
_MAX_QUALITY_SCORES = 5_000

_DEFAULT_STATE: dict = {
    "oracle_knowledge": {
        "facts": [],            # list of {fact, source, module, added_at}
        "best_practices": [],   # list of {practice, area, added_at}
        "module_info": {},      # module -> {description, nav_paths, ui_elements, common_issues}
        "oic_patterns": [],     # OIC-specific integration patterns
        "fusion_modules": {},   # Fusion module meta: P2P, O2C, HCM, SCM, etc.
    },
    "quality_scores": {
        # job_id -> {overall, granularity, test_data_completeness, coverage_balance, oracle_ui_specificity, timestamp}
    },
    "improvement_history": [],  # list of {timestamp, trigger, action, result}
    "config_workbooks": [],     # list of {filename, module, parsed_at, summary}
    "agent_stats": {
        "runs_total": 0,
        "jobs_analysed": 0,
        "kb_entries_added": 0,
        "urls_ingested": 0,
        "improvements_triggered": 0,
        "last_run_at": None,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    },
}

# ── Oracle Fusion & OIC seed knowledge ────────────────────────────────────────

_SEED_ORACLE_KNOWLEDGE = {
    "fusion_modules": {
        "P2P": {
            "description": "Procure-to-Pay: Requisitions → PO → Receiving → Invoice → Payment",
            "nav_paths": [
                "Procurement > Purchase Orders > Manage Orders",
                "Procurement > Purchasing > Create Requisition",
                "Payables > Invoices > Create Invoice",
                "Payables > Payments > Create Payment",
            ],
            "ui_elements": ["Order Number", "Supplier", "Line Amount", "Approval Status", "Payment Terms"],
            "common_issues": ["Approval hierarchy mismatch", "Duplicate invoice", "3-way match failure"],
            "test_data_templates": {
                "supplier": "ACME Corp (SUPP-001)",
                "po_number": "PO-2024-10001",
                "invoice_number": "INV-2024-5001",
                "amount": "$10,000.00",
                "payment_terms": "NET 30",
            },
        },
        "O2C": {
            "description": "Order-to-Cash: Customer Order → Shipment → Invoice → Cash Receipt",
            "nav_paths": [
                "Order Management > Customer Orders > Manage Orders",
                "Shipping > Outbound Shipments > Create Shipment",
                "Receivables > Transactions > Create Transaction",
                "Receivables > Receipts > Create Receipt",
            ],
            "ui_elements": ["Order Number", "Customer", "Ship-to Address", "Payment Method", "Line Status"],
            "common_issues": ["Credit hold block", "Pick release failure", "Revenue recognition timing"],
            "test_data_templates": {
                "customer": "Global Corp (CUST-001)",
                "order_number": "SO-2024-10001",
                "ship_to": "123 Main St, New York, NY 10001",
                "payment_method": "Wire Transfer",
            },
        },
        "HCM": {
            "description": "Human Capital Management: Hire-to-Retire workforce lifecycle",
            "nav_paths": [
                "My Workforce > New Person > Create",
                "My Workforce > Employment > Manage Employment",
                "Payroll > Payroll Calculation > Calculate Payroll",
                "Benefits > Enrollment > Open Enrollment",
            ],
            "ui_elements": ["Person Number", "Assignment Number", "Grade", "Department", "Payroll"],
            "common_issues": ["Payroll run errors", "Benefits eligibility rules", "Position budget exceeded"],
            "test_data_templates": {
                "employee_id": "EMP-100001",
                "department": "Finance",
                "grade": "Grade 5",
                "location": "US Business Unit",
            },
        },
        "SCM": {
            "description": "Supply Chain Management: Inventory, Warehouse, Manufacturing",
            "nav_paths": [
                "Inventory > Manage Items",
                "Warehouse Management > Inbound Shipments",
                "Manufacturing > Work Orders > Create Work Order",
                "Product Management > Items > Manage Items",
            ],
            "ui_elements": ["Item Number", "Subinventory", "Lot Number", "Serial Number", "On-Hand Qty"],
            "common_issues": ["Negative inventory", "Serial number conflict", "BOM component shortage"],
            "test_data_templates": {
                "item_number": "AS54888",
                "subinventory": "V1-STORES",
                "lot_number": "LOT-2024-001",
                "quantity": "100 EA",
            },
        },
        "OIC": {
            "description": "Oracle Integration Cloud: REST/SOAP/DB integrations and process automation",
            "nav_paths": [
                "OIC Console > Integrations > Create",
                "OIC Console > Processes > Create",
                "OIC Console > Connections > Create Connection",
                "OIC Console > Monitoring > Dashboard",
            ],
            "ui_elements": ["Integration Name", "Connection", "Trigger", "Invoke", "Mapping", "Tracking Fields"],
            "common_issues": [
                "Connection authentication failure",
                "Payload mapping errors",
                "Business fault vs system fault",
                "Async vs sync integration mismatch",
                "Process timeout",
            ],
            "test_data_templates": {
                "integration_name": "FUSION_TO_ERP_V1.0",
                "connection_type": "REST API",
                "payload": '{"orderId": "SO-2024-10001", "status": "SUBMITTED"}',
                "tracking_field": "ORDER_ID",
            },
            "oic_patterns": [
                "ERP Cloud Adapter for Fusion",
                "REST Adapter for custom services",
                "FTP Adapter for file-based integration",
                "ATP Adapter for Oracle Autonomous DB",
                "Scheduled Orchestration for batch",
                "Event-driven via Business Events",
            ],
        },
        "Finance": {
            "description": "Oracle Fusion Financials: GL, AP, AR, FA, Cash Management",
            "nav_paths": [
                "General Ledger > Journals > Create Journal",
                "General Ledger > Accounting > Manage Accounting",
                "Fixed Assets > Assets > Add Asset",
                "Cash Management > Bank Statements > Import",
            ],
            "ui_elements": ["Journal Name", "Ledger", "Period", "Account", "Debit", "Credit"],
            "common_issues": ["Period not open", "Intercompany balancing", "Budget exceeded"],
            "test_data_templates": {
                "ledger": "US Primary Ledger",
                "period": "Jan-2024",
                "account": "01.000.1110.0000.000",
                "amount": "5,000.00 USD",
            },
        },
        "Security": {
            "description": "Oracle Identity Governance and Fusion Security",
            "nav_paths": [
                "Security Console > Users > Create User",
                "Security Console > Roles > Manage Roles",
                "Navigator > Tools > Security Console",
            ],
            "ui_elements": ["User Name", "Role Name", "Data Security Policy", "Privilege"],
            "common_issues": ["Role provisioning delay", "SoD conflict", "Data access restriction"],
            "test_data_templates": {
                "username": "test.user@company.com",
                "role": "Accounts Payable Specialist",
                "business_unit": "US1 Business Unit",
            },
        },
    },
    "best_practices": [
        {
            "practice": "Always include Navigator > login step as Step 1 in Oracle Fusion test cases",
            "area": "test_structure",
        },
        {
            "practice": "Use realistic Oracle Fusion test data: actual item numbers (AS54888), PO formats (PO-YYYY-NNNNN)",
            "area": "test_data",
        },
        {
            "practice": "Cover 3-way match (PO/Receipt/Invoice) scenarios in P2P test cases",
            "area": "P2P",
        },
        {
            "practice": "OIC integrations need positive (happy path), negative (fault), and boundary (payload size) tests",
            "area": "OIC",
        },
        {
            "practice": "Include approval workflow tests: submit, approve, reject, reassign, escalate",
            "area": "approvals",
        },
        {
            "practice": "Test both UI and scheduled job triggers for OIC integrations",
            "area": "OIC",
        },
        {
            "practice": "Validate SoD (Segregation of Duties) in security test cases",
            "area": "Security",
        },
        {
            "practice": "Period-end close tests must verify all sub-ledgers are transferred to GL",
            "area": "Finance",
        },
        {
            "practice": "Always test Oracle Fusion with Business Unit context set correctly",
            "area": "general",
        },
        {
            "practice": "OIC error handling: verify fault mapping and re-submission of failed instances",
            "area": "OIC",
        },
    ],
    "oic_patterns": [
        "App-Driven Orchestration (synchronous, real-time)",
        "Scheduled Orchestration (batch, time-based)",
        "File-based integration via FTP/SFTP + FBDI",
        "Business Event subscription from Fusion ERP",
        "REST Trigger with JWT authentication",
        "SOAP Trigger with WS-Security",
        "Parallel actions for performance optimization",
        "Fault handling with retry and dead-letter queue",
        "Process automation (BPEL-like) for long-running workflows",
        "Bulk/Batch processing with chunking",
    ],
}


class AgentMemory:
    """Persistent JSON memory for the Oracle Autonomous Agent."""

    def __init__(
        self,
        memory_dir: str = "agent_memory",
        scope: Union[None, str, int, MemoryScope] = None,
    ):
        """Open one namespace. ``scope`` None/"global" = platform-global; a project id
        (or MemoryScope.project) = that project only. Code handling a request must use
        ``for_scope_context()`` instead of passing a raw, unverified project id."""
        self.scope: MemoryScope = coerce_scope(scope)
        self.root = Path(memory_dir)
        self.legacy_path = self.root / _STATE_FILENAME
        self.path = self.root / self.scope.relative_dir / _STATE_FILENAME
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._state: dict = {}
        self._load()

    @classmethod
    def for_scope_context(
        cls,
        ctx: Any,
        memory_dir: str = "agent_memory",
        platform_global: bool = False,
    ) -> "AgentMemory":
        """The only constructor app/mesh code should use: ``ctx`` must be a
        ``core.scope_context.ScopeContext`` produced by ``resolve_scope``. A project
        namespace needs a verified ctx.project_id; the global namespace needs an
        explicit ``platform_global=True`` AND a privileged caller."""
        from core.scope_context import ScopeContext, ScopeDeniedError
        if not isinstance(ctx, ScopeContext):
            raise ScopeDeniedError("agent memory requires a resolved ScopeContext")
        if platform_global:
            if not ctx.is_privileged:
                raise ScopeDeniedError("the platform-global agent memory is restricted to platform admins")
            return cls(memory_dir=memory_dir, scope=MemoryScope.global_())
        return cls(memory_dir=memory_dir, scope=MemoryScope.project(ctx.requires_project("agent memory")))

    # ── Persistence ────────────────────────────────────────────────────────────

    def _scope_matches(self, state: dict) -> bool:
        """A state document stamped for another namespace is never loaded here
        (defence in depth against a misplaced file or a mis-keyed cache entry).
        Unstamped documents predate the stamp and are accepted from this
        namespace's own path only."""
        stamp = state.get("_scope")
        return stamp is None or stamp == self.scope.namespace

    def _load(self):
        # Optional Redis warm-start: Redis is only a cache of the JSON file (JSON stays the
        # source of truth), so its snapshot is used only when it is NEWER than the file.
        # It used to win unconditionally; a snapshot left in Redis for up to REDIS_TTL
        # seconds then replaced a newer JSON file and the next save wrote the stale state
        # back, silently discarding everything learned since.
        redis_state = None
        try:
            from .redis_memory import redis_layer
            redis_state = redis_layer.pull_state(self.scope.namespace)
        except Exception:
            redis_state = None  # Redis failure → load from JSON normally
        if isinstance(redis_state, dict) and redis_state.get("_scope") != self.scope.namespace:
            # Redis snapshots are always stamped by _save(); anything else is not ours.
            redis_state = None

        file_state = None
        if self.path.exists():
            try:
                with open(self.path) as f:
                    file_state = json.load(f)
                if not isinstance(file_state, dict):
                    raise ValueError("state file does not hold a JSON object")
                if not self._scope_matches(file_state):
                    raise ValueError(
                        f"state file is stamped for namespace {file_state.get('_scope')!r}, "
                        f"not {self.scope.namespace!r}"
                    )
            except Exception as e:
                logger.warning("[Memory] Failed to load (%s), starting fresh", e)
                file_state = None
                self._set_aside_unreadable_file()

        if isinstance(redis_state, dict) and redis_state and (
            file_state is None or _saved_at(redis_state) > _saved_at(file_state)
        ):
            self._state = redis_state
            self._fill_missing_defaults()
            logger.info("[Memory] Warm-loaded %s from Redis", self.scope.namespace)
            return
        if file_state is not None:
            self._state = file_state
            self._fill_missing_defaults()
            logger.info("[Memory] Loaded %s from %s", self.scope.namespace, self.path)
            return

        # Fresh start — seed Oracle knowledge
        self._state = copy.deepcopy(_DEFAULT_STATE)
        self._state["oracle_knowledge"]["fusion_modules"] = copy.deepcopy(_SEED_ORACLE_KNOWLEDGE["fusion_modules"])
        self._state["oracle_knowledge"]["best_practices"] = copy.deepcopy(_SEED_ORACLE_KNOWLEDGE["best_practices"])
        self._state["oracle_knowledge"]["oic_patterns"] = copy.deepcopy(_SEED_ORACLE_KNOWLEDGE["oic_patterns"])
        if self.scope.is_global:
            self._seed_global_from_legacy_file()
        self._save()
        logger.info("[Memory] Initialized fresh %s memory at %s", self.scope.namespace, self.path)

    def _read_legacy_state(self) -> Optional[dict]:
        """The pre-isolation single-namespace file, read-only. Never written or moved."""
        if not self.legacy_path.is_file():
            return None
        try:
            with open(self.legacy_path) as f:
                legacy = json.load(f)
            return legacy if isinstance(legacy, dict) else None
        except Exception as e:
            logger.warning("[Memory] Legacy unscoped state file unreadable, not migrated: %s", e)
            return None

    def _seed_global_from_legacy_file(self) -> None:
        """Non-destructive one-time migration into the global namespace: copy only
        reference knowledge and run counters. Facts, quality scores, improvement
        history and config workbooks have no project attribution, so they cannot be
        assigned to a project and are not promoted to global either; they remain in
        the legacy file, which is left exactly as it was."""
        legacy = self._read_legacy_state()
        if legacy is None:
            return
        ok = legacy.get("oracle_knowledge") or {}
        for key in _LEGACY_GLOBAL_SAFE_KNOWLEDGE:
            if ok.get(key):
                self._state["oracle_knowledge"][key] = copy.deepcopy(ok[key])
        if isinstance(legacy.get("agent_stats"), dict):
            self._state["agent_stats"].update(copy.deepcopy(legacy["agent_stats"]))
        self._state["_migrated_from_legacy"] = {
            "at": _now(),
            "source": str(self.legacy_path),
            "copied": list(_LEGACY_GLOBAL_SAFE_KNOWLEDGE) + ["agent_stats"],
            "left_in_legacy_file_only": _legacy_unscoped_counts(legacy),
        }
        logger.info("[Memory] Seeded global namespace from legacy %s (legacy file kept)", self.legacy_path)

    def legacy_unscoped_summary(self) -> Optional[dict]:
        """Counts (never content) of what the legacy unscoped file still holds that no
        namespace reads. None when there is no legacy file."""
        legacy = self._read_legacy_state()
        if legacy is None:
            return None
        return {"path": str(self.legacy_path), **_legacy_unscoped_counts(legacy)}

    def _fill_missing_defaults(self) -> None:
        """Add any top-level key / Oracle seed the loaded state lacks. Deep copies: the
        defaults/seeds are module-level mutable objects, and sharing them meant every
        later append (add_fact, add_best_practice, ...) also mutated the defaults the
        NEXT AgentMemory in this process starts from."""
        for k, v in _DEFAULT_STATE.items():
            if k not in self._state:
                self._state[k] = copy.deepcopy(v)
        ok = self._state.setdefault("oracle_knowledge", {})
        if not ok.get("fusion_modules"):
            ok["fusion_modules"] = copy.deepcopy(_SEED_ORACLE_KNOWLEDGE["fusion_modules"])
        if not ok.get("best_practices"):
            ok["best_practices"] = copy.deepcopy(_SEED_ORACLE_KNOWLEDGE["best_practices"])
        if not ok.get("oic_patterns"):
            ok["oic_patterns"] = copy.deepcopy(_SEED_ORACLE_KNOWLEDGE["oic_patterns"])

    def _set_aside_unreadable_file(self) -> None:
        """Keep an unreadable state file instead of letting the fresh _save() below
        overwrite it: the old behaviour turned one corrupt/partial file into silent,
        permanent loss of everything the agent had learned."""
        try:
            aside = self.path.with_name(f"{self.path.stem}.corrupt-{int(time.time())}{self.path.suffix}")
            os.replace(self.path, aside)
            logger.warning("[Memory] Unreadable state file kept as %s", aside)
        except OSError as e:
            logger.warning("[Memory] Could not set the unreadable state file aside: %s", e)

    def _trim(self) -> None:
        """Bound the three collections that otherwise grow for the life of the file —
        every _save() rewrites the whole document, so unbounded growth made each
        write slower than the last. Oldest entries go first; the caps are far above
        anything a normal deployment reaches."""
        s = self._state
        ok = s.get("oracle_knowledge", {})
        for coll, cap in ((ok.get("facts"), _MAX_FACTS), (s.get("improvement_history"), _MAX_IMPROVEMENTS)):
            if isinstance(coll, list) and len(coll) > cap:
                del coll[:len(coll) - cap]
        scores = s.get("quality_scores")
        if isinstance(scores, dict) and len(scores) > _MAX_QUALITY_SCORES:
            newest = sorted(scores, key=lambda k: scores[k].get("timestamp", ""), reverse=True)[:_MAX_QUALITY_SCORES]
            s["quality_scores"] = {k: scores[k] for k in newest}

    def _save(self):
        """Atomic write: write to a unique temp file in the same directory, fsync,
        then os.replace. Also pushes to Redis if enabled.

        The temp name used to be the fixed `agent_state.tmp`, so two writers (two
        agent processes, or a retry racing a slow write) truncated each other's
        half-written file and one of them renamed it into place as the state."""
        try:
            self._trim()
        except Exception as e:  # a malformed entry must not stop the state being saved
            logger.warning("[Memory] retention trim skipped: %s", e)
        self._state["_saved_at"] = time.time()     # lets _load() tell a stale Redis snapshot from the file
        self._state["_scope"] = self.scope.namespace
        fd, tmp_name = tempfile.mkstemp(dir=str(self.path.parent), prefix=self.path.stem + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(self._state, f, indent=2, default=str)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        # P0: hybrid write to Redis (no-op when ENABLE_REDIS=false or Redis unavailable)
        try:
            from .redis_memory import redis_layer
            redis_layer.push_state(self._state, self.scope.namespace)
        except Exception:
            pass  # Redis failure must never affect JSON persistence

    # ── Oracle Knowledge ───────────────────────────────────────────────────────

    def add_fact(self, fact: str, source: str, module: str = "general"):
        """Add an Oracle Fusion / OIC fact to memory."""
        facts = self._state["oracle_knowledge"]["facts"]
        # Deduplicate
        if any(f["fact"].lower() == fact.lower() for f in facts):
            return
        facts.append({"fact": fact, "source": source, "module": module, "added_at": _now()})
        self._state["agent_stats"]["kb_entries_added"] += 1
        self._save()

    def add_best_practice(self, practice: str, area: str):
        """Add a best practice."""
        bps = self._state["oracle_knowledge"]["best_practices"]
        if any(b["practice"].lower() == practice.lower() for b in bps):
            return
        bps.append({"practice": practice, "area": area, "added_at": _now()})
        self._save()

    def add_oic_pattern(self, pattern: str):
        """Add an OIC integration pattern."""
        patterns = self._state["oracle_knowledge"]["oic_patterns"]
        if pattern not in patterns:
            patterns.append(pattern)
            self._save()

    def update_module_info(self, module: str, info: dict):
        """Update or create module info."""
        modules = self._state["oracle_knowledge"]["module_info"]
        if module not in modules:
            modules[module] = {}
        modules[module].update(info)
        modules[module]["updated_at"] = _now()
        self._save()

    def get_knowledge_summary(self) -> dict:
        ok = self._state["oracle_knowledge"]
        return {
            "facts_count": len(ok.get("facts", [])),
            "best_practices_count": len(ok.get("best_practices", [])),
            "fusion_modules": list(ok.get("fusion_modules", {}).keys()),
            "oic_patterns_count": len(ok.get("oic_patterns", [])),
            "module_info_modules": list(ok.get("module_info", {}).keys()),
        }

    def get_facts_for_module(self, module: str) -> list[dict]:
        return [f for f in self._state["oracle_knowledge"].get("facts", []) if f.get("module") == module]

    def search_knowledge(self, query: str, module: str = "", n: int = 10) -> list[dict]:
        """Keyword search over stored facts. Returns top-n most relevant."""
        query_words = set(query.lower().split())
        facts = self._state["oracle_knowledge"].get("facts", [])
        if module:
            facts = [f for f in facts if f.get("module") == module]
        scored = []
        for fact in facts:
            score = len(query_words & set(fact.get("fact", "").lower().split()))
            if score > 0:
                scored.append((score, fact))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [f for _, f in scored[:n]]

    def get_best_practices(self, area: str = "") -> list[dict]:
        bps = self._state["oracle_knowledge"].get("best_practices", [])
        if area:
            return [b for b in bps if b.get("area") == area]
        return bps

    def get_module_context(self, module: str) -> dict | None:
        """Return fusion module details (nav paths, test data, etc.)."""
        fm = self._state["oracle_knowledge"].get("fusion_modules", {})
        return fm.get(module) or self._state["oracle_knowledge"].get("module_info", {}).get(module)

    # ── Quality Scores ─────────────────────────────────────────────────────────

    def record_quality_score(self, job_id: str, scores: dict, module: str = ""):
        self._state["quality_scores"][job_id] = {
            **scores,
            "module": module or scores.get("module", "general"),
            "timestamp": _now(),
        }
        self._save()

    def get_recent_quality_scores(self, n: int = 10) -> list[dict]:
        scores = self._state["quality_scores"]
        items = [{"job_id": k, **v} for k, v in scores.items()]
        items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return items[:n]

    def get_average_quality(self) -> dict:
        scores = list(self._state["quality_scores"].values())
        if not scores:
            return {}
        dims = ["overall", "granularity", "test_data_completeness", "coverage_balance", "oracle_ui_specificity"]
        return {
            d: round(sum(s.get(d, 0) for s in scores) / len(scores), 1)
            for d in dims
        }

    def get_quality_trend(self, last_n: int = 20) -> dict:
        """Return quality trend: improving, declining, or stable."""
        recent = self.get_recent_quality_scores(last_n)
        if len(recent) < 4:
            return {"trend": "insufficient_data", "delta": 0}
        half = len(recent) // 2
        older, newer = recent[half:], recent[:half]
        # Divide each half by its OWN length. With an odd number of scores the older
        # half has one more item than `half`, and dividing its sum by `half` inflated
        # older_avg (e.g. 5 scores of 70 gave older 105 / newer 70 -> "declining").
        older_avg = sum(s.get("overall", 0) for s in older) / len(older)
        newer_avg = sum(s.get("overall", 0) for s in newer) / len(newer)
        delta = round(newer_avg - older_avg, 1)
        trend = "improving" if delta > 2 else "declining" if delta < -2 else "stable"
        return {
            "trend": trend,
            "delta": delta,
            "older_avg": round(older_avg, 1),
            "newer_avg": round(newer_avg, 1),
        }

    def get_low_quality_modules(self, threshold: float = 65.0) -> list[str]:
        """Return modules whose average quality score is below threshold."""
        from collections import defaultdict
        scores = list(self._state["quality_scores"].values())
        if not scores:
            return []
        module_scores = defaultdict(list)
        for s in scores:
            m = s.get("module", "general")
            if s.get("overall", 0) > 0:
                module_scores[m].append(s["overall"])
        return [m for m, vals in module_scores.items()
                if (sum(vals) / len(vals)) < threshold]

    # ── Improvement History ────────────────────────────────────────────────────

    def log_improvement(self, trigger: str, action: str, result: str):
        self._state["improvement_history"].append(
            {"timestamp": _now(), "trigger": trigger, "action": action, "result": result}
        )
        self._state["agent_stats"]["improvements_triggered"] += 1
        self._save()

    def get_improvement_history(self, n: int = 10) -> list[dict]:
        h = self._state["improvement_history"]
        return h[-n:]

    # ── Agent Stats ────────────────────────────────────────────────────────────

    def record_run(self, jobs_analysed: int = 0, urls_ingested: int = 0, kb_entries_added: int = 0):
        # kb_entries_added: agent/tools.py::_tool_ingest_document has always passed it;
        # without the parameter that call raised TypeError after the KB save.
        s = self._state["agent_stats"]
        s["runs_total"] += 1
        s["jobs_analysed"] += jobs_analysed
        s["urls_ingested"] += urls_ingested
        s["kb_entries_added"] = s.get("kb_entries_added", 0) + kb_entries_added
        s["last_run_at"] = _now()
        self._save()

    def get_stats(self) -> dict:
        return dict(self._state["agent_stats"])

    # ── Config Workbooks ───────────────────────────────────────────────────────

    def store_config_workbook(self, filename: str, module: str, summary: dict):
        """Persist a parsed config workbook summary to memory. A config workbook is
        one customer's configuration, so it is project data: refused in the
        platform-global namespace rather than stored where no project owns it."""
        if self.scope.is_global:
            raise MemoryScopeError(
                "config workbook summaries are project data; open AgentMemory with a "
                "project scope (run_agent.py --project <id>) to store them"
            )
        workbooks = self._state.setdefault("config_workbooks", [])
        # Replace if same filename already stored
        workbooks[:] = [w for w in workbooks if w.get("filename") != filename]
        workbooks.append({
            "filename": filename,
            "module": module,
            "parsed_at": _now(),
            "summary": summary,
        })
        self._save()

    def get_config_workbooks(self) -> list[dict]:
        """Return all stored config workbook summaries."""
        return list(self._state.get("config_workbooks", []))

    def get_latest_config(self, module: str = "") -> dict | None:
        """Return the most recently ingested config workbook, optionally filtered by module."""
        workbooks = self._state.get("config_workbooks", [])
        if module:
            workbooks = [w for w in workbooks if w.get("module", "").lower() == module.lower()]
        if not workbooks:
            return None
        return max(workbooks, key=lambda w: w.get("parsed_at", ""))


async def memory_for_user(
    current_user: dict,
    project_id: Any,
    memory_dir: str = "agent_memory",
) -> AgentMemory:
    """Request-path entry point: verify ``project_id`` against the caller's DB-recorded
    visibility (core.scope_context.resolve_scope) and open only that project's
    namespace. Raises ScopeDeniedError for a missing, malformed or invisible project;
    never falls back to the global namespace."""
    from core.scope_context import resolve_scope
    ctx = await resolve_scope(current_user, project_id)
    return AgentMemory.for_scope_context(ctx, memory_dir=memory_dir)


def _legacy_unscoped_counts(legacy: dict) -> dict:
    ok = legacy.get("oracle_knowledge") or {}
    return {
        "facts": len(ok.get("facts") or []),
        "quality_scores": len(legacy.get("quality_scores") or {}),
        "improvement_history": len(legacy.get("improvement_history") or []),
        "config_workbooks": len(legacy.get("config_workbooks") or []),
    }


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _saved_at(state: dict) -> float:
    """When this state document was last written (0.0 for a legacy one with no stamp)."""
    try:
        return float(state.get("_saved_at") or 0.0)
    except (TypeError, ValueError):
        return 0.0
