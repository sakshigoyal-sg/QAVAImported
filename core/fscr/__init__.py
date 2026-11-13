"""
Oracle Fusion Setup and Configuration Registry (FSCR) integration.

FSCR (github.com/oracle/Fusion-Setup-Configuration-Registry, UPL-1.0) is a set
of agent skills: SKILL.md instruction documents plus Python scripts. Its
canonical entry point, router/implementation-router/SKILL.md, is written for an
LLM agent to read, not a program to call. So QAVA never invokes a pillar skill
or script directly: every Fusion action runs inside a router-entered session
(core/fscr/session.py) whose tools (core/fscr/session_tools.py) are the
enforcement boundary. See docs/architecture/config-execution.md and ADR-A/D/E
in docs/DECISIONS.md.

FSCR is vendored at a pinned commit (core/fscr/paths.py::PINNED_COMMIT) under
vendor/fscr/ (gitignored) and run with its own Python 3.10+ interpreter, because
FSCR does not support the Python 3.9 this application targets.
"""
