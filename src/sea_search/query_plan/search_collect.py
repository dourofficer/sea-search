"""Batch search collector & raw-to-normalized response converter.

Unifies:
- Executing search request JSONL files via search_client.search() with resume & retry
- Converting raw webreader_candidates JSONL files into normalized pipeline response format
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from ..io import write_jsonl
from .search_client import search

REQUEST_KEYS = [
    "query_id", "question_id", "source_question_id", "variant_index", "kind", "query",
    "source_lang", "source_country", "source_sregion", "sregion",
    "language_fallback", "region_fallback", "lang",
]
COUNT = 5
ATTEMPTS = 3
SLEEP_S = 5
SCHEMA_STATUS = "invalid_response_schema"
SCHEMA_ERRORS = ("webreader_candidates", "list of web candidates")


def _read_lenient_jsonl(path: Path) -> list[dict]:
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass  # tolerate partial trailing line after a crash
    return rows


def fetch_one(row: dict, *, count: int = COUNT, attempts: int = ATTEMPTS, sleep_s: float = SLEEP_S) -> dict:
    """Fetch search candidates for one request row with retries."""
    error = ""
    for attempt in range(1, attempts + 1):
        try:
            candidates = search(row["query"], lang=row["lang"], region=row["sregion"], count=count)
            return {**row, "status": "ok", "error": None, "candidates": candidates}
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        if attempt < attempts:
            time.sleep(sleep_s)
    return {**row, "status": "error", "error": error, "candidates": None}


def compact_raw(path: Path, requests: list[dict]) -> list[dict]:
    """Deduplicate raw output by query_id (preferring status='ok') in request order."""
    best: dict[str, dict] = {}
    for r in _read_lenient_jsonl(path):
        if best.get(r["query_id"], {}).get("status") != "ok":
            best[r["query_id"]] = r
    rows = [best[r["query_id"]] for r in requests if r["query_id"] in best]
    write_jsonl(path, rows)
    return rows


def collect_requests(
    requests_path: Path,
    raw_out_path: Path,
    *,
    workers: int = 4,
    limit: int | None = None,
    count: int = COUNT,
) -> list[dict]:
    """Run all pending search requests from requests_path into raw_out_path (resumable)."""
    requests = _read_lenient_jsonl(requests_path)
    raw_out_path.parent.mkdir(parents=True, exist_ok=True)
    done = {r["query_id"] for r in compact_raw(raw_out_path, requests) if r["status"] == "ok"}
    todo = [r for r in requests if r["query_id"] not in done][:limit]

    pool = ThreadPoolExecutor(workers)
    try:
        with raw_out_path.open("a", encoding="utf-8", newline="\n") as f:
            for n, fut in enumerate(as_completed([pool.submit(fetch_one, r, count=count) for r in todo]), 1):
                f.write(json.dumps(fut.result(), ensure_ascii=False) + "\n")
                f.flush()
                print(f"\r{requests_path.name}: {n}/{len(todo)} searched", end="", flush=True)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        rows = compact_raw(raw_out_path, requests)
        ok = sum(r["status"] == "ok" for r in rows)
        print(
            f"\n{requests_path.name}: {len(requests)} requests, {ok} ok, "
            f"{len(rows) - ok} error, {len(requests) - len(rows)} pending -> {raw_out_path}",
            flush=True,
        )
    return rows


def normalize_candidates(raw: list[dict], count: int = COUNT) -> list[dict]:
    """Convert raw results.webreader_candidates to canonical pipeline candidate dicts."""
    out = []
    for i, c in enumerate(raw[:count], 1):
        ei = c.get("extra_info") or {}
        if ei.get("raw_content"):
            text, source = ei["raw_content"], "raw_content"
        elif c.get("content"):
            text, source = c["content"], "content"
        else:
            text, source = "", None
        full = ei.get("is_full_content")
        out.append({
            "rank": i,
            "url": c.get("url") or "",
            "title": c.get("title") or "",
            "text": text,
            "text_source": source,
            "is_full_content": full if isinstance(full, bool) else str(full).lower() == "true",
        })
    return out


def normalize_response_row(raw: dict) -> dict:
    """Convert one raw collected row into canonical normalized response format."""
    row = {k: raw[k] for k in REQUEST_KEYS}
    error = raw.get("error") or ""
    if raw["status"] == "ok" and raw.get("candidates"):
        row.update(status="ok", http_status=200, candidates=normalize_candidates(raw["candidates"]))
    elif raw["status"] == "ok" or any(s in error for s in SCHEMA_ERRORS):
        row.update(status=SCHEMA_STATUS, http_status=200, candidates=None)
    else:
        m = re.search(r"returned HTTP (\d+)", error)
        row.update(status="error", http_status=int(m.group(1)) if m else None, candidates=None)
    return row


def convert_raw_file(raw_path: Path, out_dir: Path) -> Counter:
    """Convert one *.raw.jsonl file to normalized compact JSONL in out_dir."""
    rows = [normalize_response_row(r) for r in _read_lenient_jsonl(raw_path)]
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / raw_path.name.replace(".raw.jsonl", ".jsonl")
    write_jsonl(out_path, rows, compact=True)
    stats = Counter(r["status"] for r in rows)
    print(f"{raw_path} -> {out_path}: {len(rows)} rows, " + ", ".join(f"{k}={v}" for k, v in sorted(stats.items())))
    return stats
