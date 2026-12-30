"""Data generation paths and JSONL helpers (thin adapter over sea_search.paths & sea_search.io)."""
from __future__ import annotations

from pathlib import Path

from ..io import append_jsonl, iter_jsonl, read_jsonl, write_jsonl
from ..paths import (
    DATA_GEN_CACHE as CACHE,
    DATA_GEN_CRITERIA as CRITERIA,
    DATA_GEN_RELEASE as RELEASE,
    DATA_GEN_USAGE as USAGE,
    DATA_GEN_WORK as WORK,
    MODELS_DIR as MODELS,
    OUTPUTS_DIR as OUTPUTS,
    ROOT,
)

__all__ = [
    "ROOT", "OUTPUTS", "WORK", "CACHE", "MODELS", "RELEASE", "USAGE", "CRITERIA",
    "work_dir", "cache_dir", "iter_jsonl", "read_jsonl", "write_jsonl", "append_jsonl",
]


def work_dir(scale: str) -> Path:
    """Working directory for a scale (`outputs/data_gen/<scale>/`), created if missing."""
    if not scale or not scale.replace("_", "").replace("-", "").isalnum():
        raise ValueError(f"bad scale name {scale!r}")
    d = WORK / scale
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir(name: str) -> Path:
    """Shared cache directory (`outputs/data_gen/cache/<name>/`), created if missing."""
    d = CACHE / name
    d.mkdir(parents=True, exist_ok=True)
    return d
