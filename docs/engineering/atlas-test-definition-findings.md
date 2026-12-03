# ATLAS test definitions: what the pinned repository actually contains

Source: `oracle/fusion-ai-studio` at the pinned commit `d80de965` (release-26D), licence **UPL-1.0** (verified from GitHub's public repository metadata 2026-12-02). Read as text only; nothing executed. The tree (390 files) was searched for ATLAS, schema, test, eval, rubric, judge and replay.

## Finding
- ATLAS is described in `README.md` as the Agentic Testing and Lifecycle Automation Suite for AI Studio workflows and apps.
- **Test definitions exist as documented JSON.** Three authoring prompts under `.agents/skills/aistudio/references/prompts/` (`app-test-authoring.md`, `workflow-test-authoring.md`, `workflow-conversation-test-authoring.md`) describe the file layout and give example documents. App tests are JSON files whose stable identities are `app.appCode`, `panel.containerId` or `panel.panelId`, and `workflow.workflowCode`; they must not depend on file paths, versions or runtime status. A conversation test lists steps with `stepId`, `type` (chat, resume), `expectedWait`, `assertions` (`contains`, `notContains`), `pathAssertions` (`mustExecute`, `mustNotExecute`), `executionAssertions` (`orderedNodeCodes`, `nodeCounts`) and `testData`.
- **No formal JSON Schema file is committed.** The prompts are instructions to an AI coding assistant with examples, not a schema. The validating code is in the CLI (`aistudio.js`, 4 MB, unread). The two files named `document-schema-*` concern documents, not tests.

## Consequence for the earlier "ATLAS reviewer blocked" status
The blocker was stated too broadly. What is true: a **documented shape and a set of written rules exist**; a **machine schema does not**. A read-only reviewer is possible if limited to the written rules (identities present, no path or version dependence, negative `notContains` and `mustNotExecute` assertions present, ordered-node assertions where the flow has order) and it says plainly that it is not schema validation. It was **not built**: QAVA does not author or receive AI Studio tests today, so no product requirement exists. Building it is a product decision, and inventing a schema to make it look complete is ruled out.

## Boundaries
No ATLAS execution, no claim that QAVA validates agent outcomes (replay skips live services), no Oracle endorsement. The reviewer, if wanted, would operate on files supplied as data. Licence conditions of UPL-1.0 (retain notice) apply if any text is reproduced; this document paraphrases and quotes no passage.
