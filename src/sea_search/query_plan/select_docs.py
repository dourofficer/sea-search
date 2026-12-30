"""Document selection strategies for Round 1 configs and Round 2 (V0–V3, including fact-by-fact V3)."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from ..io import read_jsonl, write_json, write_jsonl
from .config import EXTRA_K, SELECTION_VARIANTS, TOP_K, load_gold, work_dir
from .metrics import coverage

RRF_K = 60


# ------------------------------------------------------------------ Round-1 config builder
def build_round1_configs(pool: dict, rankings: dict[str, list[str]], top_k: int = TOP_K, extra_k: int = EXTRA_K) -> dict[str, list[str]]:
    """Build Round-1 document lists for each reranker size and baseline."""
    by_rank = [d["key"] for d in pool["docs"]]
    cfg: dict[str, list[str]] = {"original_only": list(pool["original_keys"])}
    for size, ranking in rankings.items():
        cfg[f"rerank_{size}"] = ranking[:top_k]
    cfg["pool_engine_rank"] = by_rank[:top_k]
    cfg["pool_all"] = by_rank
    for size, ranking in rankings.items():
        cfg[f"rerank_{size}@{extra_k}"] = ranking[:extra_k]
    cfg[f"pool_engine_rank@{extra_k}"] = by_rank[:extra_k]
    return cfg


def run_round1_configs(
    *,
    sizes: tuple[str, ...] = ("8B",),
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    out = work_dir(smoke, out_root)
    pools = read_jsonl(out / "round1" / "pool" / "pools.jsonl")
    ranks = {}
    for size in sizes:
        rows = read_jsonl(out / "round1" / "rerank" / f"{size}.jsonl")
        if len(rows) != len(pools):
            raise ValueError(f"Round-1 rerank {size}: {len(rows)} rows != {len(pools)} pools")
        ranks[size] = {r["id"]: r["ranking"] for r in rows}

    cfg_rows = []
    for p in pools:
        cfg = build_round1_configs(p, {s: ranks[s][p["id"]] for s in sizes})
        cfg_rows.append({"id": p["id"], "configs": cfg})
    write_jsonl(out / "round1" / "configs" / "configs.jsonl", cfg_rows)
    return {"questions": len(cfg_rows), "sizes": list(sizes)}


# ------------------------------------------------------------------ Round-2 gap-pair preparation
def round2_hits(pool: dict) -> dict[str, set[int]]:
    """Map pool key -> set of Round-2 gap variant indices that returned it."""
    n = len(pool["variants"])
    out: dict[str, set[int]] = {}
    for d in pool["docs"]:
        hv = {h["variant_index"] for h in d["hits"] if h["variant_index"] >= n}
        if hv:
            out[d["key"]] = hv
    return out


def fact_queries(plan: dict) -> dict[int, list[int]]:
    """Map planner fact number -> list of variant indices of its kept gap queries."""
    out: dict[int, list[int]] = defaultdict(list)
    for q in plan["queries"]:
        out[q["fact"]].append(q["variant_index"])
    return dict(out)


def pair_queries(plan: dict, hits: dict[str, set[int]]) -> dict[str, list[int]]:
    """Map pool key -> gap query variant indices to score it against (all queries of each hitting fact)."""
    fq = fact_queries(plan)
    fact_of = {q["variant_index"]: q["fact"] for q in plan["queries"]}
    out: dict[str, list[int]] = {}
    for key, hv in hits.items():
        qs: set[int] = set()
        for vi in hv:
            if vi in fact_of:
                qs |= set(fq[fact_of[vi]])
        if qs:
            out[key] = sorted(qs)
    return out


def build_gap_pairs(*, smoke: bool | None = None, out_root: Path | None = None, planner_path: Path | None = None) -> dict:
    """Create pairs.jsonl of (round-2 doc, gap query) pairs for Qwen3-Reranker scoring."""
    out = work_dir(smoke, out_root)
    p_path = Path(planner_path) if planner_path else (out / "round2" / "gap_queries" / "planner.jsonl")
    plans = {p["id"]: p for p in read_jsonl(p_path)}
    rows = []
    for p in read_jsonl(out / "round2" / "pool" / "pools.jsonl"):
        plan = plans[p["id"]]
        if not plan["queries"]:
            continue
        qtext = {q["variant_index"]: q["query"] for q in plan["queries"]}
        pq = pair_queries(plan, round2_hits(p))
        rows.append({
            "id": p["id"],
            "pairs": [{"key": k, "variant_index": vi, "query": qtext[vi]} for k, vis in pq.items() for vi in vis],
        })
    sel = out / "round2" / "selection"
    write_jsonl(sel / "pairs.jsonl", rows)
    return {"questions": len(rows), "pairs": sum(len(r["pairs"]) for r in rows)}


# ------------------------------------------------------------------ Pure selection rules (V0–V3)
def fill_to_k(chosen: list[str], v0_rank: list[str], k: int = TOP_K) -> list[str]:
    out = list(dict.fromkeys(chosen))[:k]
    for x in v0_rank:
        if len(out) >= k:
            break
        if x not in out:
            out.append(x)
    return out


def order_by_v0(keys: list[str], v0_rank: list[str]) -> list[str]:
    pos = {k: i for i, k in enumerate(v0_rank)}
    return sorted(keys, key=lambda k: pos[k])


def list_b(gap_scores: dict[str, float], v0_rank: list[str]) -> list[str]:
    """Order Round-2 documents by gap score descending, ties by original-question order."""
    pos = {k: i for i, k in enumerate(v0_rank)}
    return sorted(gap_scores, key=lambda k: (-gap_scores[k], pos[k]))


def select_v1a(r1_rank: list[str], b: list[str], v0_rank: list[str], k: int = TOP_K, rrf_k: int = RRF_K) -> list[str]:
    """Reciprocal Rank Fusion (k=60) of Round-1 ranking and Round-2 gap-score ranking."""
    pos = {x: i for i, x in enumerate(v0_rank)}
    sc: dict[str, float] = defaultdict(float)
    for lst in (r1_rank, b):
        for i, x in enumerate(lst, 1):
            sc[x] += 1.0 / (rrf_k + i)
    top = sorted(sc, key=lambda x: (-sc[x], pos[x]))[:k]
    return order_by_v0(fill_to_k(top, v0_rank, k), v0_rank)


def select_v1b(r1_rank: list[str], b: list[str], v0_rank: list[str], k: int = TOP_K, n_a: int = 3) -> list[str]:
    """Top-3 from Round-1 ranking + best-2 from Round-2 gap-score ranking."""
    chosen = list(r1_rank[:n_a])
    chosen += [x for x in b if x not in chosen][: k - len(chosen)]
    return order_by_v0(fill_to_k(chosen, v0_rank, k), v0_rank)


def select_v2(b: list[str], v0_rank: list[str], k: int = TOP_K, n_a: int = 3) -> list[str]:
    """Top-3 from combined V0 ranking + best-2 from Round-2 gap-score ranking."""
    chosen = list(v0_rank[:n_a])
    chosen += [x for x in b if x not in chosen][: k - len(chosen)]
    return order_by_v0(fill_to_k(chosen, v0_rank, k), v0_rank)


def select_v3(found: list[str], missing: list[dict[str, float]], v0_rank: list[str], k: int = TOP_K) -> list[str]:
    """Fact-by-fact selection (winning Round-2 strategy):
    1. Keep the planner's found-fact documents (in fact order).
    2. For each missing fact with gap queries, pick the highest fact-scored doc not already taken.
    3. If > k docs, prioritize missing-fact picks first, then found-fact docs.
    4. Fill remaining slots by V0 original-question order, and return in V0 prompt order.
    """
    pos = {x: i for i, x in enumerate(v0_rank)}
    found = list(dict.fromkeys(found))
    taken = set(found)
    picks = []
    for cand in missing:
        best = sorted((x for x in cand if x not in taken), key=lambda x: (-cand[x], pos[x]))
        if best:
            picks.append(best[0])
            taken.add(best[0])
    chosen = (picks + [x for x in found if x not in picks])[:k]
    return order_by_v0(fill_to_k(chosen, v0_rank, k), v0_rank)


def build_selection_variants(
    *,
    smoke: bool | None = None,
    out_root: Path | None = None,
    planner_path: Path | None = None,
    size: str = "8B",
) -> list[dict]:
    """Compute V0, V1a, V1b, V2, and V3 top-5 document lists for every question."""
    out = work_dir(smoke, out_root)
    sel = out / "round2" / "selection"
    p_path = Path(planner_path) if planner_path else (out / "round2" / "gap_queries" / "planner.jsonl")

    pools = {p["id"]: p for p in read_jsonl(out / "round2" / "pool" / "pools.jsonl")}
    plans = {p["id"]: p for p in read_jsonl(p_path)}
    cfg = {r["id"]: r["configs"] for r in read_jsonl(out / "round2" / "configs" / "configs.jsonl")}
    v0rank = {r["id"]: r["ranking"] for r in read_jsonl(out / "round2" / "rerank" / f"{size}.jsonl")}
    r1rank = {r["id"]: r["ranking"] for r in read_jsonl(out / "round1" / "rerank" / f"{size}.jsonl")}
    gs = {r["id"]: r["scores"] for r in read_jsonl(sel / "gap_scores.jsonl")}

    rows = []
    for qid, p in pools.items():
        c = cfg[qid]
        r1_top5 = c[f"r1_rerank_{size}"]
        v0_top5 = c[f"rerank_{size}"]
        row: dict = {"id": qid, "r1": r1_top5, "V0": v0_top5}
        plan = plans[qid]
        if not plan["queries"]:
            for v in SELECTION_VARIANTS[1:]:
                row[v] = list(r1_top5)
            row["n_round2_docs"] = 0
            rows.append(row)
            continue

        hits = round2_hits(p)
        pair: dict[str, dict[int, float]] = defaultdict(dict)
        for key, vi, _prob, diff in gs[qid]:
            pair[key][vi] = diff
        gap = {key: max(pair[key][vi] for vi in hv) for key, hv in hits.items()}
        r0 = v0rank[qid]
        b = list_b(gap, r0)

        row["V1a"] = select_v1a(r1rank[qid], b, r0)
        row["V1b"] = select_v1b(r1rank[qid], b, r0)
        row["V2"] = select_v2(b, r0)

        dockey = {d["doc_id"]: d["key"] for d in plan["docs"]}
        facts = sorted(plan["facts"], key=lambda f: f["fact"])
        found = [dockey[f["doc"]] for f in facts if f["status"] == "found" and f.get("doc_known")]
        fq = fact_queries(plan)
        missing = []
        for f in facts:
            if f["status"] != "missing" or f["fact"] not in fq:
                continue
            qs = set(fq[f["fact"]])
            missing.append({key: max(pair[key][vi] for vi in qs) for key, hv in hits.items() if hv & qs})
        row["V3"] = select_v3(found, missing, r0)
        row["n_round2_docs"] = len(hits)
        rows.append(row)

    write_jsonl(sel / "variants.jsonl", rows)
    return rows


def choose_best_variant(cov_summary: dict) -> dict:
    """Choose best selection variant by top-5 all-facts-covered count, ties by facts-covered count."""
    a = cov_summary["all"]
    best = max(SELECTION_VARIANTS, key=lambda v: (a[v]["all_n"], a[v]["covered_n"]))
    rest = sorted((v for v in SELECTION_VARIANTS if v != best), key=lambda v: (-a[v]["all_n"], -a[v]["covered_n"]))
    second = rest[0]
    n, nf = a[best]["n"], a[best]["facts"]
    return {
        "best": best,
        "second": second,
        "margin_all_points": round(100 * (a[best]["all_n"] - a[second]["all_n"]) / n, 1) if n else 0.0,
        "margin_facts_points": round(100 * (a[best]["covered_n"] - a[second]["covered_n"]) / nf, 1) if nf else 0.0,
        "margin_all_questions": a[best]["all_n"] - a[second]["all_n"],
        "ranking": [best] + rest,
    }


def evaluate_selection_coverage(
    *,
    smoke: bool | None = None,
    out_root: Path | None = None,
    planner_path: Path | None = None,
) -> tuple[dict, dict]:
    """Offline fact-coverage evaluation across r1, V0–V3, and pool_all."""
    out = work_dir(smoke, out_root)
    sel = out / "round2" / "selection"
    p_path = Path(planner_path) if planner_path else (out / "round2" / "gap_queries" / "planner.jsonl")

    variants = read_jsonl(sel / "variants.jsonl")
    gold = load_gold()
    f1 = {r["id"]: r["support"] for r in read_jsonl(out / "round1" / "judge_facts" / "facts.jsonl")}
    f2 = {r["id"]: r["support"] for r in read_jsonl(out / "round2" / "judge_facts" / "new_facts.jsonl")}
    cfg = {r["id"]: r["configs"] for r in read_jsonl(out / "round2" / "configs" / "configs.jsonl")}
    plans = {p["id"]: p for p in read_jsonl(p_path)}

    names = ["r1"] + SELECTION_VARIANTS + ["pool"]
    cells: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))

    for row in variants:
        qid = row["id"]
        g = gold[qid]
        s1 = f1[qid]
        s2 = f2.get(qid)
        sup = {k: list(s1[k]) + ([x for x in s2[k] if x not in s1[k]] if s2 else []) for k in s1}
        lists = {**{v: row[v] for v in ["r1"] + SELECTION_VARIANTS}, "pool": cfg[qid]["pool_all"]}
        grps = ["all", "op=" + g["op"], "gap=" + ("with" if plans[qid]["queries"] else "without")]
        r1_top = set(row["r1"])
        for name in names:
            k, n, al = coverage(sup, lists[name])
            for gname in grps:
                c = cells[gname][name]
                c["q"] += 1
                c["facts"] += n
                c["covered"] += k
                c["all"] += int(al)
                c["lost_r1_top5"] += sum(1 for keys in sup.values() if r1_top & set(keys) and not set(lists[name]) & set(keys))
                c["changed_vs_r1"] += int(lists[name] != row["r1"])
                c["changed_vs_r1_and_v0"] += int(lists[name] != row["r1"] and lists[name] != row["V0"])

    cov_out: dict = {}
    for gname, d in cells.items():
        cov_out[gname] = {}
        for name, c in d.items():
            cov_out[gname][name] = {
                "n": c["q"],
                "facts": c["facts"],
                "facts_covered": round(100 * c["covered"] / c["facts"], 1) if c["facts"] else None,
                "all_covered": round(100 * c["all"] / c["q"], 1) if c["q"] else None,
                "covered_n": c["covered"],
                "all_n": c["all"],
                "lost_r1_top5": c["lost_r1_top5"],
                "changed_vs_r1": c["changed_vs_r1"],
                "changed_vs_r1_and_v0": c["changed_vs_r1_and_v0"],
            }

    choice = choose_best_variant(cov_out)
    write_json(sel / "coverage.json", cov_out)
    write_json(sel / "choice.json", choice)
    return cov_out, choice
