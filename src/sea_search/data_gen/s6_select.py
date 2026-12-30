"""S6: near-duplicate removal (bge-m3), quota-based selection and the training pool.

verified.jsonl -> test.jsonl, pool.jsonl, s6_duplicates.jsonl, reports/s6.json

Per language x tier, up to `final_per_cell` items (50 at full scale) are chosen under quotas scaled to the
cell size (full-scale numbers in brackets):
- T2: at least 30% comparisons [15 of 50]
- T3: at least 20% temporal or numeric [10 of 50] (op temporal/years_between, or a date/year/number answer)
- at least 40% with a non-Wikipedia gold page
- LOCAL-ONLY QUOTA DISABLED: it needs S5 locality labels, which are deferred (see LOCAL_ONLY_QUOTA).
- balance over entity type and popularity (greedy: least-represented type/popularity first)
Quotas degrade gracefully: when the pool is too small, everything eligible is taken and the shortfall is
reported. The training pool is every remaining verified th/id/vi item that shares no entity with the test set.
"""
from __future__ import annotations

import json
import math
import random
import re
from collections import Counter, defaultdict

from .common import STAGE_CFG, load_inputs, log, scale_parser, write_jsonl, write_report
from .io import read_jsonl
from .usage import stage_run
from .names import norm

DUP_THRESHOLD = 0.92
POOL_LANGS = ("th", "id", "vi")
T2_COMPARISON_FRAC = 15 / 50
T3_TEMPORAL_FRAC = 10 / 50
NON_WIKI_FRAC = 0.40
# Hook for S5: when locality labels exist, set to {"default": 0.60, "fil": <lower>} and the selector
# enforces it with `is_local_only`. Disabled (None) while S5 is deferred.
LOCAL_ONLY_QUOTA = None


def is_comparison(c):
    return c["op"] == "comparison"


def is_temporal_numeric(c):
    return c["op"] in ("temporal", "years_between") or c.get("answer_type") in ("date", "year", "number")


def has_non_wiki(c, corpus):
    return any((corpus.get(f["doc_id"]) or {}).get("source") == "web" for f in c["facts"])


def is_local_only(c):
    return c.get("locality") == "local-only"


def embed(texts: list[str]):
    import torch
    from sentence_transformers import SentenceTransformer
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    m = SentenceTransformer("BAAI/bge-m3", device=dev, model_kwargs={"torch_dtype": torch.float16}
                            if dev == "cuda" else {})
    return m.encode(texts, batch_size=64, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)


def preference(c):
    """Lower is better when choosing among duplicates."""
    pro = (c.get("checks", {}).get("closed_book_pro") or {}).get("rate", 0.5)
    flash = (c.get("checks", {}).get("closed_book_flash") or {}).get("rate", 0.5)
    return (round(flash + pro, 3), 1 if c.get("demoted_from") else 0, c["gen"]["variant"], c["cand_id"])


def dedup(items: list[dict]) -> tuple[list[dict], list[dict]]:
    if not items:
        return [], []
    items = sorted(items, key=preference)
    embs = embed([c["question"] for c in items])
    kept, dups = [], []
    kept_idx = []
    seen_paths, seen_keys = {}, {}
    for i, c in enumerate(items):
        key = (tuple(sorted(c["entities"])), norm(c["answer"]))
        reason = None
        if c["path_id"] in seen_paths:
            reason = ("same_path", seen_paths[c["path_id"]])
        elif key in seen_keys:
            reason = ("same_entities_and_answer", seen_keys[key])
        else:
            for j in kept_idx:
                if items[j]["lang"] != c["lang"]:
                    continue
                sim = float(embs[i] @ embs[j])
                if sim >= DUP_THRESHOLD:
                    reason = (f"bge_m3_cos={sim:.3f}", items[j]["cand_id"])
                    break
        if reason:
            dups.append({**c, "duplicate_of": reason[1], "duplicate_reason": reason[0]})
        else:
            kept.append(c)
            kept_idx.append(i)
            seen_paths[c["path_id"]] = c["cand_id"]
            seen_keys[key] = c["cand_id"]
    return kept, dups


