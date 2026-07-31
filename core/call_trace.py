"""
Per-job LLM call tracing (2026-07-30 — detailed logging for post-mortem
analysis of test generation and release impact analysis jobs).

Problem this solves: the existing diagnostics mechanism (test_generator.py's
_chunk_trace / _record_chunk) only records pass/fail + case count per
chunk — never the actual prompt sent, the raw response, per-attempt token
usage, latency, or which specific fallback provider ultimately served the
call. When a job produces an unexpected result (too few cases, a chunk
degraded silently, a fallback fired), there was no way to see WHY without
re-running with a debugger attached.

Design: a job binds a shared, thread-safe list (`bind_trace`) before
dispatching work — including work submitted to a ThreadPoolExecutor, since
each pool worker thread calls bind_trace() again at the very start of its
task. call_ai() (core/test_generator.py) calls record_call() after every
attempt, success or failure, with no signature change needed at any of its
many call sites — record_call() is a no-op if nothing is bound (e.g. the
conversational test-gen chat, or sample_run.py's mocked calls), so this is
purely additive and never changes control flow or return values.

Logging only — must never raise, never change what a caller receives back.
"""
import threading

_local = threading.local()


def bind_trace(trace_list: list, lock: threading.Lock) -> None:
    """Point this thread's LLM calls at a shared, job-scoped trace list.
    Must be called again at the start of each ThreadPoolExecutor worker task
    — threading.local() is per OS thread, and pool threads are reused across
    tasks, so a stale binding from a previous job could otherwise leak."""
    _local.sink = (trace_list, lock)


def unbind_trace() -> None:
    _local.sink = None


def record_call(**fields) -> None:
    """Append one record to the currently-bound trace, if any. Never raises —
    a logging failure must not take down the LLM call it's describing."""
    sink = getattr(_local, "sink", None)
    if not sink:
        return
    trace_list, lock = sink
    try:
        with lock:
            trace_list.append(fields)
    except Exception:
        pass


def new_trace() -> tuple:
    """Convenience for job entry points: returns (list, lock) ready to bind."""
    return [], threading.Lock()
