---
paths:
  - "core/automation_studio/**"
  - "automation/**"
  - "fusion_test_studio/**"
---

Read `docs/reference/automation-studio-rules.md` first. New step types go in `core/automation_studio/model.py::ACTIONS`; API steps run in the engine and never retry data-changing calls; secrets use `${secret:NAME}` and stay masked; ambiguous locators are fixed by pointing, never guessed. Fusion Test Studio is isolated: see `docs/architecture/fusion-test-studio.md`.
