"""Jira export + Slack plugin: URL gating inside the call, request shaping, error mapping, secrets."""
import asyncio
import json

import httpx
import pytest

import core.jira_exporter as jx
from core.url_safety import UnsafeURLError
from plugins.jira import JiraPlugin
from plugins.base import Capability
from plugins.slack import SlackPlugin, _mrkdwn

JIRA = "https://acme.atlassian.net"
TOKEN = "SECRET-API-TOKEN-123"


@pytest.fixture(autouse=True)
def _public_urls(monkeypatch):
    """Resolve nothing over the network: treat every https URL as public unless a test says otherwise.
    Also disables resolve_pinned_target's own DNS-pinning lookup, so it returns the URL unpinned
    (same shape as before pinning existed) rather than resolving real hostnames in tests."""
    import core.url_safety as us
    real_validate = us.validate_outbound_url
    real_pin = us.resolve_pinned_target
    monkeypatch.setattr(us, "validate_outbound_url", lambda url, **kw: real_validate(url, resolve=False, **kw))
    monkeypatch.setattr(us, "resolve_pinned_target", lambda url, **kw: real_pin(url, resolve=False, **kw))


def _mock(monkeypatch, handler):
    real = httpx.AsyncClient

    def factory(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return real(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


def _run(coro):
    return asyncio.run(coro)


def _export(cases, **kw):
    args = dict(jira_url=JIRA, username="u@acme.com", api_token=TOKEN, project_key="QA")
    args.update(kw)
    return _run(jx.export_to_jira(cases, **args))


def _ok(request):
    body = json.loads(request.content)
    return httpx.Response(201, json={"key": "QA-" + str(len(body["fields"]["summary"]))})


# ── URL gating happens inside the call ───────────────────────────────────────

@pytest.mark.parametrize("url", ["http://169.254.169.254", "http://127.0.0.1:8000", "https://10.0.0.5", "ftp://x.example.com",
                                 "https://user:pw@acme.atlassian.net"])
def test_unsafe_urls_are_refused_before_any_request(monkeypatch, url):
    def never(request):
        raise AssertionError("a request was made to an unsafe URL")

    _mock(monkeypatch, never)
    with pytest.raises(UnsafeURLError):
        _export([{"tc_id": "T1"}], jira_url=url)


def test_the_plugin_turns_an_unsafe_url_into_a_failed_result(monkeypatch):
    plugin = JiraPlugin()
    plugin.configure({"url": "http://localhost:9000", "username": "u", "api_token": TOKEN, "project_key": "QA"})
    result = _run(plugin.execute(Capability.EXPORT_TEST_CASES, {"test_cases": [{"tc_id": "T1"}]}))
    assert result["success"] is False and "internal host" in result["error"]
    assert TOKEN not in json.dumps(result)


# ── request shaping ──────────────────────────────────────────────────────────

def test_summary_is_one_line_labels_are_clean_and_lists_are_not_split_into_characters(monkeypatch):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(201, json={"key": "QA-1"})

    _mock(monkeypatch, handler)
    result = _export([{"tc_id": "TC\n-1", "tc_name": "Create PO\nand approve\t it", "test_type": "",
                       "preconditions": "Logged in as buyer", "steps": ["open", {"action": "save", "expected_result": "saved"}],
                       "priority": "P1"}])
    assert result["created"] == 1 and result["failed"] == 0
    fields = seen[0]["fields"]
    assert "\n" not in fields["summary"] and fields["summary"] == "[TC -1] Create PO and approve it"
    assert "" not in fields["labels"] and fields["labels"] == ["oracle-fusion", "oracle-ai-assistant"]
    pre = [b for b in fields["description"]["content"] if b["type"] == "bulletList"][0]
    assert len(pre["content"]) == 1                                  # one precondition, not 18 characters
    steps = [b for b in fields["description"]["content"] if b["type"] == "bulletList"][1]
    assert [i["content"][0]["content"][0]["text"] for i in steps["content"]] == ["Step 1: open", "Step 2: save → saved"]
    assert fields["priority"] == {"name": "Highest"}


def test_project_key_is_normalised_and_validated(monkeypatch):
    keys = []
    _mock(monkeypatch, lambda r: (keys.append(json.loads(r.content)["fields"]["project"]["key"]),
                                  httpx.Response(201, json={"key": "QA-1"}))[1])
    _export([{"tc_id": "T"}], project_key=" qa ")
    assert keys == ["QA"]
    bad = _export([{"tc_id": "T"}], project_key="Q A; DROP")
    assert bad["created"] == 0 and "project key looks invalid" in bad["errors"][0]["error"]


def test_a_priority_rejected_by_the_projects_scheme_is_retried_without_it(monkeypatch):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if "priority" in body["fields"]:
            return httpx.Response(400, json={"errors": {"priority": "Priority name 'Highest' is not valid"}})
        return httpx.Response(201, json={"key": "QA-9"})

    _mock(monkeypatch, handler)
    result = _export([{"tc_id": "T1", "priority": "P1"}])
    assert result["created"] == 1 and len(bodies) == 2 and "priority" not in bodies[1]["fields"]


def test_rate_limits_wait_for_retry_after_then_succeed(monkeypatch):
    calls, waits = [], []

    async def fake_sleep(s):
        waits.append(s)

    monkeypatch.setattr(jx.asyncio, "sleep", fake_sleep)

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(201, json={"key": "QA-3"})

    _mock(monkeypatch, handler)
    result = _export([{"tc_id": "T1"}])
    assert result["created"] == 1 and waits == [7.0, 7.0]


def test_retry_after_is_bounded(monkeypatch):
    waits = []

    async def fake_sleep(s):
        waits.append(s)

    monkeypatch.setattr(jx.asyncio, "sleep", fake_sleep)
    _mock(monkeypatch, lambda r: httpx.Response(429, headers={"Retry-After": "86400"}))
    result = _export([{"tc_id": "T1"}])
    assert result["failed"] == 1 and max(waits) == jx._MAX_RETRY_WAIT_SECONDS


# ── error mapping / secrets ──────────────────────────────────────────────────

@pytest.mark.parametrize("status, fragment", [(401, "rejected the credentials"), (403, "not permitted to create issues in project QA"),
                                              (404, "did not find the site or project")])
def test_common_failures_have_actionable_messages(monkeypatch, status, fragment):
    _mock(monkeypatch, lambda r: httpx.Response(status, text="<html>internal detail</html>"))
    result = _export([{"tc_id": "T1"}])
    assert result["created"] == 0 and fragment in result["errors"][0]["error"]
    assert "internal detail" not in result["errors"][0]["error"]


def test_a_redirect_is_reported_not_followed(monkeypatch):
    hits = []

    def handler(request):
        hits.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data"})

    _mock(monkeypatch, handler)
    result = _export([{"tc_id": "T1"}])
    assert hits == [JIRA + "/rest/api/3/issue"]                    # the Location was never requested
    assert "redirected the request (HTTP 302)" in result["errors"][0]["error"]


def test_transport_errors_do_not_echo_the_url_or_token(monkeypatch):
    def handler(request):
        raise httpx.ConnectError(f"cannot connect to {request.url} with {TOKEN}")

    _mock(monkeypatch, handler)
    result = _export([{"tc_id": "T1"}])
    blob = json.dumps(result)
    assert TOKEN not in blob and "atlassian" not in blob and "ConnectError" in blob


def test_the_number_of_issues_per_export_is_capped_and_the_remainder_reported(monkeypatch):
    _mock(monkeypatch, _ok)
    cases = [{"tc_id": f"T{i}"} for i in range(jx.MAX_ISSUES_PER_EXPORT + 5)]
    result = _export(cases)
    assert result["created"] == jx.MAX_ISSUES_PER_EXPORT
    assert any("5 were not sent" in e["error"] for e in result["errors"])


def test_non_dict_test_cases_are_ignored(monkeypatch):
    _mock(monkeypatch, _ok)
    assert _export(["junk", None, {"tc_id": "T1"}])["created"] == 1


# ── Slack ────────────────────────────────────────────────────────────────────

def _slack(url="https://hooks.slack.com/services/T000/B000/SECRETPATH"):
    plugin = SlackPlugin()
    plugin.configure({"webhook_url": url})
    return plugin


def test_slack_refuses_a_private_webhook_without_calling_it(monkeypatch):
    def never(request):
        raise AssertionError("posted to an internal address")

    _mock(monkeypatch, never)
    result = _run(_slack("http://10.1.2.3/hook").execute(Capability.NOTIFY_COMPLETION, {"job_type": "x"}))
    assert result["success"] is False and "private or internal" in result["error"]


def test_slack_failures_never_contain_the_webhook_url(monkeypatch):
    def handler(request):
        raise httpx.ConnectError(f"failed: {request.url}")

    _mock(monkeypatch, handler)
    result = _run(_slack().execute(Capability.NOTIFY_COMPLETION, {"job_type": "x"}))
    assert result["success"] is False and "SECRETPATH" not in json.dumps(result)


def test_slack_reports_a_non_200_response(monkeypatch):
    _mock(monkeypatch, lambda r: httpx.Response(404, text="no_service"))
    result = _run(_slack().execute(Capability.NOTIFY_COMPLETION, {"job_type": "x"}))
    assert result == {"success": False, "error": "Slack returned HTTP 404."}


def test_slack_message_escapes_user_text_and_states_the_real_status(monkeypatch):
    sent = []
    _mock(monkeypatch, lambda r: (sent.append(json.loads(r.content)), httpx.Response(200, text="ok"))[1])
    payload = {"job_type": "test_generation <!channel>", "status": "failed", "module": "AP & <@U123>", "job_id": "j1",
               "stats": {"tc_count": 4}}
    assert _run(_slack().execute(Capability.NOTIFY_COMPLETION, payload))["success"] is True
    text = json.dumps(sent[0])
    assert "<!channel>" not in text.lower() and "<@U123>" not in text and "&lt;!channel&gt;" in text.lower()
    assert ":x:" in text and "completed" not in sent[0]["blocks"][0]["text"]["text"]


def test_mrkdwn_helper():
    assert _mrkdwn("a<b>&c") == "a&lt;b&gt;&amp;c" and _mrkdwn(None) == ""
