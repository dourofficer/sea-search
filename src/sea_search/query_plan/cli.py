"""Unified CLI for the two-round multilingual query planning pipeline.

Examples:
    # Single-question Round-1 rewrite
    sea-qplan rewrite --query "Who founded the Thai Rak Thai party?"

    # Batch Round-1 rewrite
    sea-qplan rewrite --in data/sea-queries-v2/queries/test.jsonl --out outputs/test.variants.jsonl

    # Round 1: extract & pool -> rerank -> configs -> evaluate
    sea-qplan r1-pool [--smoke]
    sea-qplan r1-rerank --size 8B --device cuda:0 [--smoke]
    sea-qplan r1-configs --sizes 8B [--smoke]
    sea-qplan r1-eval --configs original_only rerank_8B --max-usd 40 [--smoke]

    # Round 2: gap planner -> search & convert -> pool -> rerank -> V3 selection -> evaluate -> report
    sea-qplan r2-plan --max-usd 7.5 [--smoke]
    sea-qplan search-collect --in requests.jsonl --out responses.raw.jsonl
    sea-qplan search-convert responses.raw.jsonl --out-dir data/sea-queries-v2/responses/round2/rewrites
    sea-qplan r2-pool [--smoke]
    sea-qplan r2-rerank --size 8B --device cuda:0 [--smoke]
    sea-qplan r2-select-pairs [--smoke]
    sea-qplan r2-select-score --size 8B --device cuda:0 [--smoke]
    sea-qplan r2-select [--smoke]
    sea-qplan r2-eval --variant V3 --max-usd 15 [--smoke]
    sea-qplan r2-report --variant V3 [--smoke]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import evaluate, extract_pool, gap_planner, report, rerank, rewrite, search_collect, select_docs


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sea-qplan", description="Two-round multilingual query planning pipeline.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # Round-1 rewrite
    p_rw = sub.add_parser("rewrite", help="Rewrite one query (--query) or a JSONL file (--in/--out).")
    p_rw.add_argument("--query", help="Single question string.")
    p_rw.add_argument("--in", dest="inp", type=Path, help="Input JSONL file with 'id' and question field.")
    p_rw.add_argument("--out", type=Path, help="Output variants JSONL file.")
    p_rw.add_argument("--field", default="question")
    p_rw.add_argument("--max-variants", type=int, default=rewrite.MAX_VARIANTS)
    p_rw.add_argument("--workers", type=int, default=6)
    p_rw.add_argument("--max-usd", type=float, default=None)

    # Search collection & conversion
    p_sc = sub.add_parser("search-collect", help="Execute a *.requests.jsonl file via internal search-gpt API.")
    p_sc.add_argument("--in", dest="inp", type=Path, required=True)
    p_sc.add_argument("--out", type=Path, required=True)
    p_sc.add_argument("--workers", type=int, default=4)
    p_sc.add_argument("--limit", type=int, default=None)

    p_cv = sub.add_parser("search-convert", help="Convert raw *.raw.jsonl search outputs to normalized format.")
    p_cv.add_argument("raw", type=Path, nargs="+")
    p_cv.add_argument("--out-dir", type=Path, required=True)

    # Round 1
    p_r1p = sub.add_parser("r1-pool", help="Extract Round-1 search responses and build deduplicated pools.")
    p_r1p.add_argument("--smoke", action="store_true")

    p_r1r = sub.add_parser("r1-rerank", help="Rerank Round-1 pools with Qwen3-Reranker.")
    p_r1r.add_argument("--size", choices=["0.6B", "4B", "8B"], default="8B")
    p_r1r.add_argument("--shard", type=int, default=0)
    p_r1r.add_argument("--nshards", type=int, default=1)
    p_r1r.add_argument("--device", default="cuda:0")
    p_r1r.add_argument("--merge", action="store_true", help="Merge shard outputs into <size>.jsonl.")
    p_r1r.add_argument("--smoke", action="store_true")

    p_r1c = sub.add_parser("r1-configs", help="Build Round-1 document configs from reranked pools.")
    p_r1c.add_argument("--sizes", nargs="+", default=["8B"])
    p_r1c.add_argument("--smoke", action="store_true")

    p_r1e = sub.add_parser("r1-eval", help="Run Round-1 fact judge, answering, and answer judge (paid LLM).")
    p_r1e.add_argument("--configs", nargs="+", default=["original_only", "rerank_8B"])
    p_r1e.add_argument("--max-usd", type=float, default=40.0)
    p_r1e.add_argument("--smoke", action="store_true")

    # Round 2
    p_chk = sub.add_parser("check-mapping", help="Verify search_request() reproduces all Round-1 request headers.")
    p_chk.set_defaults(smoke=False)

    p_r2pl = sub.add_parser("r2-plan", help="Run Round-2 gap-query planner on Round-1 top-10 docs (paid LLM).")
    p_r2pl.add_argument("--max-usd", type=float, default=7.5)
    p_r2pl.add_argument("--smoke", action="store_true")

    p_r2ge = sub.add_parser("r2-gap-eval", help="Evaluate gap planner found/missing calls against fact-judge labels.")
    p_r2ge.add_argument("--smoke", action="store_true")

    p_r2p = sub.add_parser("r2-pool", help="Merge Round-2 search results into Round-1 pools.")
    p_r2p.add_argument("--planner", type=Path, default=None, help="Optional path to precomputed planner.jsonl.")
    p_r2p.add_argument("--smoke", action="store_true")

    p_r2r = sub.add_parser("r2-rerank", help="Score new Round-2 documents with Qwen3-Reranker and merge.")
    p_r2r.add_argument("--size", choices=["0.6B", "4B", "8B"], default="8B")
    p_r2r.add_argument("--shard", type=int, default=0)
    p_r2r.add_argument("--nshards", type=int, default=1)
    p_r2r.add_argument("--device", default="cuda:0")
    p_r2r.add_argument("--merge", action="store_true")
    p_r2r.add_argument("--smoke", action="store_true")

    p_sp = sub.add_parser("r2-select-pairs", help="Build (round-2 doc, gap query) pairs for V1–V3 scoring.")
    p_sp.add_argument("--planner", type=Path, default=None)
    p_sp.add_argument("--smoke", action="store_true")

    p_ss = sub.add_parser("r2-select-score", help="Score (round-2 doc, gap query) pairs with Qwen3-Reranker.")
    p_ss.add_argument("--size", choices=["0.6B", "4B", "8B"], default="8B")
    p_ss.add_argument("--shard", type=int, default=0)
    p_ss.add_argument("--nshards", type=int, default=1)
    p_ss.add_argument("--device", default="cuda:0")
    p_ss.add_argument("--merge", action="store_true")
    p_ss.add_argument("--smoke", action="store_true")

    p_sel = sub.add_parser("r2-select", help="Build V0–V3 selection variants and optionally compute offline coverage.")
    p_sel.add_argument("--planner", type=Path, default=None)
    p_sel.add_argument("--eval-coverage", action="store_true")
    p_sel.add_argument("--smoke", action="store_true")

    p_r2e = sub.add_parser("r2-eval", help="Run Round-2 fact judge (new docs), V0 & V3 answers/judges (paid LLM).")
    p_r2e.add_argument("--variant", default="V3")
    p_r2e.add_argument("--max-usd", type=float, default=15.0)
    p_r2e.add_argument("--smoke", action="store_true")

    p_r2rep = sub.add_parser("r2-report", help="Generate Round 1 vs Round 2 (V0 or V3) evaluation report.")
    p_r2rep.add_argument("--variant", default="V3")
    p_r2rep.add_argument("--smoke", action="store_true")

    args = ap.parse_args(argv)
    sm = getattr(args, "smoke", False) or None

    if args.cmd == "rewrite":
        if args.query:
            _print(rewrite.rewrite_query(args.query, max_variants=args.max_variants))
        elif args.inp and args.out:
            done, fails = rewrite.rewrite_file(
                args.inp, args.out, field=args.field, max_variants=args.max_variants,
                workers=args.workers, max_usd=args.max_usd,
            )
            _print({"processed": done, "failed": fails})
        else:
            ap.error("Provide --query or both --in and --out")
    elif args.cmd == "search-collect":
        search_collect.collect_requests(args.inp, args.out, workers=args.workers, limit=args.limit)
    elif args.cmd == "search-convert":
        for p in args.raw:
            files = sorted(p.glob("*.raw.jsonl")) if p.is_dir() else [p]
            for f in files:
                search_collect.convert_raw_file(f, args.out_dir)
    elif args.cmd == "r1-pool":
        _print(extract_pool.run_round1_extract_and_pool(smoke=sm))
    elif args.cmd == "r1-rerank":
        if args.merge:
            _print(rerank.merge_round1_rerank(size=args.size, nshards=args.nshards, smoke=sm))
        else:
            _print(rerank.rerank_round1_shard(size=args.size, shard=args.shard, nshards=args.nshards,
                                              device=args.device, smoke=sm))
            if args.nshards == 1:
                _print(rerank.merge_round1_rerank(size=args.size, nshards=1, smoke=sm))
    elif args.cmd == "r1-configs":
        _print(select_docs.run_round1_configs(sizes=tuple(args.sizes), smoke=sm))
    elif args.cmd == "r1-eval":
        _print(evaluate.evaluate_round1(configs=tuple(args.configs), smoke=sm, max_usd=args.max_usd))
    elif args.cmd == "check-mapping":
        res = gap_planner.check_request_mapping()
        _print(res)
        return 0 if res["mismatches"] == 0 else 1
    elif args.cmd == "r2-plan":
        _print(gap_planner.run_planner(smoke=sm, max_usd=args.max_usd))
    elif args.cmd == "r2-gap-eval":
        _print(report.evaluate_gap_planner(smoke=sm))
    elif args.cmd == "r2-pool":
        _print(extract_pool.run_round2_pool(smoke=sm, planner_path=args.planner))
    elif args.cmd == "r2-rerank":
        if args.merge:
            _print(rerank.merge_round2_rerank(size=args.size, nshards=args.nshards, smoke=sm))
        else:
            _print(rerank.rerank_round2_new_shard(size=args.size, shard=args.shard, nshards=args.nshards,
                                                  device=args.device, smoke=sm))
            if args.nshards == 1:
                _print(rerank.merge_round2_rerank(size=args.size, nshards=1, smoke=sm))
    elif args.cmd == "r2-select-pairs":
        _print(select_docs.build_gap_pairs(smoke=sm, planner_path=args.planner))
    elif args.cmd == "r2-select-score":
        if args.merge:
            _print(rerank.merge_gap_scores(size=args.size, nshards=args.nshards, smoke=sm))
        else:
            _print(rerank.score_gap_pairs_shard(size=args.size, shard=args.shard, nshards=args.nshards,
                                                device=args.device, smoke=sm))
            if args.nshards == 1:
                _print(rerank.merge_gap_scores(size=args.size, nshards=1, smoke=sm))
    elif args.cmd == "r2-select":
        rows = select_docs.build_selection_variants(smoke=sm, planner_path=args.planner)
        out_info = {"questions": len(rows)}
        if args.eval_coverage:
            _, choice = select_docs.evaluate_selection_coverage(smoke=sm, planner_path=args.planner)
            out_info["choice"] = choice
        _print(out_info)
    elif args.cmd == "r2-eval":
        _print(evaluate.evaluate_round2(variant=args.variant, smoke=sm, max_usd=args.max_usd))
    elif args.cmd == "r2-report":
        rep = report.build_report(variant=args.variant, smoke=sm)
        _print({"variant": rep["variant"], "overall": rep["overall"], "paired_correct": rep["paired_correct"]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
