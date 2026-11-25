"""G1-2 (2026-11-24): generators/fdd_generator.py's _describe_image() calls the
provider SDK directly for multimodal image description, bypassing
core.test_generator.call_ai()'s gateway (an image content block doesn't fit
call_ai's text-only interface). In practice the provider reaching this
function is always the single provider already validated for the whole FDD
job before any file is processed (app.py::_resolve_api_key or
get_enterprise_providers()'s cascade, both allow-list filtered) — but this
test proves the same hard backstop call_ai() and core.copilot.embeddings
already apply at their own dispatch points is also applied here, so a future
caller reaching this function with an unvalidated provider can't silently
send image content to a disallowed one."""
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from generators import fdd_generator as fg


def _tiny_png_path() -> str:
    # Smallest valid PNG (1x1 transparent pixel).
    png_bytes = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
        "890000000a49444154789c6360000002000100ffff03000006000557bfabd400"
        "0000004945454e44ae426082"
    )
    f = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    f.write(png_bytes)
    f.close()
    return f.name


def test_refuses_to_describe_an_image_via_a_disallowed_provider():
    path = _tiny_png_path()
    try:
        fake_client = MagicMock()
        with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=False):
            result = fg._describe_image(fake_client, "anthropic", "claude-sonnet-4-6", path)
        fake_client.messages.create.assert_not_called()
        assert "not approved for customer content" in result
    finally:
        Path(path).unlink(missing_ok=True)


def test_describes_an_image_via_an_allowed_provider():
    path = _tiny_png_path()
    try:
        fake_client = MagicMock()
        fake_response = MagicMock()
        fake_response.content = [MagicMock(text="a login screen with two fields")]
        fake_client.messages.create.return_value = fake_response

        with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=True):
            result = fg._describe_image(fake_client, "anthropic", "claude-sonnet-4-6", path)

        fake_client.messages.create.assert_called_once()
        assert result == "a login screen with two fields"
    finally:
        Path(path).unlink(missing_ok=True)


def test_vision_unsupported_provider_short_circuits_before_the_allowlist_check():
    path = _tiny_png_path()
    try:
        fake_client = MagicMock()
        with patch("core.enterprise_provider.is_provider_allowed_for_customer_content") as mock_allowed:
            result = fg._describe_image(fake_client, "cerebras", "some-model", path)
        mock_allowed.assert_not_called()
        assert "vision not supported" in result
    finally:
        Path(path).unlink(missing_ok=True)
