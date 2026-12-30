"""Qwen3-Reranker scoring for Round 1, Round 2 incremental new documents, and Round 2 gap queries.

Model resolution: automatically checks $QWEN_MODEL_DIR, <handover>/models/Qwen/, ~/hub/Qwen/,
and falls back to HuggingFace repo IDs (Qwen/Qwen3-Reranker-{0.6B,4B,8B}).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from ..io import read_jsonl, write_json, write_jsonl
from ..paths import resolve_qwen_reranker
from .config import EXTRA_K, RERANKERS, TOP_K, work_dir

INSTRUCTION = "Given a web search query, retrieve relevant passages that answer the query"
PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the "
    "Instruct provided. Note that the answer can only be \"yes\" or \"no\".<|im_end|>\n<|im_start|>user\n"
)
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
MAX_LENGTH = 8192
TOKENS_PER_BATCH = {"0.6B": 48000, "4B": 24000, "8B": 16000}
CHUNK_QUESTIONS = 40


def format_instruction(instruction: str, query: str, doc: str) -> str:
    return f"<Instruct>: {instruction}\n<Query>: {query}\n<Document>: {doc}"


def batches(items: list[tuple[int, object]], budget: int):
    """Group length-sorted (n_tokens, payload) tuples so padded batch tokens stay within budget."""
    cur, longest = [], 0
    for n, payload in items:
        if cur and max(longest, n) * (len(cur) + 1) > budget:
            yield cur
            cur, longest = [], 0
        cur.append(payload)
        longest = max(longest, n)
    if cur:
        yield cur


def rank_docs(docs: list[dict], scores: dict[str, list[float]]) -> list[str]:
    """Order pool keys by yes-minus-no logit descending, breaking ties by pool order."""
    order = [d["key"] for d in docs]
    pos = {k: i for i, k in enumerate(order)}
    return sorted(order, key=lambda k: (-scores[k][1], pos[k]))


class QwenReranker:
    """Official Qwen3-Reranker scorer using fp16 SDPA and last-position yes/no logits."""

    def __init__(self, size: str = "8B", device: str = "cuda:0", dtype: str = "float16", model_path: str | None = None):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.torch = torch
        self.size = size
        self.device = device
        path = model_path or resolve_qwen_reranker(size)
        self.model_path = path
        self.tok = AutoTokenizer.from_pretrained(path, padding_side="left")
        try:
            self.model = AutoModelForCausalLM.from_pretrained(
                path, dtype=getattr(torch, dtype), attn_implementation="sdpa",
            ).to(device).eval()
        except TypeError:
            self.model = AutoModelForCausalLM.from_pretrained(
                path, torch_dtype=getattr(torch, dtype), attn_implementation="sdpa",
            ).to(device).eval()
        self.yes = self.tok.convert_tokens_to_ids("yes")
        self.no = self.tok.convert_tokens_to_ids("no")
        self.prefix = self.tok.encode(PREFIX, add_special_tokens=False)
        self.suffix = self.tok.encode(SUFFIX, add_special_tokens=False)

    def encode(self, query: str, doc: str, instruction: str = INSTRUCTION) -> list[int]:
        ids = self.tok(
            format_instruction(instruction, query, doc),
            padding=False,
            truncation="longest_first",
            return_attention_mask=False,
            max_length=MAX_LENGTH - len(self.prefix) - len(self.suffix),
        )["input_ids"]
        return self.prefix + ids + self.suffix

    def score_ids(self, batch: list[list[int]]) -> list[tuple[float, float]]:
        torch = self.torch
        enc = self.tok.pad({"input_ids": batch}, padding=True, return_tensors="pt")
        enc = {k: v.to(self.device) for k, v in enc.items()}
        with torch.no_grad():
            logits = self.model(**enc, use_cache=False, logits_to_keep=1).logits[:, -1, :]
        pair = torch.stack([logits[:, self.no], logits[:, self.yes]], dim=1).float()
        p_yes = torch.nn.functional.log_softmax(pair, dim=1)[:, 1].exp()
        diff = pair[:, 1] - pair[:, 0]
        return list(zip(p_yes.tolist(), diff.tolist()))

    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[tuple[float, float]]:
        """Score arbitrary (query, doc_text) pairs in length-sorted batches, returning results in input order."""
        if not pairs:
            return []
        encoded = sorted(
            ((len(ids), (idx, ids)) for idx, (q, d) in enumerate(pairs) for ids in [self.encode(q, d)]),
            key=lambda x: x[0],
        )
        out: list[tuple[float, float]] = [(0.0, 0.0)] * len(pairs)
        budget = TOKENS_PER_BATCH.get(self.size, 16000)
        for b in batches(encoded, budget):
            res = self.score_ids([x[1] for x in b])
            for (idx, _), sc in zip(b, res):
                out[idx] = (round(sc[0], 6), round(sc[1], 4))
        return out


# ------------------------------------------------------------------ Round-1 sharded scoring
def rerank_round1_shard(
    *,
    size: str = "8B",
    shard: int = 0,
    nshards: int = 1,
    device: str = "cuda:0",
    dtype: str = "float16",
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    out = work_dir(smoke, out_root)
    d = out / "round1" / "rerank"
    d.mkdir(parents=True, exist_ok=True)
    shard_path = d / f"{size}.shard{shard}of{nshards}.jsonl"

    pools = read_jsonl(out / "round1" / "pool" / "pools.jsonl")
    mine = [p for i, p in enumerate(pools) if i % nshards == shard]
    done = {r["id"] for r in read_jsonl(shard_path)}
    todo = [p for p in mine if p["id"] not in done]
    print(f"[r1 rerank {size} s{shard}/{nshards}] {len(mine)} total, {len(done)} done, {len(todo)} to do", flush=True)

    t_load = time.time()
    rr = QwenReranker(size, device, dtype)
    load_s = time.time() - t_load
    t0 = time.time()
    n_pairs = n_tokens = n_nan = 0
    budget = TOKENS_PER_BATCH.get(size, 16000)

    for c in range(0, len(todo), CHUNK_QUESTIONS):
        chunk = todo[c:c + CHUNK_QUESTIONS]
        items = []
        for qi, p in enumerate(chunk):
            for doc in p["docs"]:
                ids = rr.encode(p["query"], doc["text"])
                items.append((len(ids), (qi, doc["key"], ids)))
        items.sort(key=lambda x: x[0])
        scores: dict[tuple[int, str], list[float]] = {}
        for b in batches(items, budget):
            for (qi, key, ids), s in zip(b, rr.score_ids([x[2] for x in b])):
                if not all(math.isfinite(v) for v in s):
                    n_nan += 1
                scores[(qi, key)] = [round(s[0], 6), round(s[1], 4)]
                n_tokens += len(ids)
            n_pairs += len(b)
        with shard_path.open("a", encoding="utf-8") as f:
            for qi, p in enumerate(chunk):
                sc = {doc["key"]: scores[(qi, doc["key"])] for doc in p["docs"]}
                row = {"id": p["id"], "model": RERANKERS[size], "scores": sc, "ranking": rank_docs(p["docs"], sc)}
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    wall = time.time() - t0
    if n_nan:
        raise RuntimeError(f"{n_nan} non-finite scores in Round-1 reranking")
    timing = {"size": size, "shard": shard, "nshards": nshards, "device": device, "questions": len(todo),
              "pairs": n_pairs, "tokens": n_tokens, "load_s": round(load_s, 1), "score_s": round(wall, 1)}
    write_json(d / f"{size}.shard{shard}of{nshards}.timing.json", timing)
    return timing


def merge_round1_rerank(
    *,
    size: str = "8B",
    nshards: int = 1,
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    out = work_dir(smoke, out_root)
    d = out / "round1" / "rerank"
    pools = read_jsonl(out / "round1" / "pool" / "pools.jsonl")
    by_id = {}
    for i in range(nshards):
        for r in read_jsonl(d / f"{size}.shard{i}of{nshards}.jsonl"):
            by_id[r["id"]] = r
    missing = [p["id"] for p in pools if p["id"] not in by_id]
    if missing:
        raise ValueError(f"Missing Round-1 {size} rerank scores for {len(missing)} questions, e.g. {missing[:3]}")
    write_jsonl(d / f"{size}.jsonl", [by_id[p["id"]] for p in pools])
    return {"size": size, "questions": len(pools)}


# ------------------------------------------------------------------ Round-2 incremental scoring (new docs only)
def rerank_round2_new_shard(
    *,
    size: str = "8B",
    shard: int = 0,
    nshards: int = 1,
    device: str = "cuda:0",
    dtype: str = "float16",
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    out = work_dir(smoke, out_root)
    d = out / "round2" / "rerank"
    d.mkdir(parents=True, exist_ok=True)
    shard_path = d / f"{size}_new.shard{shard}of{nshards}.jsonl"

    pools = [p for p in read_jsonl(out / "round2" / "pool" / "pools.jsonl") if any(x["new_in_round2"] for x in p["docs"])]
    mine = [p for i, p in enumerate(pools) if i % nshards == shard]
    done = {r["id"] for r in read_jsonl(shard_path)}
    todo = [p for p in mine if p["id"] not in done]
    print(f"[r2 new rerank {size} s{shard}/{nshards}] {len(mine)} total, {len(todo)} to do", flush=True)

    t_load = time.time()
    rr = QwenReranker(size, device, dtype)
    load_s = time.time() - t_load
    t0 = time.time()
    n_pairs = n_tokens = n_nan = 0
    budget = TOKENS_PER_BATCH.get(size, 16000)

    for c in range(0, len(todo), CHUNK_QUESTIONS):
        chunk = todo[c:c + CHUNK_QUESTIONS]
        items = []
        for qi, p in enumerate(chunk):
            for doc in p["docs"]:
                if doc["new_in_round2"]:
                    ids = rr.encode(p["query"], doc["text"])
                    items.append((len(ids), (qi, doc["key"], ids)))
        items.sort(key=lambda x: x[0])
        scores: dict[tuple[int, str], list[float]] = {}
        for b in batches(items, budget):
            for (qi, key, ids), s in zip(b, rr.score_ids([x[2] for x in b])):
                if not all(math.isfinite(v) for v in s):
                    n_nan += 1
                scores[(qi, key)] = [round(s[0], 6), round(s[1], 4)]
                n_tokens += len(ids)
            n_pairs += len(b)
        with shard_path.open("a", encoding="utf-8") as f:
            for qi, p in enumerate(chunk):
                sc = {doc["key"]: scores[(qi, doc["key"])] for doc in p["docs"] if doc["new_in_round2"]}
                f.write(json.dumps({"id": p["id"], "model": RERANKERS[size], "scores": sc}, ensure_ascii=False) + "\n")

    wall = time.time() - t0
    if n_nan:
        raise RuntimeError(f"{n_nan} non-finite scores in Round-2 reranking")
    timing = {"size": size, "shard": shard, "nshards": nshards, "device": device, "questions": len(todo),
              "pairs": n_pairs, "tokens": n_tokens, "load_s": round(load_s, 1), "score_s": round(wall, 1)}
    write_json(d / f"{size}_new.shard{shard}of{nshards}.timing.json", timing)
    return timing


def merge_round2_rerank(
    *,
    size: str = "8B",
    nshards: int = 1,
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    out = work_dir(smoke, out_root)
    d = out / "round2" / "rerank"
    pools = read_jsonl(out / "round2" / "pool" / "pools.jsonl")
    r1_scores = {r["id"]: r["scores"] for r in read_jsonl(out / "round1" / "rerank" / f"{size}.jsonl")}
    r1_cfg = {r["id"]: r["configs"] for r in read_jsonl(out / "round1" / "configs" / "configs.jsonl")}

    new_scores: dict[str, dict] = {}
    for i in range(nshards):
        for r in read_jsonl(d / f"{size}_new.shard{i}of{nshards}.jsonl"):
            new_scores[r["id"]] = r["scores"]

    rows, cfgs = [], []
    for p in pools:
        want_new = {x["key"] for x in p["docs"] if x["new_in_round2"]}
        got_new = new_scores.get(p["id"], {})
        if set(got_new) != want_new:
            raise ValueError(f"{p['id']}: new scores ({len(got_new)}) != new docs ({len(want_new)})")
        sc = {**r1_scores[p["id"]], **got_new}
        ranking = rank_docs(p["docs"], sc)
        rows.append({"id": p["id"], "model": RERANKERS[size], "scores": sc, "ranking": ranking, "new_keys": sorted(want_new)})
        r1c = r1_cfg[p["id"]]
        cfg = {
            f"rerank_{size}": ranking[:TOP_K],
            f"rerank_{size}@{EXTRA_K}": ranking[:EXTRA_K],
            "pool_all": [x["key"] for x in p["docs"]],
            f"r1_rerank_{size}": r1c[f"rerank_{size}"],
            f"r1_rerank_{size}@{EXTRA_K}": r1c[f"rerank_{size}@{EXTRA_K}"],
            "r1_pool_all": r1c["pool_all"],
        }
        cfgs.append({
            "id": p["id"],
            "top5_changed": cfg[f"rerank_{size}"] != cfg[f"r1_rerank_{size}"],
            "top5_set_changed": set(cfg[f"rerank_{size}"]) != set(cfg[f"r1_rerank_{size}"]),
            "configs": cfg,
        })

    write_jsonl(d / f"{size}.jsonl", rows)
    write_jsonl(out / "round2" / "configs" / "configs.jsonl", cfgs)
    stats = {
        "questions": len(cfgs),
        "top5_changed": sum(c["top5_changed"] for c in cfgs),
        "top5_set_changed": sum(c["top5_set_changed"] for c in cfgs),
    }
    write_json(out / "round2" / "configs" / "stats.json", stats)
    return stats


# ------------------------------------------------------------------ Round-2 gap-query scoring (for V1-V3)
def score_gap_pairs_shard(
    *,
    size: str = "8B",
    shard: int = 0,
    nshards: int = 1,
    device: str = "cuda:0",
    dtype: str = "float16",
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    out = work_dir(smoke, out_root)
    sel = out / "round2" / "selection"
    sel.mkdir(parents=True, exist_ok=True)
    shard_path = sel / f"gap{size}.shard{shard}of{nshards}.jsonl"

    pools = {p["id"]: p for p in read_jsonl(out / "round2" / "pool" / "pools.jsonl")}
    rows = read_jsonl(sel / "pairs.jsonl")
    mine = [r for i, r in enumerate(rows) if i % nshards == shard]
    done = {r["id"] for r in read_jsonl(shard_path)}
    todo = [r for r in mine if r["id"] not in done]
    print(f"[gap score {size} s{shard}/{nshards}] {len(mine)} total, {len(todo)} to do", flush=True)

    t_load = time.time()
    rr = QwenReranker(size, device, dtype)
    load_s = time.time() - t_load
    t0 = time.time()
    n_pairs = n_tokens = n_nan = 0
    budget = TOKENS_PER_BATCH.get(size, 16000)

    for c in range(0, len(todo), CHUNK_QUESTIONS):
        chunk = todo[c:c + CHUNK_QUESTIONS]
        items = []
        for qi, r in enumerate(chunk):
            text = {d["key"]: d["text"] for d in pools[r["id"]]["docs"]}
            for pi, x in enumerate(r["pairs"]):
                ids = rr.encode(x["query"], text[x["key"]])
                items.append((len(ids), (qi, pi, ids)))
        items.sort(key=lambda x: x[0])
        scores: dict[tuple[int, int], list[float]] = {}
        for b in batches(items, budget):
            for (qi, pi, ids), s in zip(b, rr.score_ids([x[2] for x in b])):
                if not all(math.isfinite(v) for v in s):
                    n_nan += 1
                scores[(qi, pi)] = [round(s[0], 6), round(s[1], 4)]
                n_tokens += len(ids)
            n_pairs += len(b)
        with shard_path.open("a", encoding="utf-8") as f:
            for qi, r in enumerate(chunk):
                sc_list = [[x["key"], x["variant_index"], *scores[(qi, pi)]] for pi, x in enumerate(r["pairs"])]
                f.write(json.dumps({"id": r["id"], "scores": sc_list}, ensure_ascii=False) + "\n")

    wall = time.time() - t0
    if n_nan:
        raise RuntimeError(f"{n_nan} non-finite gap scores")
    timing = {"size": size, "shard": shard, "nshards": nshards, "device": device, "questions": len(todo),
              "pairs": n_pairs, "tokens": n_tokens, "load_s": round(load_s, 1), "score_s": round(wall, 1)}
    write_json(sel / f"gap{size}.shard{shard}of{nshards}.timing.json", timing)
    return timing


def merge_gap_scores(
    *,
    size: str = "8B",
    nshards: int = 1,
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    out = work_dir(smoke, out_root)
    sel = out / "round2" / "selection"
    want = {r["id"]: len(r["pairs"]) for r in read_jsonl(sel / "pairs.jsonl")}
    rows = {}
    for i in range(nshards):
        for r in read_jsonl(sel / f"gap{size}.shard{i}of{nshards}.jsonl"):
            rows[r["id"]] = r
    bad = [q for q, n in want.items() if q not in rows or len(rows[q]["scores"]) != n]
    if bad:
        raise ValueError(f"{len(bad)} questions with missing gap scores, e.g. {bad[:3]}")
    write_jsonl(sel / "gap_scores.jsonl", [rows[q] for q in want])
    return {"questions": len(rows), "pairs": sum(want.values())}
