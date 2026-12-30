"""Offline gap-planner evaluation and Round 1 vs Round 2 (V0 / V3) reporting."""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from ..io import read_jsonl, write_json, write_jsonl
from .config import HOPS, LANG_NAME, OPS, load_gold, load_rewrite_rows, work_dir
from .gap_planner import clean_text, planner_input, planner_messages
from .metrics import coverage, mcnemar_exact, paired_bootstrap

LABELS = ("correct", "wrong", "not_answered")
OP_NAME = {
    "single": "Single", "bridge": "Bridge", "comparison": "Comparison",
    "chain": "Chain", "temporal": "Temporal", "years_between": "Years-between",
}


# ------------------------------------------------------------------ gap-planner evaluation
def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def quote_pos(quote: str, full: str) -> tuple[int, int] | None:
    """Locate the longest piece of an evidence quote (split on elisions) inside normalized document text."""
    pieces = [_norm_ws(x) for x in re.split(r"\.\.\.|…", quote or "")]
    pieces = [x for x in pieces if len(x) >= 5]
    if not pieces:
        return None
    best = max(pieces, key=len)
    i = full.find(best)
    if i < 0:
        i = full.casefold().find(best.casefold())
    return None if i < 0 else (i, i + len(best))


def gold_missing_status(fact_row: dict, inp: dict, pool_docs: dict[str, dict]) -> dict:
    keys = [d["key"] for d in inp["docs"]]
    shown = {d["key"]: _norm_ws(d["text"]) for d in inp["docs"]}
    judge, vis, unlocated = {}, {}, 0
    for n, sup in fact_row["support"].items():
        sup10 = [k for k in sup if k in keys]
        judge[n] = bool(sup10)
        v = False
        for k in sup10:
            full = _norm_ws(clean_text(pool_docs[k]["text"]))
            pos = quote_pos(fact_row["evidence"].get(n, {}).get(k, ""), full)
            if pos is None:
                unlocated += 1
                v = True
            elif pos[1] <= len(shown[k]):
                v = True
        vis[n] = v
    return {"judge": judge, "shown": vis, "unlocated": unlocated}


def unseen_tokens(query: str, context: str) -> list[str]:
    """Capitalized words and numbers in a query absent from the planner context (rough memory-leak check)."""
    ctx = context.casefold()
    out = []
    for t in re.findall(r"[^\W_]+", query):
        if re.search(r"[\u0e00-\u0e7f]", t):
            continue
        if (t[0].isupper() or any(c.isdigit() for c in t)) and t.casefold() not in ctx:
            out.append(t)
    return out


def agreement_stats(rows: list[dict], gold_key: str) -> dict:
    n = len(rows)
    bm = sum(1 for r in rows if r["planner_missing"] and r[gold_key])
    bc = sum(1 for r in rows if not r["planner_missing"] and not r[gold_key])
    ngm = sum(1 for r in rows if not r["planner_missing"] and r[gold_key])
    mgc = sum(1 for r in rows if r["planner_missing"] and not r[gold_key])
    gold_m = bm + ngm
    pct = lambda k: round(100 * k / n, 1) if n else None  # noqa: E731
    return {
        "n": n, "agree": bm + bc, "agree_pct": pct(bm + bc),
        "both_missing": bm, "both_complete": bc,
        "planner_none_gold_missing": ngm, "planner_missing_gold_complete": mgc,
        "gold_missing": gold_m, "planner_missing": bm + mgc,
        "recall_of_gold_missing_pct": round(100 * bm / gold_m, 1) if gold_m else None,
    }


