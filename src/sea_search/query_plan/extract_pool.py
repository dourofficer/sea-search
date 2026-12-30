"""Document extraction and URL-deduplicated pooling for Round 1 and Round 2."""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable
from urllib.parse import urlsplit

from ..io import iter_jsonl, read_jsonl, write_json, write_jsonl
from .config import (
    CONTENT_CAP,
    GAP_KIND,
    ROUND1_RESPONSES_DIR,
    ROUND1_RESPONSE_FILES,
    ROUND2_RESPONSES_DIR,
    ROUND2_RESPONSE_FILES,
    selected_questions,
    work_dir,
)

R1_PRESERVE_FIELDS = (
    "url", "title", "text", "content_chars", "is_full_content",
    "text_from_variant", "text_rank", "n_texts",
)


class JoinError(RuntimeError):
    pass


def slim_doc(c: dict) -> dict:
    return {
        "rank": int(c["rank"]),
        "url": c.get("url") or "",
        "title": c.get("title") or "",
        "text": c.get("text") or "",
        "is_full_content": c.get("is_full_content"),
    }


def norm_url(u: str) -> str:
    """Normalize a URL for deduplication (strip scheme, www., trailing slash, fragment)."""
    if not u:
        return ""
    s = urlsplit(u.strip())
    host = s.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = s.path.rstrip("/")
    return host + path + (("?" + s.query) if s.query else "")


def join_round1_responses(questions: list[dict], response_rows: Iterable[dict]) -> list[dict]:
    """Join Round-1 search response rows to questions on (question_id, variant_index)."""
    want = {(q["id"], v["variant_index"]): v for q in questions for v in q["variants"]}
    got: dict[tuple[str, int], dict] = {}
    for r in response_rows:
        k = (r["question_id"], int(r["variant_index"]))
        if k not in want:
            continue
        if k in got:
            raise JoinError(f"two response rows for {k}")
        v = want[k]
        if r.get("query") != v["query"]:
            raise JoinError(f"query mismatch for {k}: {r.get('query')!r} != {v['query']!r}")
        if r.get("kind") != v["kind"]:
            raise JoinError(f"kind mismatch for {k}: {r.get('kind')!r} != {v['kind']!r}")
        ok = r.get("status") == "ok"
        got[k] = {
            "id": k[0],
            "variant_index": k[1],
            "kind": v["kind"],
            "lang": v["lang"],
            "lang_norm": v["lang_norm"],
            "query": v["query"],
            "status": r.get("status"),
            "req_lang": r.get("lang"),
            "sregion": r.get("sregion"),
            "language_fallback": r.get("language_fallback"),
            "region_fallback": r.get("region_fallback"),
            "docs": [slim_doc(c) for c in (r.get("candidates") or [])] if ok else [],
        }
    missing = [k for k in want if k not in got]
    if missing:
        raise JoinError(f"{len(missing)} variants without a response row, e.g. {missing[:3]}")
    return [got[k] for k in want]


def pool_question(variant_rows: list[dict], cap: int = CONTENT_CAP) -> tuple[list[dict], list[str]]:
    """Deduplicate and pool documents across a question's variants.

    Returns (pooled docs in best-rank order, original-query pool keys in engine order).
    Text rule: original query's occurrence wins; else best-ranked occurrence (lowest variant_index on ties),
    capped to `cap` characters.
    """
    docs: list[dict] = []
    index: dict[str, int] = {}
    original_keys: list[str] = []

    for vr in sorted(variant_rows, key=lambda r: r["variant_index"]):
        if vr["status"] != "ok":
            continue
        is_orig = vr["kind"] == "original"
        vi = vr["variant_index"]
        for d in vr["docs"]:
            key = "u" + norm_url(d["url"])
            hit = {"variant_index": vi, "kind": vr["kind"], "rank": d["rank"]}
            text = d["text"][:cap]
            if key not in index:
                index[key] = len(docs)
                docs.append({
                    "key": key,
                    "url": d["url"],
                    "title": d["title"],
                    "best_rank": d["rank"],
                    "best_rank_variant": vi,
                    "text": text,
                    "content_chars": len(d["text"]),
                    "is_full_content": d.get("is_full_content"),
                    "text_from_variant": vi,
                    "text_rank": d["rank"],
                    "_orig_text": is_orig,
                    "_first": index[key],
                    "_texts": {text},
                    "hits": [hit],
                })
            else:
                p = docs[index[key]]
                p["hits"].append(hit)
                p["_texts"].add(text)
                if d["rank"] < p["best_rank"]:
                    p["best_rank"], p["best_rank_variant"] = d["rank"], vi
                if not p["_orig_text"] and (is_orig or d["rank"] < p["text_rank"]):
                    p.update({
                        "text": text,
                        "content_chars": len(d["text"]),
                        "is_full_content": d.get("is_full_content"),
                        "text_from_variant": vi,
                        "text_rank": d["rank"],
                        "_orig_text": is_orig,
                        "title": d["title"],
                        "url": d["url"],
                    })
            if is_orig and key not in original_keys:
                original_keys.append(key)

    for p in docs:
        p["n_texts"] = len(p.pop("_texts"))
    docs_sorted = sorted(docs, key=lambda p: (p["best_rank"], p["best_rank_variant"], p["_first"]))
    for p in docs:
        p.pop("_orig_text")
        p.pop("_first")
    return docs_sorted, original_keys


