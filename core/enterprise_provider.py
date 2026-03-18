"""
Enterprise provider cascade — selects the best available server-side AI provider.
Priority order: anthropic → gemini → groq → openrouter
Video order: anthropic → gemini → openrouter (Groq has no vision)
"""
import os
import logging

logger = logging.getLogger(__name__)

_PROVIDER_ORDER = ["anthropic", "gemini", "groq", "openrouter"]
_VIDEO_PROVIDER_ORDER = ["anthropic", "gemini", "openrouter"]

_API_KEY_ENVS = {
    "anthropic":  "ANTHROPIC_API_KEY",
    "gemini":     "GOOGLE_API_KEY",
    "groq":       "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}

_DEFAULT_MODELS = {
    "anthropic":  "claude-opus-4-6",
    "gemini":     "gemini-2.5-flash",
    "groq":       "llama-3.3-70b-versatile",
    "openrouter": "meta-llama/llama-3.3-70b-instruct:free",
}


def get_enterprise_providers(video: bool = False) -> list:
    """Return list of (provider, api_key, model) for available server-side providers."""
    order = _VIDEO_PROVIDER_ORDER if video else _PROVIDER_ORDER
    result = []
    for p in order:
        key = os.getenv(_API_KEY_ENVS[p], "").strip()
        if key:
            result.append((p, key, _DEFAULT_MODELS[p]))
    return result


def get_available_provider_names(video: bool = False) -> list:
    """Return just the names of available providers."""
    return [p for p, _, _ in get_enterprise_providers(video=video)]


def is_enterprise_available(video: bool = False) -> bool:
    return len(get_enterprise_providers(video=video)) > 0