def evaluate_gap_planner(*, smoke: bool | None = None, out_root: Path | None = None, size: str = "8B") -> dict:
    """Measure agreement between planner's found/missing calls and Round-1 fact-judge labels."""
    out = work_dir(smoke, out_root)
    planner_rows = read_jsonl(out / "round2" / "gap_queries" / "planner.jsonl")
    rewrites = load_rewrite_rows()
    facts = {r["id"]: r for r in read_jsonl(out / "round1" / "judge_facts" / "facts.jsonl")}
    cfgs = {r["id"]: r["configs"][f"rerank_{size}@10"] for r in read_jsonl(out / "round1" / "configs" / "configs.jsonl")}
    pools = {r["id"]: r for r in read_jsonl(out / "round1" / "pool" / "pools.jsonl")}

    per = []
    for r in planner_rows:
        if not r.get("valid"):
            continue
        qid = r["id"]
        p = pools[qid]
        inp = planner_input(p, rewrites[qid], p, cfgs[qid])
        g = gold_missing_status(facts[qid], inp, {d["key"]: d for d in p["docs"]})
        ctx = planner_messages(inp)[1]["content"]
        per.append({
            "id": qid, "op": r["op"], "lang": r["lang"],
            "planner_missing": (r["n_missing"] or 0) > 0,
            "gold_missing_judge": not all(g["judge"].values()),
            "gold_missing_shown": not all(g["shown"].values()),
            "n_queries": len(r["queries"]),
            "unseen": [{"query": q["query"], "tokens": u} for q in r["queries"] if (u := unseen_tokens(q["query"], ctx))],
        })

    res = {
        "n_valid": len(per),
        "judge": agreement_stats(per, "gold_missing_judge"),
        "shown": agreement_stats(per, "gold_missing_shown"),
        "by_op": {op: agreement_stats([x for x in per if x["op"] == op], "gold_missing_judge") for op in OPS},
        "queries_with_unseen_tokens": sum(len(x["unseen"]) for x in per),
    }
    write_json(out / "round2" / "gap_eval.json", res)
    return res


# ------------------------------------------------------------------ Round-1 vs Round-2 report
def norm_verdict(v: str | None) -> str:
    return v if v in ("correct", "wrong") else "not_answered"


def merge_support(r1: dict[str, list[str]], new: dict | None) -> dict[str, list[str]]:
    if not new:
        return {k: list(v) for k, v in r1.items()}
    return {k: list(r1[k]) + [x for x in new["support"][k] if x not in r1[k]] for k in r1}


def _pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


