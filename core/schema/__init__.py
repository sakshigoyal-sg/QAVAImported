"""Database schema as ordered, named steps (CR-03).

core.database.init_db() is a small runner over `steps.CONNECTED_STEPS` and
`steps.POST_CONNECTION_HOOKS`. Table DDL is grouped by domain (identity, jobs,
knowledge, automation, system, triggers, indexes); the order in steps.py is the
contract and is pinned by tests/test_schema_snapshot.py. No table definition is
changed by this layout.
"""
