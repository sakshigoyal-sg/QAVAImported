"""Automation Studio Test Discovery: the AI extraction path (``discovery.extract_processes_ai``).

No server, no browser, no database -- ``llm`` is injected directly (see
``discovery.py:213``'s ``extract_processes_ai(sources, llm=None)``), following the same
scripted-callable mock pattern used by ``tests/test_config_platform_api.py`` and
``tests/test_fscr_session.py``. The real call signature (confirmed by reading
``discovery.py``) is positional: ``llm(system, tools, messages, state, max_tokens)``.
"""
from core.automation_studio.discovery import extract_processes_ai

SOURCE_TEXT = (
    "The Accounts Payable clerk selects the Submit Invoice button to send it for approval. "
    "The system displays a confirmation message once the invoice is submitted. "
    "This step is not part of the quoted text at all."
)

SOURCES = [{"id": 1, "title": "AP Process Notes", "text": SOURCE_TEXT}]


def _tool_use_response(processes):
    return {"provider": "mock", "model": "mock-1",
            "content": [{"type": "tool_use", "id": "t1", "name": "report_processes",
                        "input": {"processes": processes}}]}


def test_valid_quoted_steps_produce_the_expected_process():
    def mock_llm(system, tools, messages, state, max_tokens):
        assert tools and tools[0]["name"] == "report_processes"
        assert max_tokens == 6000
        return _tool_use_response([{
            "name": "Submit invoice for approval",
            "domain": "Finance",
            "steps": [
                {"name": "Clerk submits the invoice", "actor": "AP Clerk", "kind": "transaction",
                 "source_id": 1, "quote": "selects the Submit Invoice button to send it for approval"},
                {"name": "System confirms submission", "kind": "validation",
                 "source_id": 1, "quote": "displays a confirmation message once the invoice is submitted"},
            ],
        }])

    processes, stats = extract_processes_ai(SOURCES, llm=mock_llm)
    assert stats["dropped_unsupported_steps"] == 0
    assert stats["provider"] == "mock" and stats["model"] == "mock-1"
    assert len(processes) == 1
    proc = processes[0]
    assert proc["name"] == "Submit invoice for approval"
    assert proc["domain"] == "Finance"
    assert proc["generated_by"] == "ai"
    assert len(proc["steps"]) == 2
    assert proc["source_ids"] == [1]
    assert "AP Clerk" in proc["actors"]


def test_step_with_a_quote_not_in_the_source_is_dropped_and_counted():
    def mock_llm(system, tools, messages, state, max_tokens):
        return _tool_use_response([{
            "name": "Submit invoice for approval",
            "steps": [
                {"name": "Clerk submits the invoice", "kind": "transaction",
                 "source_id": 1, "quote": "selects the Submit Invoice button to send it for approval"},
                {"name": "System confirms submission", "kind": "validation",
                 "source_id": 1, "quote": "displays a confirmation message once the invoice is submitted"},
                {"name": "Fabricated step not in the source", "kind": "activity",
                 "source_id": 1, "quote": "this text was never written anywhere in the source document"},
            ],
        }])

    processes, stats = extract_processes_ai(SOURCES, llm=mock_llm)
    assert stats["dropped_unsupported_steps"] == 1
    assert len(processes) == 1
    assert len(processes[0]["steps"]) == 2


def test_process_left_with_fewer_than_two_supported_steps_is_excluded_entirely():
    def mock_llm(system, tools, messages, state, max_tokens):
        return _tool_use_response([{
            "name": "Thin process",
            "steps": [
                {"name": "Only step", "kind": "transaction",
                 "source_id": 1, "quote": "selects the Submit Invoice button to send it for approval"},
                {"name": "Fabricated step", "kind": "activity",
                 "source_id": 1, "quote": "nothing resembling this appears in the source"},
            ],
        }])

    processes, stats = extract_processes_ai(SOURCES, llm=mock_llm)
    assert stats["dropped_unsupported_steps"] == 1
    assert processes == []


def test_no_tool_use_at_all_raises():
    def mock_llm(system, tools, messages, state, max_tokens):
        return {"provider": "mock", "model": "mock-1", "content": [{"type": "text", "text": "I found nothing."}]}

    try:
        extract_processes_ai(SOURCES, llm=mock_llm)
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        assert "did not report" in str(e)
