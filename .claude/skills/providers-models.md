# Skill: Providers & Model Configuration

Use this skill when the user asks about adding a new AI provider, model selection, API key setup, OCI configuration, provider fallback behaviour, or which provider/model to use for a specific task.

---

## Supported Providers (8 total)

| Provider | Key Env Var | Best For | Vision |
|---|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | Quality generation, synthesis, debate primary | ✅ |
| `openai` | `OPENAI_API_KEY` | General purpose, vision | ✅ |
| `groq` | `GROQ_API_KEY` | Speed, debate secondary, cheap | ❌ |
| `gemini` | `GOOGLE_API_KEY` | Long context, video, cheap | ✅ |
| `oci` | see OCI section | Enterprise / no internet | ❌ |
| `openrouter` | `OPENROUTER_API_KEY` | Access to many models via one key | ✅ |
| `togetherai` | `TOGETHER_API_KEY` | Open-source models | ✅ |
| `cerebras` | `CEREBRAS_API_KEY` | Ultra-fast inference | ❌ |

Provider discovery: `get_enterprise_providers()` in `core/enterprise_provider.py` returns all providers with a set API key, sorted by priority.

---

## Provider Priority (for auto-selection)

1. Anthropic (highest quality)
2. OCI (enterprise, secure)
3. OpenAI
4. Gemini
5. Groq (fastest, cheapest)
6. OpenRouter / TogetherAI / Cerebras

---

## Model Recommendations per Task

Updated 2026-08-12 — a 2026-07-11 perf finding moved schema-constrained JSON
generation (test generation, impact analysis) off Opus and onto Sonnet: see
the comment above `DEFAULT_MODELS` in `core/test_generator.py`
("Sonnet is 2-3x faster [than Opus for this workload]").

| Task | Recommended | Reason |
|---|---|---|
| Test generation (full) | `claude-sonnet-4-6` | Structured JSON + Oracle knowledge, 2-3x faster than Opus for this workload |
| Impact analysis | `claude-sonnet-4-6` | Same finding — multi-module reasoning doesn't need Opus here |
| Video analysis (vision) | `claude-opus-4-8` or `gpt-4o` | Vision quality — Opus stays the default for vision-specific tasks |
| Document extraction | `claude-haiku-4-5-20251001` | Fast, cheap, good enough |
| Copilot queries | Primary provider default | Context-dependent |
| Agent monitoring | `claude-haiku-4-5-20251001` | Cost-efficient, simple tasks |
| Debate secondary | `llama-3.3-70b-versatile` (Groq) | Different architecture = better disagreement |

---

## OCI Configuration (.env)

```bash
OCI_COMPARTMENT_ID=ocid1.compartment.oc1..xxxxx
OCI_CONFIG_PROFILE=DEFAULT           # or path to config file
OCI_REGION=us-chicago-1
OCI_MODEL_ID=cohere.command-r-plus   # or meta.llama-3-70b-instruct
```

OCI uses Oracle's GenAI service. Requires OCI CLI configured and `oci-sdk` installed.

---

## Fallback Chain (debate + copilot)

When a provider call fails with billing/quota/auth error:
1. Log warning
2. Try next available provider (in priority order, same key check)
3. If all exhausted → raise `RuntimeError`

Transient errors (network timeout, 500) are retried 2× with backoff via `_call_with_retry()` in `core/test_generator.py`.

---

## Adding a New Provider

1. Add API key env var to `.env` and `core/settings.py`
2. Add `_has_key()` check in `core/debate_engine.py`
3. Add `_call_<provider>()` function in `core/debate_engine.py` and `core/copilot/rag/query_engine.py`
4. Add to `PROVIDER_PRIORITY` in `core/enterprise_provider.py`
5. Add to `get_enterprise_providers()` list

---

## Default Models per Provider (if user doesn't specify)

```python
# In core/test_generator.py (verified 2026-08-12)
DEFAULT_MODELS = {
    "anthropic":  "claude-sonnet-4-6",
    "openai":     "gpt-4o",
    "groq":       "llama-3.3-70b-versatile",
    "openrouter": "google/gemma-4-31b-it:free",
    "gemini":     "gemini-2.5-flash",
    "oci":        "cohere.command-r-plus",
    "cerebras":   "gpt-oss-120b",
    "togetherai": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
}
```
`core/enterprise_provider.py` has its own separate `_DEFAULT_MODELS` for the
enterprise call path — check both if debugging a model-selection mismatch,
they are not guaranteed to be kept in sync with each other by convention.

---

## Checking Provider Status

```bash
# Via health endpoint
curl http://localhost:8000/health
# → supported_providers lists all providers with valid keys

# Via enterprise status
curl -H "Authorization: Bearer <token>" http://localhost:8000/enterprise/status
```

---

## Key Files

| File | Role |
|---|---|
| `core/enterprise_provider.py` | `get_enterprise_providers()`, provider priority, `call_ai` |
| `core/settings.py` | Most env var bindings — a plain `_Settings` class (`os.environ.get`), deliberately not pydantic-settings (see the file's own comment); a few RAG flags are read directly via `os.environ` in their own modules instead |
| `core/debate_engine.py` | `_has_key()`, `_call_provider()` — provider-by-name calling |
| `core/copilot/rag/query_engine.py` | Copilot provider fallback chain |
| `.env` | API keys and configuration (never commit) |
