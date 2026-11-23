"""G1-6: strip high-confidence PII from customer content before it reaches an external LLM."""
import pytest


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("ENABLE_DATA_MINIMIZATION", "true")


@pytest.fixture
def disabled(monkeypatch):
    monkeypatch.delenv("ENABLE_DATA_MINIMIZATION", raising=False)


def test_disabled_by_default_is_a_no_op(disabled):
    from core.data_minimization import minimize, minimize_text
    text = "Contact j.smith@example.com or card 4111 1111 1111 1111 or SSN 123-45-6789."
    out, counts = minimize(text)
    assert out == text
    assert counts == {}
    assert minimize_text(text) == text


def test_enabled_redacts_email_ssn_and_luhn_valid_card(enabled):
    from core.data_minimization import minimize
    text = "Contact j.smith@example.com, SSN 123-45-6789, card 4111 1111 1111 1111 for this requirement."
    out, counts = minimize(text)
    assert "j.smith@example.com" not in out
    assert "123-45-6789" not in out
    assert "4111 1111 1111 1111" not in out
    assert out == (
        "Contact [REDACTED_EMAIL], SSN [REDACTED_SSN], card [REDACTED_CARD] for this requirement."
    )
    assert counts == {"email": 1, "ssn": 1, "card": 1}


def test_enabled_leaves_oracle_style_numeric_ids_alone(enabled):
    # PO-2024-10001, AS54888, assignment/employee numbers etc. must not be mistaken
    # for a card number just because they're the right length — only a Luhn-valid
    # digit run is redacted.
    from core.data_minimization import minimize
    text = "PO-2024-10001 for item AS54888, employee EMP-100001, amount 10000000000000"
    out, counts = minimize(text)
    assert out == text
    assert counts == {}


def test_enabled_is_a_no_op_on_text_with_no_pii(enabled):
    from core.data_minimization import minimize_text
    text = "Navigate to Procurement > Purchase Orders > Manage Orders and create a new order."
    assert minimize_text(text) == text


def test_fence_doc_applies_minimization_when_enabled(enabled):
    from core.test_generator import _fence_doc
    out = _fence_doc("Requirement author: j.smith@example.com")
    assert "j.smith@example.com" not in out
    assert "[REDACTED_EMAIL]" in out


def test_fence_doc_unchanged_when_disabled(disabled):
    from core.test_generator import _fence_doc
    out = _fence_doc("Requirement author: j.smith@example.com")
    assert "j.smith@example.com" in out