def select_cell(pool: list[dict], n: int, tier: str, lang: str, corpus, rng) -> tuple[list[dict], dict]:
    pool = list(pool)
    rng.shuffle(pool)
    chosen = []
    tcount, pcount = Counter(), Counter()

    def take(pred, k):
        got = 0
        while got < k:
            cands = [c for c in pool if c not in chosen and pred(c)]
            if not cands or len(chosen) >= n:
                break
            c = min(cands, key=lambda x: (tcount[x.get("type")], pcount[x.get("popularity")], preference(x)[0]))
            chosen.append(c)
            tcount[c.get("type")] += 1
            pcount[c.get("popularity")] += 1
            got += 1
        return got

    quotas = {}
    if tier == "T2":
        quotas["comparison"] = (math.ceil(T2_COMPARISON_FRAC * n), is_comparison)
    if tier == "T3":
        quotas["temporal_or_numeric"] = (math.ceil(T3_TEMPORAL_FRAC * n), is_temporal_numeric)
    quotas["non_wikipedia_gold"] = (math.ceil(NON_WIKI_FRAC * n), lambda c: has_non_wiki(c, corpus))
    if LOCAL_ONLY_QUOTA is not None:  # S5 hook (disabled)
        frac = LOCAL_ONLY_QUOTA.get(lang, LOCAL_ONLY_QUOTA["default"])
        quotas["local_only"] = (math.ceil(frac * n), is_local_only)
    for name, (k, pred) in quotas.items():
        have = sum(1 for c in chosen if pred(c))
        take(pred, k - have)
    take(lambda c: True, n - len(chosen))
    rep = {"target": n, "available": len(pool), "selected": len(chosen), "shortfall": max(0, n - len(chosen)),
           "quotas": {}}
    for name, (k, pred) in quotas.items():
        have = sum(1 for c in chosen if pred(c))
        rep["quotas"][name] = {"min": k, "selected": have, "shortfall": max(0, k - have),
                               "available": sum(1 for c in pool if pred(c))}
    rep["quotas"]["local_only"] = rep["quotas"].get("local_only", "disabled (S5 deferred)")
    rep["types"] = dict(Counter(c.get("type") for c in chosen))
    rep["popularity"] = dict(Counter(c.get("popularity") for c in chosen))
    return chosen, rep


def make_id(c: dict) -> str:
    digits = re.findall(r"\d+", c["path_id"])
    num = digits[-1] if digits else "0"
    # path numbers are per (lang, tier, op) in S2: an item demoted from T3 chain to T2 bridge would otherwise take
    # the id of the T2 bridge path with the same number, so demoted items carry a 'd'
    return f"{c['lang']}-{c['tier']}-{c['op']}-{num}{c['gen']['variant']}{'d' if c.get('demoted_from') else ''}"


def main(argv=None):
    ap = scale_parser("S6: dedup, balance, split")
    args = ap.parse_args(argv)
    with stage_run(args.scale, "s6", args.max_usd) as run:
        return _main(args, run)


def _main(args, run):
    n = STAGE_CFG[args.scale]["final_per_cell"]
    d, corpus, names = load_inputs(args.scale)
    verified = read_jsonl(d / "verified.jsonl")
    # optional manual exclusions ({cand_id: reason}): verified items found defective in a review (e.g. the gate
    # review before S7); they go to neither test nor pool
    xfile = d / "s6_exclude.json"
    exclude = json.loads(xfile.read_text("utf-8")) if xfile.exists() else {}
    excluded_review = [{"cand_id": c["cand_id"], "reason": exclude[c["cand_id"]]} for c in verified
                       if c["cand_id"] in exclude]
    verified = [c for c in verified if c["cand_id"] not in exclude]
    for c in verified:
        c["id"] = make_id(c)
    kept, dups = dedup(verified)
    log("s6", f"{len(verified)} verified -> {len(kept)} after dedup ({len(dups)} duplicates)")
    rng = random.Random(7)
    by_cell = defaultdict(list)
    for c in kept:
        by_cell[(c["lang"], c["tier"])].append(c)
    test, cells = [], {}
    from .config import LANGS, TIERS
    for lang in LANGS:
        for tier in TIERS:
            chosen, rep = select_cell(by_cell.get((lang, tier), []), n, tier, lang, corpus, rng)
            cells[f"{lang}-{tier}"] = rep
            test += chosen
    test_ids = {c["cand_id"] for c in test}
    test_entities = {q for c in test for q in c["entities"]}
    pool, excluded = [], Counter()
    for c in kept + dups:
        if c["cand_id"] in test_ids or c["lang"] not in POOL_LANGS:
            continue
        if set(c["entities"]) & test_entities:
            excluded["shares_entity_with_test"] += 1
            continue
        pool.append(c)
    # pool: keep one item per path (variants of a path are near-duplicates)
    seen, pool2 = set(), []
    for c in sorted(pool, key=preference):
        if c["path_id"] in seen:
            excluded["same_path_in_pool"] += 1
            continue
        seen.add(c["path_id"])
        pool2.append(c)
    pool = pool2
    for c in test:
        c["split"] = "test"
    for c in pool:
        c["split"] = "pool"
    write_jsonl(d / "test.jsonl", test)
    write_jsonl(d / "pool.jsonl", pool)
    write_jsonl(d / "s6_duplicates.jsonl", dups)
    rep = {"scale": args.scale, "final_per_cell": n, "excluded_by_review": excluded_review,
           "verified": len(verified), "after_dedup": len(kept),
           "duplicates": len(dups), "dup_reasons": dict(Counter(x["duplicate_reason"].split("=")[0] for x in dups)),
           "test": len(test), "pool": len(pool), "pool_excluded": dict(excluded),
           "pool_per_lang": dict(Counter(c["lang"] for c in pool)), "cells": cells,
           "local_only_quota": "disabled: S5 locality labels deferred"}
    run.items, run.survivors = len(verified), len(test)
    run.item_label, run.survivor_label = "verified items", "test items"
    write_report(d, "s6", rep)
    short = {k: v["shortfall"] for k, v in cells.items() if v["shortfall"]}
    log("s6", f"test={len(test)} pool={len(pool)} cell shortfalls={short}")
    return rep


if __name__ == "__main__":
    from .usage import cli
    cli(main)