def build_report(
    *,
    variant: str | None = "V3",
    size: str = "8B",
    smoke: bool | None = None,
    out_root: Path | None = None,
) -> dict:
    """Compare Round-1 (rerank_8B) against Round-2 (V0 or a selection variant like V3)."""
    out = work_dir(smoke, out_root)
    gold = load_gold()
    cfg_key = f"rerank_{size}"

    pools = read_jsonl(out / "round2" / "pool" / "pools.jsonl")
    cfgs = {r["id"]: r for r in read_jsonl(out / "round2" / "configs" / "configs.jsonl")}
    f1 = {r["id"]: r for r in read_jsonl(out / "round1" / "judge_facts" / "facts.jsonl")}
    f2 = {r["id"]: r for r in read_jsonl(out / "round2" / "judge_facts" / "new_facts.jsonl")}
    j1 = {r["id"]: r for r in read_jsonl(out / "round1" / "judge_answer" / f"{cfg_key}.jsonl")}
    j2 = {r["id"]: r for r in read_jsonl(out / "round2" / "judge_answer" / f"{cfg_key}.jsonl")}

    vrows = j3 = None
    if variant and variant != "V0":
        sel = out / "round2" / "selection"
        vrows = {r["id"]: r for r in read_jsonl(sel / "variants.jsonl")}
        j3 = {r["id"]: r for r in read_jsonl(sel / "judge_answer" / f"{variant}.jsonl")}

    rows = []
    for p in pools:
        qid = p["id"]
        g = gold[qid]
        c = dict(cfgs[qid]["configs"])
        s1 = f1[qid]["support"]
        s12 = merge_support(s1, f2.get(qid))
        changed = cfgs[qid]["top5_changed"]
        v1 = j1[qid]["verdict"]
        v12 = j2[qid]["verdict"] if changed else v1

        if variant and variant != "V0":
            c[cfg_key] = vrows[qid][variant]
            if c[cfg_key] == c[f"r1_{cfg_key}"]:
                v12 = v1
            elif c[cfg_key] != vrows[qid]["V0"]:
                v12 = j3[qid]["verdict"]

        rows.append({
            "id": qid,
            "cluster": g.get("src_id") or qid,
            "op": g["op"],
            "hops": HOPS[g["tier"]],
            "lang": g["lang"],
            "native": p["native"],
            "pool_r1": p["n_docs_r1"],
            "pool_r12": len(p["docs"]),
            "verdict_r1": norm_verdict(v1),
            "verdict_r12": norm_verdict(v12),
            "cov_r1": {"top5": coverage(s1, c[f"r1_{cfg_key}"]), "pool": coverage(s1, c["r1_pool_all"])},
            "cov_r12": {"top5": coverage(s12, c[cfg_key]), "pool": coverage(s12, c["pool_all"])},
        })

    def _agg(rs: list[dict]) -> dict:
        n = len(rs)
        nf = sum(r["cov_r1"]["top5"][1] for r in rs)
        res = {"n": n, "facts": nf}
        for key in ("r1", "r12"):
            cnt = Counter(r[f"verdict_{key}"] for r in rs)
            res[key] = {**{l: _pct(cnt[l], n) for l in LABELS}, "correct_n": cnt["correct"]}
            for depth in ("top5", "pool"):
                k = sum(r[f"cov_{key}"][depth][0] for r in rs)
                al = sum(r[f"cov_{key}"][depth][2] for r in rs)
                res[key][f"facts_{depth}"] = _pct(k, nf)
                res[key][f"all_{depth}"] = _pct(al, n)
            res[key]["pool_size"] = round(statistics.mean(r[f"pool_{key}"] for r in rs), 1) if rs else None
        res["diff_correct_pp"] = round((res["r12"]["correct"] or 0) - (res["r1"]["correct"] or 0), 1)
        return res

    a_vec = [1.0 if r["verdict_r12"] == "correct" else 0.0 for r in rows]
    b_vec = [1.0 if r["verdict_r1"] == "correct" else 0.0 for r in rows]
    clusters = [r["cluster"] for r in rows]
    diff, lo, hi = paired_bootstrap(a_vec, b_vec, clusters, n_boot=2000, seed=0)
    b_only = sum(1 for r in rows if r["verdict_r12"] == "correct" and r["verdict_r1"] != "correct")
    c_only = sum(1 for r in rows if r["verdict_r1"] == "correct" and r["verdict_r12"] != "correct")

    report = {
        "variant": variant or "V0",
        "overall": _agg(rows),
        "paired_correct": {
            "diff_pp": round(100 * diff, 2),
            "ci95_pp": [round(100 * lo, 2), round(100 * hi, 2)],
            "gained": b_only,
            "lost": c_only,
            "mcnemar_p": round(mcnemar_exact(b_only, c_only), 6),
        },
        "by_op": {op: _agg([r for r in rows if r["op"] == op]) for op in OPS},
        "by_lang": {lang: _agg([r for r in rows if r["lang"] == lang]) for lang in ("th", "id", "ms", "fil", "en")},
    }

    target_dir = (out / "round2" / "selection" / variant) if (variant and variant != "V0") else (out / "round2")
    target_dir.mkdir(parents=True, exist_ok=True)
    write_json(target_dir / "report.json", report)
    write_jsonl(target_dir / "per_question.jsonl", rows)

    ov = report["overall"]
    md = [
        f"# Round 1 vs Rounds 1+2 ({report['variant']})",
        "",
        f"Questions: {ov['n']} | Gold facts: {ov['facts']}",
        "",
        "| System | Correct % | Wrong % | Not answered % | Top-5 Facts % | Top-5 All Facts % | Pool Facts % |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| Round 1 (rerank_{size}) | {ov['r1']['correct']} | {ov['r1']['wrong']} | {ov['r1']['not_answered']} | "
        f"{ov['r1']['facts_top5']} | {ov['r1']['all_top5']} | {ov['r1']['facts_pool']} |",
        f"| Round 2 ({report['variant']}) | {ov['r12']['correct']} | {ov['r12']['wrong']} | {ov['r12']['not_answered']} | "
        f"{ov['r12']['facts_top5']} | {ov['r12']['all_top5']} | {ov['r12']['facts_pool']} |",
        "",
        f"Paired QA accuracy delta: **+{report['paired_correct']['diff_pp']} pp** "
        f"(95% cluster-bootstrap CI: [{report['paired_correct']['ci95_pp'][0]}, {report['paired_correct']['ci95_pp'][1]}], "
        f"+{b_only} / -{c_only}, McNemar p={report['paired_correct']['mcnemar_p']}).",
        "",
        "## By Operation",
        "",
        "| Operation | n | R1 Correct % | R2 Correct % | Delta (pp) | R1 All-Facts % | R2 All-Facts % |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for op in OPS:
        d = report["by_op"][op]
        md.append(
            f"| {OP_NAME[op]} | {d['n']} | {d['r1']['correct']} | {d['r12']['correct']} | "
            f"{d['diff_correct_pp']:+.1f} | {d['r1']['all_top5']} | {d['r12']['all_top5']} |"
        )
    (target_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return report