def join_round2_responses(planner_rows: list[dict], response_rows: Iterable[dict]) -> dict[str, list[dict]]:
    """Validate and convert Round-2 search responses against planner.jsonl kept queries."""
    want: dict[str, tuple[str, dict]] = {}
    for p in planner_rows:
        for q in p["queries"]:
            want[f"{p['id']}:{q['variant_index']:02d}"] = (p["id"], q)
    got: dict[str, dict] = {}
    for r in response_rows:
        k = r["query_id"]
        if k not in want:
            continue
        if k in got:
            raise JoinError(f"two round-2 response rows for {k}")
        qid, q = want[k]
        if r["question_id"] != qid or r["variant_index"] != q["variant_index"] or r["query"] != q["query"]:
            raise JoinError(f"round-2 response row {k} differs from planner query")
        ok = r.get("status") == "ok"
        got[k] = {
            "id": qid,
            "variant_index": q["variant_index"],
            "kind": GAP_KIND,
            "lang": q["lang"],
            "lang_norm": q["lang"],
            "query": q["query"],
            "status": r.get("status"),
            "docs": [slim_doc(c) for c in (r.get("candidates") or [])] if ok else [],
        }
    missing = sorted(set(want) - set(got))
    if missing:
        raise JoinError(f"{len(missing)} round-2 queries without a response row, e.g. {missing[:3]}")
    out: dict[str, list[dict]] = defaultdict(list)
    for k in want:
        out[got[k]["id"]].append(got[k])
    return dict(out)


def merge_round2_pool(
    r1_pool: dict,
    r1_variant_rows: list[dict],
    r2_variant_rows: list[dict],
    cap: int = CONTENT_CAP,
) -> tuple[list[dict], Counter]:
    """Merge Round-1 and Round-2 variant rows into a combined pool, preserving Round-1 document text."""
    docs, _ = pool_question(r1_variant_rows + r2_variant_rows, cap=cap)
    r1_by_key = {d["key"]: d for d in r1_pool["docs"]}
    cnt: Counter = Counter()
    for d in docs:
        old = r1_by_key.get(d["key"])
        d["new_in_round2"] = old is None
        if old is None:
            continue
        if d["text"] != old["text"]:
            cnt["r1_docs_text_would_change"] += 1
        if any(h["variant_index"] >= len(r1_pool["variants"]) for h in d["hits"]):
            cnt["r1_docs_returned_again_in_round2"] += 1
        for k in R1_PRESERVE_FIELDS:
            d[k] = old[k]
    missing = set(r1_by_key) - {d["key"] for d in docs}
    if missing:
        raise ValueError(f"{r1_pool['id']}: round-1 documents lost from combined pool: {sorted(missing)[:3]}")
    return docs, cnt


