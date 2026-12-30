"""Centralized path resolution for the handover package.

All paths default to locations inside the handover root and can be overridden via environment variables:
- SEA_HANDOVER_ROOT: root directory of this package (default: auto-detected from this file)
- SEA_DATA_DIR:      data directory (default: <root>/data/sea-queries-v2)
- SEA_OUTPUTS_DIR:   working outputs and caches (default: <root>/outputs)
- SEA_MODELS_DIR:    local models directory (default: <root>/models)
- QWEN_MODEL_DIR:    directory containing local Qwen3-Reranker-* folders (optional; falls back to HuggingFace IDs)
"""
from __future__ import annotations

import os
from pathlib import Path


def _env_path(name: str, default: Path) -> Path:
    val = os.environ.get(name, "").strip()
    return Path(val).expanduser().resolve() if val else default


ROOT = _env_path("SEA_HANDOVER_ROOT", Path(__file__).resolve().parents[2])
DATA_DIR = _env_path("SEA_DATA_DIR", ROOT / "data" / "sea-queries-v2")
OUTPUTS_DIR = _env_path("SEA_OUTPUTS_DIR", ROOT / "outputs")
MODELS_DIR = _env_path("SEA_MODELS_DIR", ROOT / "models")

# Data generation paths
DATA_GEN_WORK = OUTPUTS_DIR / "data_gen"
DATA_GEN_CACHE = DATA_GEN_WORK / "cache"
DATA_GEN_RELEASE = DATA_DIR / "queries"
DATA_GEN_USAGE = OUTPUTS_DIR / "api-usage" / "data_gen"
DATA_GEN_CRITERIA = Path(__file__).resolve().parent / "data_gen" / "criteria"
GLOTLID_MODEL = MODELS_DIR / "glotlid" / "model_v4.ftz"

# Query planning paths
QUERIES_DIR = DATA_DIR / "queries"
REWRITES_DIR = QUERIES_DIR / "rewrites"
ROUND2_QUERIES_DIR = DATA_DIR / "round2_queries"
ROUND1_RESPONSES_DIR = DATA_DIR / "responses" / "round1"
ROUND2_RESPONSES_DIR = DATA_DIR / "responses" / "round2" / "rewrites"
QPLAN_WORK = OUTPUTS_DIR / "query_plan"
QPLAN_CACHE = QPLAN_WORK / "llm-cache"
QPLAN_USAGE = OUTPUTS_DIR / "api-usage" / "query_plan"


def resolve_qwen_reranker(size: str) -> str:
    """Return a local Qwen3-Reranker path if present, otherwise the HuggingFace repo ID."""
    folder = f"Qwen3-Reranker-{size}"
    candidates = []
    env_dir = os.environ.get("QWEN_MODEL_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir).expanduser() / folder)
    candidates.extend([
        MODELS_DIR / "Qwen" / folder,
        Path.home() / "hub" / "Qwen" / folder,
    ])
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return f"Qwen/{folder}"
