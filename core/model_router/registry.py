"""
Model registry: known models with cost, latency, and quality characteristics.
Quality scores are per-task (0.0–1.0) derived from internal benchmarks.
Cost figures are USD per 1k tokens (input, output).
"""
from typing import Dict, Optional

# provider → model → capabilities
KNOWN_MODELS: Dict[str, Dict[str, dict]] = {
    "anthropic": {
        "claude-sonnet-4-6": {
            "context_window": 200000,
            "cost_per_1k_input":  0.003,
            "cost_per_1k_output": 0.015,
            "avg_latency_ms": 2200,
            "quality": {
                "test_generation": 0.93, "impact_analysis": 0.95, "fdd": 0.91,
                "chat": 0.91, "scenario_build": 0.92, "debate_critique": 0.90,
                "document_ingest": 0.88, "evaluation": 0.85,
            },
        },
        "claude-opus-4-8": {
            "context_window": 200000,
            "cost_per_1k_input":  0.015,
            "cost_per_1k_output": 0.075,
            "avg_latency_ms": 4000,
            "quality": {
                "test_generation": 0.97, "impact_analysis": 0.98, "fdd": 0.96,
                "chat": 0.96, "scenario_build": 0.97, "debate_critique": 0.96,
            },
        },
        "claude-haiku-4-5-20251001": {
            "context_window": 200000,
            "cost_per_1k_input":  0.0008,
            "cost_per_1k_output": 0.004,
            "avg_latency_ms": 700,
            "quality": {
                "test_generation": 0.76, "impact_analysis": 0.78, "evaluation": 0.72,
                "chat": 0.78, "document_ingest": 0.80,
            },
        },
    },
    "openai": {
        "gpt-4o": {
            "context_window": 128000,
            "cost_per_1k_input":  0.005,
            "cost_per_1k_output": 0.015,
            "avg_latency_ms": 1500,
            "quality": {
                "test_generation": 0.88, "impact_analysis": 0.90, "fdd": 0.87,
                "embedding": 0.95, "chat": 0.88, "evaluation": 0.83,
            },
        },
        "gpt-4o-mini": {
            "context_window": 128000,
            "cost_per_1k_input":  0.00015,
            "cost_per_1k_output": 0.0006,
            "avg_latency_ms": 600,
            "quality": {
                "test_generation": 0.74, "chat": 0.75, "evaluation": 0.70,
                "document_ingest": 0.74,
            },
        },
        "text-embedding-3-small": {
            "context_window": 8191,
            "cost_per_1k_input":  0.00002,
            "cost_per_1k_output": 0.0,
            "avg_latency_ms": 200,
            "quality": {"embedding": 0.92},
        },
    },
    # 2026-09-27: both Groq model ids below (llama-3.3-70b-versatile,
    # llama-3.1-8b-instant) were confirmed retired from Groq's live catalog
    # (a real impact-analysis job 404'd — GET /openai/v1/models no longer
    # lists either). Renamed to the confirmed-available replacements; the
    # cost/quality figures are carried over UNVERIFIED from the old models,
    # not re-benchmarked against the new ones — re-benchmark before trusting
    # ModelRouter's routing decisions here.
    "groq": {
        "openai/gpt-oss-120b": {
            "context_window": 128000,
            "cost_per_1k_input":  0.00059,
            "cost_per_1k_output": 0.00079,
            "avg_latency_ms": 350,
            "quality": {
                "test_generation": 0.77, "impact_analysis": 0.79,
                "chat": 0.78, "debate_critique": 0.75, "evaluation": 0.70,
            },
        },
        "openai/gpt-oss-20b": {
            "context_window": 128000,
            "cost_per_1k_input":  0.00005,
            "cost_per_1k_output": 0.00008,
            "avg_latency_ms": 150,
            "quality": {
                "chat": 0.68, "evaluation": 0.62, "document_ingest": 0.65,
            },
        },
    },
    "gemini": {
        "gemini-2.5-flash": {
            "context_window": 1000000,
            "cost_per_1k_input":  0.00015,
            "cost_per_1k_output": 0.0006,
            "avg_latency_ms": 1200,
            "quality": {
                "test_generation": 0.83, "impact_analysis": 0.85, "fdd": 0.81,
                "chat": 0.82, "video_analysis": 0.88,
            },
        },
        "gemini-2.0-flash": {
            "context_window": 1000000,
            "cost_per_1k_input":  0.0001,
            "cost_per_1k_output": 0.0004,
            "avg_latency_ms": 900,
            "quality": {
                "test_generation": 0.78, "chat": 0.78, "video_analysis": 0.82,
            },
        },
    },
}


def get_model_info(provider: str, model: str) -> Optional[dict]:
    return KNOWN_MODELS.get(provider, {}).get(model)


def get_quality_score(provider: str, model: str, task_type: str) -> float:
    info = get_model_info(provider, model)
    if not info:
        return 0.70  # conservative default for unknown models
    return info["quality"].get(task_type, 0.70)


def get_cost_estimate(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    info = get_model_info(provider, model)
    if not info:
        return 0.0
    inp = info["cost_per_1k_input"]  * input_tokens  / 1000
    out = info["cost_per_1k_output"] * output_tokens / 1000
    return round(inp + out, 6)
