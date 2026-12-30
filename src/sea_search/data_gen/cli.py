"""Unified CLI for the SEA Queries v2 data generation pipeline (stages S1–S8).

Examples:
    sea-datagen run --scale pilot --from s1 --to s8 --max-usd 10
    sea-datagen run --scale full  --from s3 --to s8 --max-usd 30
    sea-datagen stage s1 --scale pilot
    sea-datagen validate --scale pilot
    sea-datagen usage --scale pilot
"""
from __future__ import annotations

import argparse
import sys
import time

from .. import llm
from .common import SCALE_CHOICES, log, stage_dir
from .io import iter_jsonl
from .usage import stage_run

ALL_STAGES = [
    ("s1", "sea_search.data_gen.s1_seeds", [], ["seeds.jsonl"]),
    ("s2", "sea_search.data_gen.s2_paths", ["seeds.jsonl"], ["paths.jsonl", "corpus.jsonl", "names.jsonl"]),
    ("s3", "sea_search.data_gen.s3_generate", ["paths.jsonl", "corpus.jsonl", "names.jsonl"], ["candidates.jsonl"]),
    ("s4", "sea_search.data_gen.s4_filter", ["candidates.jsonl"], ["verified.jsonl", "rejected.jsonl"]),
    ("s6", "sea_search.data_gen.s6_select", ["verified.jsonl"], ["test.jsonl", "pool.jsonl"]),
    ("s7", "sea_search.data_gen.s7_translate", ["test.jsonl"], ["test.xlang.jsonl"]),
    ("s8", "sea_search.data_gen.s8_release", ["test.jsonl", "test.xlang.jsonl", "pool.jsonl"], ["reports/s8.json"]),
]
STAGE_MAP = {s[0]: s for s in ALL_STAGES}


def up_to_date(d, inputs: list[str], outputs: list[str]) -> bool:
    outs = [d / o for o in outputs]
    ins = [d / i for i in inputs]
    if not all(o.exists() for o in outs):
        return False
    if not ins:
        return True
    newest_in = max((i.stat().st_mtime for i in ins if i.exists()), default=0)
    return min(o.stat().st_mtime for o in outs) >= newest_in


def _run_stage(name: str, scale: str, extra_args: list[str] | None = None) -> None:
    _, mod_name, _, _ = STAGE_MAP[name]
    mod = __import__(mod_name, fromlist=["main"])
    argv = ["--scale", scale] + (extra_args or [])
    if name in ("s1", "s2"):
        old_argv = sys.argv
        try:
            sys.argv = [mod_name, *argv]
            mod.main()
        finally:
            sys.argv = old_argv
    else:
        mod.main(argv)


def cmd_run(args: argparse.Namespace) -> int:
    d = stage_dir(args.scale)
    names = [s[0] for s in ALL_STAGES]
    i0, i1 = names.index(args.start), names.index(args.end)
    if i0 > i1:
        raise SystemExit(f"--from {args.start} comes after --to {args.end}")
    todo = ALL_STAGES[i0:i1 + 1]
    forced = args.force
    llm.RUN_CONTEXT["scale"] = args.scale

    try:
        with stage_run(args.scale, "runner", args.max_usd) as run:
            run.item_label, run.survivor_label = "paths", "native test items"
            if (d / "paths.jsonl").exists():
                run.items = sum(1 for _ in iter_jsonl(d / "paths.jsonl"))
            for name, mod_name, ins, outs in todo:
                if not forced and up_to_date(d, ins, outs):
                    log("run", f"{name}: up to date, skipped")
                    continue
                forced = True
                log("run", f"{name}: start ({mod_name} --scale {args.scale})")
                t0 = time.time()
                extra = ["--no-fineweb"] if (name == "s2" and args.no_fineweb) else []
                _run_stage(name, args.scale, extra)
                log("run", f"{name}: done in {time.time() - t0:.0f}s; llm so far {llm.stats_summary()}")
            if (d / "paths.jsonl").exists():
                run.items = sum(1 for _ in iter_jsonl(d / "paths.jsonl"))
            if (d / "test.jsonl").exists():
                run.survivors = sum(1 for _ in iter_jsonl(d / "test.jsonl"))
    except llm.BudgetExceeded as e:
        log("run", f"STOPPED: {e}. Rerun the same command (with a higher --max-usd) to resume from the LLM cache.")
        return 3
    log("run", "Note: S5 (locality) is deferred (no web search during generation); locality/stated_in are null.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sea-datagen", description="SEA Queries v2 data generation pipeline (S1–S8).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="Run a contiguous range of stages (default: s3 -> s8).")
    p_run.add_argument("--scale", choices=SCALE_CHOICES, default="pilot")
    p_run.add_argument("--from", dest="start", default="s3", choices=[s[0] for s in ALL_STAGES])
    p_run.add_argument("--to", dest="end", default="s8", choices=[s[0] for s in ALL_STAGES])
    p_run.add_argument("--force", action="store_true", help="Rerun stages even if outputs are newer than inputs.")
    p_run.add_argument("--max-usd", type=float, default=None, help="Budget guard in USD (resumable via LLM cache).")
    p_run.add_argument("--no-fineweb", action="store_true", help="Skip FineWeb-2 web-page scan during S2.")

    p_st = sub.add_parser("stage", help="Run a single stage with arbitrary stage flags.")
    p_st.add_argument("name", choices=[s[0] for s in ALL_STAGES])
    p_st.add_argument("--scale", choices=SCALE_CHOICES, default="pilot")
    p_st.add_argument("extra", nargs=argparse.REMAINDER, help="Extra flags forwarded to the stage.")

    p_val = sub.add_parser("validate", help="Validate S1/S2 outputs (seeds, paths, corpus, names).")
    p_val.add_argument("--scale", choices=SCALE_CHOICES, default="pilot")
    p_val.add_argument("--sample", type=int, default=25)

    p_us = sub.add_parser("usage", help="Rebuild and print the LLM usage/cost summary for a scale.")
    p_us.add_argument("--scale", choices=SCALE_CHOICES, default="pilot")

    args = ap.parse_args(argv)
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "stage":
        _run_stage(args.name, args.scale, args.extra)
        return 0
    if args.cmd == "validate":
        from . import validate_s12
        old = sys.argv
        try:
            sys.argv = ["validate_s12", "--scale", args.scale, "--sample", str(args.sample)]
            validate_s12.main()
        finally:
            sys.argv = old
        return 0
    if args.cmd == "usage":
        from . import usage
        old = sys.argv
        try:
            sys.argv = ["usage", "--scale", args.scale]
            usage.main()
        finally:
            sys.argv = old
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
