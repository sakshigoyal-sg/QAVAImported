"""QAVA Automation Studio.

The platform-neutral automation product inside QAVA: one canonical test model
(``model.py``, schema ``qava.flow/1``), application adapters that add
application-specific reliability (``adapters.py``), a project-scoped store
(``store.py``), an execution engine that is honest about what it verified
(``engine.py``) driven by a real Playwright driver (``playwright_driver.py``)
in a worker process (``worker.py``) or a customer-hosted agent
(``agent_cli.py``), discovery and AI-assist agents (``discovery.py``,
``agents.py``), and the HTTP API (``routes.py``).

Design notes and the capability matrix live in
docs/architecture/automation-studio/ (09-capability-matrix.md and later).

Ported (not imported) from fusion_test_studio/: locator scoring, the
exactly-one-visible resolution rule, approved-host navigation routing and
capture-time redaction. fusion_test_studio/ stays frozen and isolated.
"""
