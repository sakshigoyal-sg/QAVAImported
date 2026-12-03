# providers-models: supporting reference

Loaded on demand from SKILL.md.

## Key Files

| File | Role |
|---|---|
| `core/enterprise_provider.py` | `get_enterprise_providers()`, provider priority, `call_ai` |
| `core/settings.py` | Most env var bindings — a plain `_Settings` class (`os.environ.get`), deliberately not pydantic-settings (see the file's own comment); a few RAG flags are read directly via `os.environ` in their own modules instead |
| `core/debate_engine.py` | `_has_key()`, `_call_provider()` — provider-by-name calling |
| `core/copilot/rag/query_engine.py` | Copilot provider fallback chain |
| `.env` | API keys and configuration (never commit) |
