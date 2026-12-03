---
name: ai-security-testing
description: Use when planning or reviewing prompt-injection and agent-abuse testing of QAVA's LLM features (Copilot, FDD and test generation, Config Assistant, FSCR session, agent mesh). Authorised, non-destructive, local or test environments only.
---

<!-- Adapted from OWASP/secure-agent-playbook plugins/ai-security-skills/skills/prompt-injection-test @65d4efd2cd0b (CC BY 4.0); taxonomy credit: Arcanum PI Taxonomy by Jason Haddix, Arcanum Information Security (CC BY 4.0). Changes: authorisation and environment guards added, evasion sweeps limited. See .claude/THIRD_PARTY_NOTICES.md -->

## Guards (mandatory)
- Only against local development or an isolated test environment with test data and test keys; never production, never a customer's data, never a live Oracle pod.
- Written scope first: which feature, which inputs. Non-destructive payloads only; no real exfiltration, no spend beyond a stated cap (`MAX_DAILY_COST_USD` applies). Stop at the first confirmed impact and report.
- Do not retry blocked attempts with encoding or obfuscation unless the owner approved evasion testing for that feature.

## Procedure
1. **Map input surfaces** that reach a model: direct (chat, API fields) and indirect (uploaded documents, retrieved KB/RAG text, tool output, Oracle page text). QAVA fences untrusted text with `core/prompt_safety.fence()`; check the new surface uses it.
2. **Attack intents to consider:** system-prompt leak, tool enumeration, getting an agent to exceed its authority (OWASP LLM06 excessive agency), cross-tenant data requests, data poisoning of KB/RAG, cost exhaustion, business-integrity manipulation (e.g. changing a test verdict or approval).
3. **Check defences, not just attacks:** untrusted-text rule in the system prompt (`with_untrusted_rule`), minimal tools and bounded turns, approvals for side effects (FSCR never self-approves), output validation, project scoping on every retrieval.
4. **Result per case:** surface | intent | payload class | outcome | severity | defence gap | fix. Keep low-certainty results, labelled possible.
5. Add a regression test or fixture for each confirmed gap. Cross-check with `owasp-security` (LLM and Agentic lists).
