<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Platform Services Layer

**Undocumented here until 2026-08-12** — a fresh drift audit found this whole
layer was added (commit `3ef7152`, 2026-07-08, "platform services scaffolding")
and genuinely wired into `app.py`'s startup and live routes, but never made it
into this file. It predates/parallels the simpler per-feature architecture
documented elsewhere in this file; treat both as real and current.

- **`core/model_router/`** — `ModelRouter` (`router.py`) routes by `TaskType`
  against `policy.py`'s `DEFAULT_POLICIES`. Routes: `/api/model-router/*`.
- **`core/prompt_store/`** — `PromptStore` (`store.py`), versioned system
  prompts, seeded via `seed_default_prompts()` at startup. Routes: `/api/prompts/*`.
- **`plugins/`** (top-level, not under `core/`) — `PluginRegistry`
  (`registry.py`), `Capability` ABC (`base.py`), built-in `jira/` and `slack/`
  plugins loaded via `load_builtin_plugins()` at startup. Routes: `/api/plugins/*`.
- **`agent/mesh/`** — `AgentMesh` (`mesh.py`, `get_default_mesh()`),
  `MeshAgent` ABC (`base_agent.py`), capability-index peer-to-peer dispatch
  (`protocol.py`'s `AgentCapability`/`AgentMessage`). Built-in agents:
  `knowledge_mesh_agent.py`, `quality_mesh_agent.py`,
  `release_intelligence_agent.py`. Routes: `/api/agents/mesh*`.
- **`core/audit.py`** / **`core/rbac.py`** — audit-log writes and the 5-role
  permission model (`viewer < analyst < project_admin < org_admin <
  super_admin`, see `core/rbac.py`, 79 lines). Routes: `/api/audit`.

If you're extending this layer, check for an existing capability/route first —
`grep -rn "class.*Capability\|@app\..*model-router\|@app\..*plugins" app.py core/model_router core/prompt_store plugins agent/mesh` —
this file's own drift here is exactly the kind of gap that makes rediscovery
via grep necessary rather than trusting a doc.
