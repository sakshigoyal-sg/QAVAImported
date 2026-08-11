"""Shared pytest setup — puts the repo root on sys.path once, so individual
test files don't each need their own sys.path.insert(0, os.path.dirname(...))
boilerplate, and `pytest tests/` works as a single command across all of them.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
