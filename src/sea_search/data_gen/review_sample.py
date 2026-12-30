"""Print a sample of surviving questions per language for a manual quality review (no API calls).

    PYTHONPATH=src .venv/bin/python -m sea_v2.review_sample --scale pilot --n 4 [--xlang 2] [--rejected 3]
"""
from __future__ import annotations

import argparse
import random

from .common import stage_dir
from .config import LANGS
from .io import read_jsonl


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", default="pilot")
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--xlang", type=int, default=2)
    ap.add_argument("--rejected", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args(argv)
    d = stage_dir(args.scale)
    rng = random.Random(args.seed)
    test = read_jsonl(d / "test.jsonl")
    xl = read_jsonl(d / "test.xlang.jsonl")
    rej = read_jsonl(d / "rejected.jsonl")
    for lang in LANGS:
        items = [c for c in test if c["lang"] == lang]
        print(f"\n==================== {lang}: {len(items)} test items")
        for c in rng.sample(items, min(args.n, len(items))):
            pro = (c["checks"].get("closed_book_pro") or {}).get("rate")
            print(f"- [{c['id']}] {c['question']}\n    answer: {c['answer']} | aliases: {c.get('aliases', [])[:4]} | "
                  f"type {c.get('answer_type')} | pro closed-book {pro}")
            for f in c["facts"]:
                print(f"    * {f['sub_question']} -> {f['answer']}  <{f.get('url')}>")
                print(f"      quote: {(f.get('quote') or '')[:200]}")
        vs = [v for v in xl if v["lang"] == lang]
        for v in rng.sample(vs, min(args.xlang, len(vs))):
            print(f"  ~ variant [{v['id']}] {v['question']} -> {v['answer']}\n      src: {v['src_question']}")
        rs = [r for r in rej if r["lang"] == lang and r["rejected_at"]["step"] >= 3]
        for r in rng.sample(rs, min(args.rejected, len(rs))):
            print(f"  x rejected step {r['rejected_at']['step']} {r['reasons']}: {r['question']} -> {r['answer']}")


if __name__ == "__main__":
    main()
