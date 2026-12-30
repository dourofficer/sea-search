"""Configuration, constants, and dataset loaders for the two-round query planning pipeline."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from .. import llm
from ..io import read_jsonl
from ..paths import (
    QPLAN_CACHE,
    QPLAN_USAGE,
    QPLAN_WORK,
    QUERIES_DIR,
    REWRITES_DIR,
    ROUND1_RESPONSES_DIR,
    ROUND2_QUERIES_DIR,
    ROUND2_RESPONSES_DIR,
)

QUESTION_FILES = {"native": "test.jsonl", "xlang": "test.xlang.jsonl"}
VARIANT_FILES = {"native": "test.variants.jsonl", "xlang": "test.xlang.variants.jsonl"}
ROUND1_RESPONSE_FILES = [
    "original/test.jsonl",
    "original/test.xlang.jsonl",
    "rewrites/test.variants.jsonl",
    "rewrites/test.xlang.variants.jsonl",
]
ROUND2_RESPONSE_FILES = ["test.gap.jsonl", "test.xlang.gap.jsonl"]
RERANKERS = {"0.6B": "Qwen3-Reranker-0.6B", "4B": "Qwen3-Reranker-4B", "8B": "Qwen3-Reranker-8B"}

CONTENT_CAP = 3000          # per-document character cap for reranking, answering, and fact judging
BASELINE_K = 5              # max candidates per engine search
TOP_K = 5                   # documents passed to the answer model
EXTRA_K = 10                # extra coverage@10 cutoff (also docs shown to the Round-2 gap planner)
PLANNER_DOCS = 10
PLANNER_DOC_CHARS = 1500    # per-document character cap shown to the Round-2 gap planner
MAX_NEW_QUERIES = 4         # max Round-2 gap queries per question
SMOKE_N = 20

OPS = ["single", "bridge", "comparison", "chain", "temporal", "years_between"]
LANGS = ["th", "id", "ms", "fil", "en"]
SEA_LANGS = ("th", "id", "ms", "fil")
HOPS = {"T1": 1, "T2": 2, "T3": 3}
LANG_NAME = {"th": "Thai", "id": "Indonesian", "ms": "Malay", "fil": "Filipino", "en": "English", "vi": "Vietnamese"}
COUNTRY_NAME = {"TH": "Thailand", "ID": "Indonesia", "MY": "Malaysia", "BN": "Brunei", "PH": "Philippines", "VN": "Vietnam"}
COUNTRY_LANG = {"TH": "th", "ID": "id", "MY": "ms", "BN": "ms", "PH": "fil"}
LANG_ALIASES = {"tl": "fil"}
GAP_KIND = "gap"

ALL_R1_ANSWER_CONFIGS = ["original_only", "rerank_0.6B", "rerank_4B", "rerank_8B"]
SELECTION_VARIANTS = ["V0", "V1a", "V1b", "V2", "V3"]


def norm_lang(lang: str | None) -> str:
    """Normalise language tags (e.g. 'tl' -> 'fil', 'zh-CN' -> 'zh')."""
    if not lang:
        return ""
    code = lang.strip().lower().replace("_", "-").split("-")[0]
    return LANG_ALIASES.get(code, code)


def in_scope(qid: str, lang: str) -> bool:
    """In-scope SEA Queries v2 benchmark population (excludes Vietnamese, which had engine lang fallback)."""
    return not qid.startswith("vi-") and lang != "vi"


def is_smoke(smoke_flag: bool | None = None) -> bool:
    if smoke_flag is not None:
        return smoke_flag
    return os.environ.get("SMOKE", "") not in ("", "0")


def work_dir(smoke: bool | None = None, base: Path | None = None) -> Path:
    root = Path(base) if base else QPLAN_WORK
    d = root / ("smoke" if is_smoke(smoke) else "full")
    d.mkdir(parents=True, exist_ok=True)
    return d


def setup_llm(cache_dir: Path | None = None, usage_dir: Path | None = None):
    """Configure sea_search.llm with query_plan's cache and usage ledger."""
    llm.configure(cache_dir=cache_dir or QPLAN_CACHE, usage_dir=usage_dir or QPLAN_USAGE)
    return llm


def load_gold(queries_dir: Path | None = None) -> dict[str, dict]:
    """Load gold question rows (native + cross-language) keyed by question id."""
    qdir = Path(queries_dir) if queries_dir else QUERIES_DIR
    gold: dict[str, dict] = {}
    for fn in QUESTION_FILES.values():
        for r in read_jsonl(qdir / fn):
            gold[r["id"]] = r
    return gold


