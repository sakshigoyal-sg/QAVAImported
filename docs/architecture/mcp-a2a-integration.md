# Exposing QAVA agents over MCP and A2A (design sketch, 2026-10-19)

Status: **proposal, nothing built.** Goal: let an external agent platform (Google Gemini
Enterprise, Claude, Copilot Studio, any MCP or A2A client) call QAVA as a specialist
"Oracle Fusion quality" agent, without rebuilding anything inside the portal.

## Where this fits

In Google's "Vision for Partners to Transform" picture, the top band is the Gemini
Enterprise Agent Platform (ADK, MCP, A2A) and Gemini Enterprise for Business (the chat
surface). QAVA sits there as a partner agent that acts on Oracle Fusion: release impact,
test generation, configuration review, FDDs. Gemini's general agents orchestrate; QAVA
answers the Oracle-specific quality questions with grounded, cited output.

```
Gemini Enterprise / Claude / any client
        │  A2A (agent-to-agent tasks)        │  MCP (tools + resources)
        ▼                                     ▼
 ┌─────────────────────────── qava_gateway/ (new, thin) ───────────────────────────┐
 │  Agent Card (/.well-known/agent.json)   MCP server (streamable HTTP)            │
 │  task lifecycle → job_id polling        tool schemas → existing routes          │
 │  auth: OAuth2 client credentials / service-account API key → portal JWT          │
 └──────────────────────────────────────┬──────────────────────────────────────────┘
                                        │ plain HTTP to app.py (same rules as the SPA)
                                        ▼
        app.py routes · cost_and_rate_gate · RBAC · KG tenancy · audit_log
```

The gateway is a **separate process** that calls `app.py` over HTTP, the same way
`agent/portal_client.py` already does. It imports nothing from `core/`, so every existing
control (privileged-user gates, KG tenancy, per-user rate limits, cost cap, audit) applies
to agent traffic automatically. No second code path to secure.

## MCP surface (tools a client can call)

Each tool maps to a route that already exists. Long jobs return a `job_id`; the client polls
`get_job_status` (MCP has no native long-running task, so polling is the honest pattern).

| Tool | Backing route | Notes |
|---|---|---|
| `list_projects` | `GET /api/copilot/projects` | org-visibility aware already |
| `get_release_status` | `GET /api/copilot/projects/{id}/release-cycles/current` | pilot-gated today (685) |
| `get_whats_new` | `GET /api/releases/{release}/whats-new` | 643 features for 26D, read-only |
| `analyze_release_impact` | `POST /impact/analyze` (with `project_id`) | async, returns job_id |
| `get_job_status` | `GET /status/{job_id}` | shared by all async tools |
| `preview_regression_suite` | `POST …/impact-jobs/{job}/regression-suite/preview` | read-only preview |
| `generate_test_cases` | `POST /upload` | async; file input via resource upload |
| `review_configuration` | `POST …/configuration-review/run` | deterministic, no LLM |
| `generate_fdd` | `POST /fdd/generate` | async |
| `query_knowledge_graph` | `GET /api/knowledge-graph/impact` | tenancy-scoped per caller |
| `ask_copilot` | `POST /api/copilot/chat` | RAG with citations |

**Resources** (read-only context): `qava://releases/{r}/catalog`,
`qava://projects/{id}/test-cases`, `qava://jobs/{id}/report` (download-token flow, never the
session token in a URL).

**Deliberately not exposed:** suite approval (`…/regression-suite/approve`), sign-off
transitions, KB writes, any admin route. "Approved by a human" is a product promise; an
external agent can propose, never approve. Revisit only with an explicit human-in-the-loop
confirmation step in the client.

## A2A surface (QAVA as a peer agent)

A2A suits multi-step work better than MCP: the caller hands over a task and gets status
updates and artifacts back.

- **Agent Card** at `/.well-known/agent.json`: name, description, auth scheme and skills:
  - `release-readiness`: "Given a project and an Oracle release, return impacted modules,
    opt-in changes and a proposed regression suite."
  - `test-design`: "Given requirements or a scenario, return Oracle Fusion test cases."
  - `config-review`: "Compare a business unit's configuration against the reference."
  - `fdd-drafting`: "Draft an FDD from workshop notes, with source tracing."
- **Task mapping:** A2A `submitted → working → completed/failed` maps onto the portal's
  job states. Artifacts are the Excel/Word/JSON outputs plus a structured summary.
- **Internal mesh reuse:** `agent/mesh/protocol.py`'s `AgentMessage` already has the
  request/reply shape (`correlation_id`, `status`, `result`, `error`). The A2A adapter
  translates to and from it. `AgentCapability` values (`COMPARE_RELEASES`,
  `PREDICT_REGRESSION`, `COMPUTE_READINESS`, `BUILD_SCENARIO`) are the internal names for
  the outward skills. Mesh dispatch stays privileged-only. External A2A tasks go through the
  public routes, not `/api/agents/mesh/dispatch`.

## Auth and tenancy (the real gap)

The portal today accepts only interactive JWTs (`/auth/login`, 12h, revocable). Machine
clients need:

1. **Service credentials:** a `service_clients` table (client_id, hashed secret, org_id,
   owning user, allowed tools, expiry), managed by org admins. OAuth2 client-credentials
   exchange at the gateway → a short-lived portal JWT minted for the owning user, with a
   `client_id` claim so `audit_log` records which agent acted.
2. **Per-client rate and cost limits** on top of `RATE_LIMIT_RPM_PER_USER`. Agents loop;
   humans don't.
3. **Tenancy unchanged:** the minted token belongs to a real user, so `_kg_for_user()`,
   project ownership checks and org visibility apply exactly as for that user in the SPA.
   Never mint privileged tokens for external clients.
4. **Outbound:** if a client passes callback URLs (A2A push notifications), run them
   through `core/url_safety.py::validate_outbound_url`, same as webhooks.

## Build order (smallest useful first)

1. **Read-only MCP server** (`get_whats_new`, `get_release_status`, `list_projects`,
   `query_knowledge_graph`) with a personal access token. Proves the gateway pattern and
   demos well in Gemini or Claude with no write risk. About 2 to 3 days with the official
   `mcp` Python SDK.
2. **Service credentials + audit `client_id`.** Required before any customer use.
3. **Async MCP tools** (`analyze_release_impact`, `generate_test_cases`,
   `review_configuration`, `generate_fdd`) + `get_job_status`.
4. **A2A Agent Card + task adapter** for the four skills, once a partner platform asks for
   it. Validate against Google's A2A sample client and ADK.
5. **Industry packaging:** skill descriptions per vertical (the slide's "Industries" bar),
   no new code.

## Risks and open questions

- **Cost:** an external agent can trigger many LLM jobs. The cost gate covers
  `_LLM_ROUTE_PATTERNS`, but per-client daily caps are needed before step 3.
- **Groq TPM limit:** a full 26D impact analysis still exceeds Groq's 8k TPM (see CLAUDE.md,
  release-cycle section). Fix chunking before exposing `analyze_release_impact` widely.
- **Spec churn:** MCP and A2A are both moving. Keep the gateway thin so spec updates touch
  one adapter, not the portal.
- **Data residency:** Gemini Enterprise may log tool results. Customer test data and config
  workbooks leaving the portal needs a contractual decision, not just a technical one.
- **Commercial:** decide whether this is a Google Cloud Marketplace listing (partner agent)
  or a customer-deployed connector. The answer changes the auth model in step 2.
