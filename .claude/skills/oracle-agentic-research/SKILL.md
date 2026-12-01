---
name: oracle-agentic-research
description: Use when discussing or planning around Oracle Fusion Claw, AI Agent Studio, Fusion Agentic Applications, Fusion Companion, Agentic Home, Enterprise Operating Envelope, Outcome Trust Harness or Outcome Receipt: what Oracle documents versus announces, evidence status, and how QAVA might validate agent outcomes in future. Research only, no product work.
---

# Oracle agentic capabilities: evidence ledger

Research date 2026-12-01. **Access limit:** the research agent got HTTP 403 from Oracle pages, so definitions below are paraphrased from search-tool summaries of the cited pages, not from reading them. Treat every row as **unverified until re-read in a browser** and then update this table. Never present these as verified documentation.

| Concept | Evidence class | Source (official Oracle) | Notes |
|---|---|---|---|
| AI Agent Studio | Documented (26B-26D guides) | docs.oracle.com `fusion-ai/26d/aiaas/how-do-i-use-ai-agent-studio.pdf` | Create, deploy, manage agents and workflows |
| Fusion Claw | Announced 2026-09-29; documented only for Ledger (26D What's New `26D-fin-wn-f51915`) and Procurement tags (`fusion-ai/aiafl/ai-scm.html`) | oracle.com announcement; blogs.oracle.com fusioninsider | Governed agentic execution runtime. No standalone Claw page on docs.oracle.com |
| Enterprise Operating Envelope, Outcome Trust Harness, Outcome Receipt | Announced (Oracle blogs only) | blogs.oracle.com `fusioncoe/fusion-claw-key-terms`, `fusion-claw-03-outcome-receipt` | Policies/permissions layer; runtime enforcement; per-run audit record. Not in any docs.oracle.com reference |
| Autonomy modes, continuous replanning, human intervention, governed actions | Announced (blog) | Fusion Insider post on Claw | approve-first / work-alongside / autonomous |
| Fusion Agentic Applications | Announced 2026-03-24 (22 apps); Claw-powered set 2026-10-26 | oracle.com news | Outcome-driven workspaces |
| Fusion Companion, Agentic Home | Announced 2026-10-26 | oracle.com news | No docs.oracle.com page; 27A availability not found |

## Rules
1. Keep five classes apart: official technical documentation, official announcement/blog, release availability, verified customer-environment behaviour, supported API/integration mechanism. Add "research hypothesis" and "possible QAVA capability" as separate labels; never merge them.
2. No claim that any of this is automatable or has a supported API without evidence; none was found.
3. Do not implement product functionality from this skill.

## Possible future QAVA validation (hypotheses, not capabilities)
Validate that an agent-driven transaction produced the documented business outcome, followed the approval mode, left an Outcome Receipt consistent with the system state, and respected policy limits. Requires: a customer environment with the feature enabled, a supported read mechanism, and cost/authorisation controls. QAVA's existing two-approval, readback-verification and evidence model (`fscr-config-execution`) is the nearest analogue.

## To verify next (needs browser access or an authorised corpus)
Read the 26D Financials What's New page and the AI Agent Studio guide; locate any docs.oracle.com definition of the three coined terms; confirm release availability per quarter.