# ------------------------------------------------------------------ pipeline runners
def run_round1_extract_and_pool(
    *,
    smoke: bool | None = None,
    out_root: Path | None = None,
    responses_dir: Path | None = None,
) -> dict:
    """Extract Round-1 variant docs and build deduplicated pools."""
    out = work_dir(smoke, out_root)
    rdir = Path(responses_dir) if responses_dir else ROUND1_RESPONSES_DIR
    qs = selected_questions(smoke=smoke)

    def _iter_r1():
        for fn in ROUND1_RESPONSE_FILES:
            yield from iter_jsonl(rdir / fn)

    vrows = join_round1_responses(qs, _iter_r1())
    write_jsonl(out / "round1" / "extract" / "variant_docs.jsonl", vrows)

    by_q: dict[str, list[dict]] = defaultdict(list)
    for r in vrows:
        by_q[r["id"]].append(r)

    pools = []
    for q in qs:
        vr = by_q[q["id"]]
        docs, orig = pool_question(vr)
        orig_v = next(r for r in vr if r["variant_index"] == 0)
        st = {r["variant_index"]: r for r in vr}
        pools.append({
            "id": q["id"], "set": q["set"], "native": q["native"], "lang": q["lang"],
            "tier": q["tier"], "op": q["op"], "country": q["country"], "src_id": q["src_id"],
            "query": q["query"],
            "variants": [
                {**v, "status": st[v["variant_index"]]["status"], "n_docs": len(st[v["variant_index"]]["docs"])}
                for v in q["variants"]
            ],
            "original_status": orig_v["status"],
            "original_keys": orig,
            "n_occurrences": sum(len(r["docs"]) for r in vr),
            "docs": docs,
        })

    write_jsonl(out / "round1" / "pool" / "pools.jsonl", pools)
    stats = {
        "questions": len(pools),
        "variants": len(vrows),
        "mean_pool_size": round(statistics.mean(len(p["docs"]) for p in pools), 2) if pools else 0.0,
        "total_pooled_docs": sum(len(p["docs"]) for p in pools),
    }
    write_json(out / "round1" / "pool" / "stats.json", stats)
    return stats


def run_round2_pool(
    *,
    smoke: bool | None = None,
    out_root: Path | None = None,
    planner_path: Path | None = None,
    r2_responses_dir: Path | None = None,
) -> dict:
    """Combine Round-1 pools with Round-2 gap-query search results."""
    out = work_dir(smoke, out_root)
    r1_pools = read_jsonl(out / "round1" / "pool" / "pools.jsonl")
    if not r1_pools:
        raise FileNotFoundError(f"Missing Round-1 pools at {out / 'round1' / 'pool' / 'pools.jsonl'}")

    vrows_by_q: dict[str, list[dict]] = defaultdict(list)
    for r in iter_jsonl(out / "round1" / "extract" / "variant_docs.jsonl"):
        vrows_by_q[r["id"]].append(r)

    p_path = Path(planner_path) if planner_path else (out / "round2" / "gap_queries" / "planner.jsonl")
    r1_ids = {p["id"] for p in r1_pools}
    planner = [p for p in read_jsonl(p_path) if p["id"] in r1_ids]
    if len(planner) != len(r1_pools):
        raise ValueError(f"planner rows ({len(planner)}) != Round-1 pools ({len(r1_pools)})")

    r2dir = Path(r2_responses_dir) if r2_responses_dir else ROUND2_RESPONSES_DIR
    resp = [r for fn in ROUND2_RESPONSE_FILES for r in iter_jsonl(r2dir / fn)]
    r2_by_q = join_round2_responses(planner, resp)

    rows, cnt = [], Counter()
    for p in r1_pools:
        v1 = vrows_by_q[p["id"]]
        v2 = r2_by_q.get(p["id"], [])
        docs, c = merge_round2_pool(p, v1, v2)
        cnt += c
        rows.append({
            **{k: p[k] for k in (
                "id", "set", "native", "lang", "tier", "op", "country", "src_id",
                "query", "variants", "original_status", "original_keys",
            )},
            "round2_variants": [
                {k: v[k] for k in ("variant_index", "query", "lang", "kind", "status")} | {"n_docs": len(v["docs"])}
                for v in v2
            ],
            "n_occurrences": p["n_occurrences"] + sum(len(v["docs"]) for v in v2),
            "n_docs_r1": len(p["docs"]),
            "docs": docs,
        })

    write_jsonl(out / "round2" / "pool" / "pools.jsonl", rows)
    new_docs = [x for r in rows for x in r["docs"] if x["new_in_round2"]]
    stats = {
        "questions": len(rows),
        "round2_queries": sum(len(r["round2_variants"]) for r in rows),
        "round2_new_documents": len(new_docs),
        "questions_with_new_documents": sum(1 for r in rows if any(x["new_in_round2"] for x in r["docs"])),
        "pool_size_r1_mean": round(statistics.mean(r["n_docs_r1"] for r in rows), 2) if rows else 0.0,
        "pool_size_r12_mean": round(statistics.mean(len(r["docs"]) for r in rows), 2) if rows else 0.0,
        **dict(cnt),
    }
    write_json(out / "round2" / "pool" / "stats.json", stats)
    return stats
