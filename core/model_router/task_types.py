from enum import Enum


class TaskType(str, Enum):
    TEST_GENERATION  = "test_generation"
    IMPACT_ANALYSIS  = "impact_analysis"
    FDD              = "fdd"
    VIDEO_ANALYSIS   = "video_analysis"
    EMBEDDING        = "embedding"
    RERANKING        = "reranking"
    CHAT             = "chat"
    EVALUATION       = "evaluation"
    DEBATE_CRITIQUE  = "debate_critique"
    SCENARIO_BUILD   = "scenario_build"
    DOCUMENT_INGEST  = "document_ingest"
