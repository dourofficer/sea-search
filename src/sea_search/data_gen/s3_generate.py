"""S3: question generation (see notes/wp1.1.md, S3).

paths.jsonl + corpus.jsonl + names.jsonl  ->  candidates.jsonl (+ s3_skipped.jsonl, reports/s3.json)

Generator: deepseek-v4.1-flash, English instructions, question in the path's language. Oversampling:
candidates per language x tier = ratio x final_per_cell (STAGE_CFG); ratio None = one per path.
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict

from .. import llm
from .answers import scan_values
from .common import (GEN_MODEL, STAGE_CFG, load_inputs, log, scale_parser, write_jsonl, write_report,
                     years_between_gold)
from .io import read_jsonl
from .usage import stage_run
from .prompts import gen_prompt

REQUIRED = ["question", "answer", "answer_type", "aliases", "facts", "hidden_names", "assumes_country"]


def unusable_reason(path: dict) -> str | None:
    """Paths an op cannot use, skipped without a generator call. years_between: both dates in the same year or a
    date without year precision (the gold is the difference of the two calendar years, years_between_gold)."""
    if path["op"] == "years_between" and years_between_gold(path["hops"]) is None:
        vals = [(h.get("value"), h.get("precision")) for h in path["hops"][1:]]
        return f"years_between_dates: same year or no year precision {vals}"
    return None


def _yb_aliases(aliases: list[str], diff: int) -> list[str]:
    """years_between aliases: drop the forms that state a number other than the computed difference."""
    out = []
    for a in aliases:
        nums = [t for t in scan_values(a)[1] if t["kind"] == "num"]
        if nums and not any(abs(v - diff) < 1e-9 for v in nums[0]["nums"]):
            continue
        out.append(a)
    return out


def hidden_qids(path: dict) -> list[str]:
    """Entities the question must not name: every entity reached through a hop (hop objects)."""
    out = list(path.get("hidden") or [])
    for h in path["hops"]:
        o = h.get("object")
        if o and o not in out and o not in hops_subjects_named(path):
            out.append(o)
    return out


def hops_subjects_named(path: dict) -> set:
    """Entities the question names: the first subject; for comparison-like ops every literal-valued subject
    that is not reached through another hop."""
    named = {path["hops"][0]["subject"]}
    objects = {h.get("object") for h in path["hops"] if h.get("object")}
    if path["op"] in ("comparison", "temporal", "years_between"):
        for h in path["hops"]:
            if h["subject"] not in objects:
                named.add(h["subject"])
    return named


def path_rank(p: dict) -> tuple:
    """Preference of a path when a cell has more paths than jobs (lower first): S2's selection penalty
    (`sel.penalty`: leave-one-out risk, weak comparison), then paths with a non-Wikipedia gold page (the S6 quota
    of 40% non-Wikipedia gold is the hardest one to meet)."""
    sel = p.get("sel") or {}
    return (sel.get("penalty") or 0, 0 if p.get("has_web") else 1)


def plan(paths: list[dict], cfg: dict, targets: dict | None = None) -> list[tuple[dict, int]]:
    """Choose (path, variant) jobs per language x tier according to the oversampling ratio. `targets`
    ({"th-T2": n}) overrides the ratio for a cell (top-ups). The choice is prefix-stable: a larger target keeps
    every path chosen for a smaller one, so a top-up only adds jobs (earlier ones come from the LLM cache)."""
    by_cell = defaultdict(list)
    for p in paths:
        by_cell[(p["lang"], p["tier"])].append(p)
    jobs = []
    rng = random.Random(13)
    for (lang, tier), ps in sorted(by_cell.items()):
        ps = sorted(ps, key=lambda p: p["path_id"])
        rng.shuffle(ps)
        ratio = cfg["ratio"]
        if targets and f"{lang}-{tier}" in targets:
            target = int(targets[f"{lang}-{tier}"])
        elif ratio is None:
            target = len(ps)
        else:
            target = int(round(ratio.get(lang, {}).get(tier, 4.0) * cfg["final_per_cell"]))
        if target <= len(ps):
            # stratify over ops so a cell keeps its op mix; inside an op, preferred paths first (path_rank, then
            # the shuffled order)
            by_op = defaultdict(list)
            for p in ps:
                by_op[p["op"]].append(p)
            for op in by_op:
                by_op[op].sort(key=path_rank, reverse=True)  # stable: the shuffle orders paths of equal rank
            chosen = []
            while len(chosen) < target:
                for op in sorted(by_op):
                    if by_op[op] and len(chosen) < target:
                        chosen.append(by_op[op].pop())
            jobs += [(p, 0) for p in chosen]
        else:
            jobs += [(p, 0) for p in ps]
            v = 1
            while len([j for j in jobs if (j[0]["lang"], j[0]["tier"]) == (lang, tier)]) < target \
                    and v < cfg["max_variants_per_path"]:
                for p in ps:
                    if len([j for j in jobs if (j[0]["lang"], j[0]["tier"]) == (lang, tier)]) >= target:
                        break
                    jobs.append((p, v))
                v += 1
    return jobs


def generate_one(job, corpus, names):
    path, variant = job
    docs = [corpus.get(h["doc_id"]) or {"doc_id": h["doc_id"], "url": None, "title": None} for h in path["hops"]]
    hidden = set(hidden_qids(path))
    bad = unusable_reason(path)
    if bad:
        return {"cand_id": f"{path['path_id']}-v{variant}", "path_id": path["path_id"], "lang": path["lang"],
                "tier": path["tier"], "op": path["op"], "skip_reason": bad}
    prompt = gen_prompt(path, docs, names, hidden, variant)
    def well_formed(o):
        fs = o.get("facts") if isinstance(o, dict) else None
        return isinstance(o, dict) and (o.get("skip") or (
            isinstance(fs, list) and len(fs) == len(path["hops"]) and
            all(isinstance(f, dict) and f.get("sub_question") and f.get("answer") and f.get("quote") for f in fs)))
    # without reasoning the JSON is occasionally malformed (placeholder facts): resample up to twice
    r = llm.chat(GEN_MODEL, [{"role": "user", "content": prompt}], max_tokens=4096, json=True,
                 sample=variant, tag="s3.generate", validate=well_formed)
    out = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
    k = r.get("resamples", 0)
    base = {"cand_id": f"{path['path_id']}-v{variant}", "path_id": path["path_id"], "lang": path["lang"],
            "tier": path["tier"], "op": path["op"], "country": path.get("country"), "type": path.get("type"),
            "popularity": path.get("popularity"), "has_web": path.get("has_web", False),
            "entities": path["entities"], "hidden_qids": sorted(hidden),
            "gen": {"model": GEN_MODEL, "model_returned": r["model_returned"], "variant": variant,
                    "usage": r.get("usage"), "attempts": k + 1}}
    if out.get("skip"):
        return {**base, "skip_reason": "generator_skip: " + str(out.get("reason", ""))[:300]}
    missing = [k for k in REQUIRED if k not in out]
    if missing:
        return {**base, "skip_reason": f"missing_fields: {missing}", "raw": out}
    facts_in = out.get("facts") or []
    facts = []
    for i, h in enumerate(path["hops"]):
        f = facts_in[i] if i < len(facts_in) and isinstance(facts_in[i], dict) else {}
        d = docs[i]
        facts.append({"sub_question": f.get("sub_question"), "answer": f.get("answer"), "quote": f.get("quote"),
                      "doc_id": h["doc_id"], "url": d.get("url"), "subject": h["subject"], "pid": h.get("pid"),
                      "relation": h.get("relation"), "object": h.get("object"), "value": h.get("value")})
    cand = {**base,
            "question": (out.get("question") or "").strip(),
            "answer": str(out.get("answer") or "").strip(),
            "answer_type": out.get("answer_type"),
            "answer_value": None if out.get("answer_value") in (None, "", "null") else str(out.get("answer_value")),
            "aliases": [str(a) for a in (out.get("aliases") or []) if a],
            "facts": facts,
            "n_facts_returned": len(facts_in),
            "hidden_names": [str(a) for a in (out.get("hidden_names") or []) if a],
            "assumes_country": bool(out.get("assumes_country")),
            "compared": out.get("compared") or [],
            "direction": out.get("direction")}
    if path["op"] == "years_between":
        # the gold is computed from the path's two dates, not taken from the generator; S4 step 1 checks that the
        # generated answer states this number (s4_filter.answer_consistency)
        diff = years_between_gold(path["hops"])
        cand["gen"]["generated"] = {"answer_type": cand["answer_type"], "answer_value": cand["answer_value"]}
        cand["answer_type"], cand["answer_value"] = "number", str(diff)
        cand["aliases"] = _yb_aliases(cand["aliases"], diff)
    return cand


def main(argv=None):
    ap = scale_parser("S3: generate candidate questions from paths")
    args = ap.parse_args(argv)
    with stage_run(args.scale, "s3", args.max_usd) as run:
        return _main(args, run)


def _main(args, run):
    cfg = STAGE_CFG[args.scale]
    d, corpus, names = load_inputs(args.scale)
    paths = read_jsonl(d / "paths.jsonl")
    if not paths:
        raise SystemExit(f"no paths in {d / 'paths.jsonl'}")
    # paths that S2 flagged after the fact (s2_recheck.jsonl, ok: false) are dropped before any paid step
    recheck = {r["path_id"]: r for r in read_jsonl(d / "s2_recheck.jsonl")} if (d / "s2_recheck.jsonl").exists() else {}
    # optional per-cell job targets ({"fil-T2": 520, ...}) that override the ratio (top-ups of short cells)
    tfile = d / "s3_targets.json"
    targets = json.loads(tfile.read_text("utf-8")) if tfile.exists() else None
    # paths the op cannot use (years_between: same year / no year precision) are skipped before planning
    cands, skipped = [], []
    usable = []
    for p in paths:
        rc = recheck.get(p["path_id"])
        bad = "s2_recheck: failed hops " + str(rc.get("failed_hops")) if rc is not None and not rc.get("ok", True) \
            else unusable_reason(p)
        if bad:
            skipped.append({"cand_id": f"{p['path_id']}-v0", "path_id": p["path_id"], "lang": p["lang"],
                            "tier": p["tier"], "op": p["op"], "skip_reason": bad})
        else:
            usable.append(p)
    jobs = plan(usable, cfg, targets)
    if args.limit:
        jobs = jobs[:args.limit]
    log("s3", f"{len(paths)} paths ({len(paths) - len(usable)} unusable or flagged by the S2 recheck) -> "
              f"{len(jobs)} generation jobs ({args.scale}{', targets from ' + tfile.name if targets else ''})")
    res = llm.pmap(lambda j: generate_one(j, corpus, names), jobs, desc="s3 generate")
    for j, r in zip(jobs, res):
        if isinstance(r, Exception):
            skipped.append({"cand_id": f"{j[0]['path_id']}-v{j[1]}", "path_id": j[0]["path_id"],
                            "lang": j[0]["lang"], "tier": j[0]["tier"], "op": j[0]["op"],
                            "skip_reason": f"llm_error: {r}"})
        elif r.get("skip_reason"):
            skipped.append(r)
        else:
            cands.append(r)
    write_jsonl(d / "candidates.jsonl", cands)
    write_jsonl(d / "s3_skipped.jsonl", skipped)
    cells = defaultdict(Counter)
    for p in paths:
        cells[f"{p['lang']}-{p['tier']}"]["paths"] += 1
    for j in jobs:
        cells[f"{j[0]['lang']}-{j[0]['tier']}"]["jobs"] += 1
    for c in cands:
        cells[f"{c['lang']}-{c['tier']}"]["candidates"] += 1
    for s in skipped:
        cells[f"{s['lang']}-{s['tier']}"]["skipped"] += 1
        cells[f"{s['lang']}-{s['tier']}"]["skipped_" + s["skip_reason"].split(":")[0]] += 1
    models = Counter(c["gen"]["model_returned"] for c in cands)
    for j in jobs:
        p = j[0]
        cells[f"{p['lang']}-{p['tier']}"][f"jobs_penalty{(p.get('sel') or {}).get('penalty') or 0}"] += 1
        cells[f"{p['lang']}-{p['tier']}"]["jobs_has_web"] += bool(p.get("has_web"))
    rep = {"scale": args.scale, "paths": len(paths), "jobs": len(jobs), "candidates": len(cands),
           "skipped": len(skipped), "skip_reasons": Counter(s["skip_reason"].split(":")[0] for s in skipped),
           "per_cell": {k: dict(v) for k, v in sorted(cells.items())}, "model_returned": dict(models),
           "ratio": cfg["ratio"], "final_per_cell": cfg["final_per_cell"], "targets_override": targets,
           "job_ops": dict(Counter(f"{j[0]['tier']}-{j[0]['op']}" for j in jobs)),
           "llm": llm.stats_summary()}
    run.items, run.survivors = len(jobs), len(cands)
    run.item_label, run.survivor_label = "generation jobs", "candidates"
    write_report(d, "s3", rep)
    log("s3", f"candidates={len(cands)} skipped={len(skipped)} models={dict(models)}")
    return rep


if __name__ == "__main__":
    from .usage import cli
    cli(main)