def build_questions(variant_rows: dict[str, list[dict]], gold: dict[str, dict], *, drop_vi: bool = True) -> list[dict]:
    """Combine rewrite variant rows with gold question metadata, validating variant 0 == original question."""
    out = []
    for st, rows in variant_rows.items():
        for r in rows:
            g = gold[r["id"]]
            if drop_vi and not in_scope(g["id"], g["lang"]):
                continue
            vs = r["variants"]
            if not vs or vs[0]["kind"] != "original" or vs[0]["query"] != g["question"] or r["query"] != g["question"]:
                raise ValueError(f"variant 0 of {r['id']} is not the original question")
            out.append({
                "id": r["id"],
                "set": st,
                "native": st == "native",
                "lang": g["lang"],
                "tier": g["tier"],
                "op": g["op"],
                "country": g["country"],
                "src_id": g.get("src_id"),
                "query": g["question"],
                "rewriter_language": r.get("question_language"),
                "variants": [
                    {
                        "variant_index": i,
                        "query": v["query"],
                        "lang": v["lang"],
                        "lang_norm": norm_lang(v["lang"]),
                        "kind": v["kind"],
                    }
                    for i, v in enumerate(vs)
                ],
            })
    return out


def load_questions(
    *,
    queries_dir: Path | None = None,
    rewrites_dir: Path | None = None,
    drop_vi: bool = True,
) -> list[dict]:
    """Load all in-scope questions with their Round-1 rewrite variants (1,371 without Vietnamese)."""
    rdir = Path(rewrites_dir) if rewrites_dir else REWRITES_DIR
    gold = load_gold(queries_dir)
    variant_rows = {st: read_jsonl(rdir / fn) for st, fn in VARIANT_FILES.items()}
    return build_questions(variant_rows, gold, drop_vi=drop_vi)


def load_rewrite_rows(rewrites_dir: Path | None = None) -> dict[str, dict]:
    """Map question id -> raw Round-1 rewriter row with '_set' ('native' or 'xlang')."""
    rdir = Path(rewrites_dir) if rewrites_dir else REWRITES_DIR
    out: dict[str, dict] = {}
    for st, fn in VARIANT_FILES.items():
        for r in read_jsonl(rdir / fn):
            out[r["id"]] = {**r, "_set": st}
    return out


def target_langs(country: str, local_languages: list[str] | None) -> list[str]:
    """Allowed Round-2 query languages: country's language, other SEA local languages from Round 1, then English."""
    out = [COUNTRY_LANG[country]]
    for code in local_languages or []:
        n = norm_lang(code)
        if n in SEA_LANGS and n not in out:
            out.append(n)
    if "en" not in out:
        out.append("en")
    return out


def smoke_ids(questions: list[dict], n: int = SMOKE_N) -> list[str]:
    """Deterministic stratified smoke sample spread across (op, lang) cells."""
    by: dict[tuple[str, str], list[str]] = {}
    for q in questions:
        by.setdefault((q["op"], q["lang"]), []).append(q["id"])
    out: list[str] = []
    for i in range(n):
        cell = sorted(
            by.get((OPS[i % len(OPS)], LANGS[i % len(LANGS)]), []),
            key=lambda x: hashlib.sha1(x.encode()).hexdigest(),
        )
        pick = next((x for x in cell if x not in out), None)
        if pick:
            out.append(pick)
    # Fallback if custom subset has fewer ops/langs
    if len(out) < min(n, len(questions)):
        rest = sorted(
            (q["id"] for q in questions if q["id"] not in out),
            key=lambda x: hashlib.sha1(x.encode()).hexdigest(),
        )
        out.extend(rest[: n - len(out)])
    return out


def selected_questions(
    *,
    smoke: bool | None = None,
    queries_dir: Path | None = None,
    rewrites_dir: Path | None = None,
    drop_vi: bool = True,
) -> list[dict]:
    qs = load_questions(queries_dir=queries_dir, rewrites_dir=rewrites_dir, drop_vi=drop_vi)
    if is_smoke(smoke):
        keep = set(smoke_ids(qs))
        qs = [q for q in qs if q["id"] in keep]
    return qs


__all__ = [
    "QUERIES_DIR", "REWRITES_DIR", "ROUND2_QUERIES_DIR", "ROUND1_RESPONSES_DIR", "ROUND2_RESPONSES_DIR",
    "QUESTION_FILES", "VARIANT_FILES", "ROUND1_RESPONSE_FILES", "ROUND2_RESPONSE_FILES", "RERANKERS",
    "CONTENT_CAP", "BASELINE_K", "TOP_K", "EXTRA_K", "PLANNER_DOCS", "PLANNER_DOC_CHARS",
    "MAX_NEW_QUERIES", "SMOKE_N", "OPS", "LANGS", "SEA_LANGS", "HOPS", "LANG_NAME", "COUNTRY_NAME",
    "COUNTRY_LANG", "LANG_ALIASES", "GAP_KIND", "ALL_R1_ANSWER_CONFIGS", "SELECTION_VARIANTS",
    "norm_lang", "in_scope", "is_smoke", "work_dir", "setup_llm", "load_gold", "build_questions",
    "load_questions", "load_rewrite_rows", "target_langs", "smoke_ids", "selected_questions",
]
