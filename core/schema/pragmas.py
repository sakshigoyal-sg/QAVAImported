"""Connection pragmas that open the main schema script.

SQL text moved verbatim out of core/database.py::init_db() (CR-03). Statement
text and order are pinned by tests/test_schema_snapshot.py; do not reformat.
Each constant is one contiguous run of statements named after its first object.
The exact execution order lives in core/schema/steps.py.
"""

PRAGMAS = """
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
"""
