"""API usage and cost accounting (owner: S3-S8 agent).

Files, per scale (notes/api-usage/sea-queries-v2/<scale>/):
- calls.jsonl  one row per real API call (written by sea_v2.llm; cache hits are not rows)
- runs.jsonl   one row per stage run and per runner run: items, survivors, cache hits, wall-clock,
               balance before/after (authoritative USD delta of the whole account), estimated USD
- summary.md   human-readable summary rebuilt from the two files above

Money: the proxy reports no per-call cost. The authoritative figure is the account balance delta
(GET /v1/dashboard/billing/subscription, 500,000 quota units = 1 USD) around each run; concurrent use
of the same key by anyone else would be included, so the timestamps are recorded. Per-model / per-step
costs are apportioned with the measured price table `config.LLM_PRICES` (see `--calibrate`).

    PYTHONPATH=src .venv/bin/python -m sea_v2.usage --scale pilot    # rebuild + print summary.md
    PYTHONPATH=src .venv/bin/python -m sea_v2.usage --calibrate      # measure effective prices (spends ~$0.1)
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

from .. import llm
from .io import USAGE, iter_jsonl

USAGE_DIR = lambda scale: llm.usage_root() / scale  # noqa: E731  ($SEA_USAGE_DIR overrides USAGE)


# ------------------------------------------------------------------ run bookkeeping
class Run:
    def __init__(self, scale, stage, parent=None, max_usd=None):
        self.scale, self.stage = scale, stage
        self.parent = parent
        self.run_id = f"{stage}-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{random.randint(0, 9999):04d}"
        self.items = None        # samples processed by the stage
        self.survivors = None    # samples that passed the stage
        self.item_label = "items"
        self.survivor_label = "survivors"
        self.max_usd = max_usd
        self.status = "running"


_CHILDREN: dict = defaultdict(set)


def _install_sigterm():
    """Turn SIGTERM into SystemExit so that an interrupted stage still writes its run row (main thread only)."""
    import signal
    import threading
    if threading.current_thread() is not threading.main_thread():
        return

    def _h(signum, frame):
        raise SystemExit(f"terminated by signal {signum}")
    try:
        signal.signal(signal.SIGTERM, _h)
    except Exception:
        pass


@contextmanager
def stage_run(scale: str, stage: str, max_usd: float | None = None):
    """Wrap one stage (or the whole runner). Sets the ledger context, snapshots the balance, enforces the
    budget, and on exit appends a run row + rebuilds summary.md (also when the stage fails)."""
    parent_ctx = dict(llm.RUN_CONTEXT)
    parent = parent_ctx.get("run_id") if parent_ctx.get("stage") == "runner" else None
    run = Run(scale, stage, parent=parent, max_usd=max_usd)
    if parent:
        _CHILDREN[parent].add(run.run_id)
    llm.RUN_CONTEXT.update({"scale": scale, "stage": stage, "run_id": run.run_id,
                            "parent_run_id": parent})
    b0 = llm.balance()
    run.b0 = b0
    if b0:
        print(f"[usage] {stage} start: balance ${b0['remain_usd']:.2f} remaining of "
              f"${b0['hard_limit_usd']} (used ${b0['used_usd']:.2f})", flush=True)
    _install_sigterm()
    own_budget = max_usd is not None and not llm.BUDGET
    if own_budget:
        llm.set_budget(max_usd, b0)
    t0 = time.time()
    try:
        yield run
        run.status = "ok"
    except llm.BudgetExceeded as e:
        run.status = f"stopped: {e}"
        raise
    except BaseException as e:
        run.status = f"failed: {type(e).__name__}: {str(e)[:200]}"
        raise
    finally:
        wall = time.time() - t0
        b1 = llm.balance()
        if own_budget:
            llm.set_budget(None)
        row = {"run_id": run.run_id, "parent_run_id": parent, "scale": scale, "stage": stage,
               "status": run.status, "start": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
               "end": time.strftime("%Y-%m-%dT%H:%M:%S"), "wall_s": round(wall, 1),
               "items": run.items, "survivors": run.survivors, "item_label": run.item_label,
               "survivor_label": run.survivor_label, "max_usd": max_usd,
               "cache_hits": {f"{t}|{m}": n for (rid, t, m), n in llm.HITS.items()
                              if rid == run.run_id or (stage == "runner" and _is_child(rid, run.run_id))},
               "balance_before": b0, "balance_after": b1,
               "billed_usd": (round((b1["used_quota"] - b0["used_quota"]) / llm.QUOTA_PER_USD, 4)
                              if b0 and b1 else None)}
        d = USAGE_DIR(scale)
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "runs.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        try:
            summ = summarize_run(scale, row)
            print(format_run_short(row, summ), flush=True)
            rebuild(scale)
        except Exception as e:  # accounting must never break a stage
            print(f"[usage] summary failed: {e}", flush=True)
        llm.RUN_CONTEXT.clear()
        llm.RUN_CONTEXT.update(parent_ctx)


def _is_child(rid, parent_id) -> bool:
    return rid is not None and rid in _CHILDREN.get(parent_id, set())


# ------------------------------------------------------------------ statistics
def _pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, int(round(p / 100 * (len(xs) - 1)))))
    return xs[k]


def _agg(rows: list[dict]) -> dict:
    ok = [r for r in rows if r.get("model_returned")]
    n = len(rows)
    pt = sum(r["prompt_tokens"] for r in ok)
    cpt = sum(r["cached_prompt_tokens"] for r in ok)
    ct = sum(r["completion_tokens"] for r in ok)
    rt = sum(r["reasoning_tokens"] for r in ok)
    ot = sum(r["output_tokens"] for r in ok)
    lat = [r["latency_s"] for r in rows]
    outs = [r["output_tokens"] for r in ok]
    chars = [r["output_chars"] for r in ok]
    costs = [llm.est_cost(r["model"], r, r.get("reasoning_on", True)) for r in ok]
    known = [c for c in costs if c is not None]
    return {
        "calls": n, "ok_calls": len(ok),
        "errors": sum(1 for r in rows if r.get("error")),
        "transport_errors": sum(1 for r in rows if not r.get("model_returned")),
        "http_429": sum(1 for r in rows if "status=429" in str(r.get("error") or "")),
        "reasoning_off_calls": sum(1 for r in rows if r.get("reasoning_on") is False),
        # calls sent with thinking disabled that still report reasoning tokens (proxy ignored the flag)
        "reasoning_leaks": sum(1 for r in ok if r.get("reasoning_on") is False and (r.get("reasoning_tokens") or 0) > 0),
        "retries": sum(1 for r in rows if (r.get("attempt") or 0) > 0),
        "truncated": sum(1 for r in rows if r.get("finish_reason") == "length"),
        "prompt_tokens": pt, "cached_prompt_tokens": cpt, "completion_tokens": ct,
        "reasoning_tokens": rt, "output_tokens": ot,
        "prompt_per_call": round(pt / len(ok), 1) if ok else None,
        "reasoning_per_call": round(rt / len(ok), 1) if ok else None,
        "output_per_call": round(ot / len(ok), 1) if ok else None,
        "output_tokens_mean": round(statistics.mean(outs), 1) if outs else None,
        "output_tokens_median": statistics.median(outs) if outs else None,
        "output_chars_mean": round(statistics.mean(chars), 1) if chars else None,
        "output_chars_median": statistics.median(chars) if chars else None,
        "latency_mean": round(statistics.mean(lat), 2) if lat else None,
        "latency_median": round(statistics.median(lat), 2) if lat else None,
        "latency_p95": _pct(lat, 95),
        "reasoning_share_of_completion": round(rt / ct, 3) if ct else None,
        "reasoning_share_of_all_tokens": round(rt / (pt + ct), 3) if pt + ct else None,
        "est_usd": round(sum(known), 4) if known else None,
        "est_usd_complete": len(known) == len(ok),
    }


def load_calls(scale: str) -> list[dict]:
    return list(iter_jsonl(USAGE_DIR(scale) / "calls.jsonl"))


def load_runs(scale: str) -> list[dict]:
    return list(iter_jsonl(USAGE_DIR(scale) / "runs.jsonl"))


def summarize_rows(rows: list[dict]) -> dict:
    by_model, by_step, by_ms = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows:
        by_model[r["model"]].append(r)
        mode = r.get("reasoning")  # ledger rows since 2026-11-25; steps with reasoning on are listed per mode
        by_step[(r.get("tag") or "untagged") + (f" [{mode}]" if mode and mode != "off" else "")].append(r)
        by_ms[f"{r.get('tag') or 'untagged'}|{r['model']}"].append(r)
    return {"total": _agg(rows), "by_model": {k: _agg(v) for k, v in sorted(by_model.items())},
            "by_step": {k: _agg(v) for k, v in sorted(by_step.items())},
            "returned_models": dict(Counter(r.get("model_returned") for r in rows if r.get("model_returned")))}


def run_rows(scale: str, run: dict, calls: list[dict] | None = None) -> list[dict]:
    calls = load_calls(scale) if calls is None else calls
    rid = run["run_id"]
    return [c for c in calls if c.get("run_id") == rid or c.get("parent_run_id") == rid]


def summarize_run(scale: str, run: dict, calls: list[dict] | None = None) -> dict:
    s = summarize_rows(run_rows(scale, run, calls))
    t = s["total"]
    hits = sum((run.get("cache_hits") or {}).values())
    s["cache_hits"] = hits
    items, surv = run.get("items"), run.get("survivors")
    billed = run.get("billed_usd")
    money = billed if billed is not None else t["est_usd"]
    s["per_item"] = None
    if items:
        s["per_item"] = {"calls": round(t["calls"] / items, 2),
                         "tokens": round((t["prompt_tokens"] + t["completion_tokens"]) / items, 1),
                         "usd": round(money / items, 5) if money is not None else None}
    if surv:
        s["per_survivor_usd"] = round(money / surv, 5) if money is not None else None
    s["billed_usd"] = billed
    s["est_vs_billed"] = (round(t["est_usd"] / billed, 3) if billed and t["est_usd"] is not None else None)
    return s


def _usd(x):
    return "unknown" if x is None else f"${x:.4f}"


def format_run_short(run: dict, s: dict) -> str:
    t = s["total"]
    return (f"[usage] {run['stage']} {run['status']}: {run.get('items')} {run.get('item_label')} -> "
            f"{run.get('survivors')} {run.get('survivor_label')}; calls {t['calls']} (+{s['cache_hits']} cache "
            f"hits), tokens in {t['prompt_tokens']:,} / reasoning {t['reasoning_tokens']:,} / out "
            f"{t['output_tokens']:,}; wall {run['wall_s']:.0f}s; billed {_usd(run.get('billed_usd'))}, "
            f"estimated {_usd(t['est_usd'])}")


def _table(header, rows):
    out = "| " + " | ".join(header) + " |\n|" + "|".join("---" for _ in header) + "|\n"
    for r in rows:
        out += "| " + " | ".join("" if x is None else str(x) for x in r) + " |\n"
    return out


def _group_table(groups: dict) -> str:
    hdr = ["", "calls", "err", "429", "retry", "trunc", "reas off", "reas leaks", "in tok", "cached in", "reasoning", "out (visible)",
           "in/call", "reas/call", "out/call (mean)", "out med", "chars mean", "chars med", "lat mean", "lat med",
           "lat p95",
           "reas share", "est USD"]
    rows = []
    for k, a in groups.items():
        rows.append([k, a["calls"], a["errors"], a["http_429"], a["retries"], a["truncated"],
                     a["reasoning_off_calls"], a["reasoning_leaks"], f"{a['prompt_tokens']:,}",
                     f"{a['cached_prompt_tokens']:,}", f"{a['reasoning_tokens']:,}", f"{a['output_tokens']:,}",
                     a["prompt_per_call"], a["reasoning_per_call"], a["output_per_call"],
                     a["output_tokens_median"], a["output_chars_mean"], a["output_chars_median"], a["latency_mean"],
                     a["latency_median"], a["latency_p95"], a["reasoning_share_of_all_tokens"],
                     _usd(a["est_usd"]) if a["est_usd"] is not None else "unknown"])
    return _table(hdr, rows)


def rebuild(scale: str) -> str:
    calls, runs = load_calls(scale), load_runs(scale)
    pr = llm.prices()
    lines = [f"# API usage: scale `{scale}`\n",
             f"Rebuilt {time.strftime('%Y-%m-%d %H:%M')} from `calls.jsonl` ({len(calls)} API calls) and "
             f"`runs.jsonl` ({len(runs)} runs).\n",
             "Money: **billed** = change of the account's used quota around the run (proxy billing "
             "endpoint, 500,000 units = $1; authoritative, but includes any concurrent use of the key: "
             "check the run timestamps). **estimated** = tokens x the measured price table "
             "`config.LLM_PRICES` (" + ("not configured" if not pr else "measured, not official") +
             "), used to split cost by model and step. Reasoning tokens are billed as output.\n"]
    if pr:
        lines.append(_table(["model", "USD/1M input", "USD/1M cached input", "USD/1M output", "source"],
                            [[m, p.get("input"), p.get("cached_input"), p.get("output"), p.get("source", "")]
                             for m, p in pr.items()]))
    lines.append("\n## Runs\n")
    rows = []
    for r in runs:
        s = summarize_run(scale, r, calls)
        t = s["total"]
        rows.append([r["start"], r["stage"], r["status"][:40], r.get("items"), r.get("survivors"), t["calls"],
                     s["cache_hits"], f"{t['prompt_tokens']:,}", f"{t['reasoning_tokens']:,}",
                     f"{t['output_tokens']:,}", r["wall_s"], _usd(r.get("billed_usd")), _usd(t["est_usd"]),
                     s["est_vs_billed"], (s.get("per_item") or {}).get("usd"), s.get("per_survivor_usd")])
    lines.append(_table(["start", "stage", "status", "items", "survivors", "calls", "cache hits", "in tok",
                         "reasoning tok", "out tok", "wall s", "billed", "estimated", "est/billed",
                         "USD/item", "USD/survivor"], rows))
    # latest runner run, else latest run per stage
    runner = [r for r in runs if r["stage"] == "runner"]
    focus = runner[-1:] if runner else []
    seen = set()
    for r in reversed(runs):
        if r["stage"] != "runner" and r["stage"] not in seen and (not focus or r.get("parent_run_id") ==
                                                                   focus[0]["run_id"]):
            seen.add(r["stage"])
            focus.append(r)
    for r in focus:
        s = summarize_run(scale, r, calls)
        lines.append(f"\n## {r['stage']} run {r['run_id']} ({r['status']})\n")
        lines.append(f"- {r.get('items')} {r.get('item_label')} processed, {r.get('survivors')} "
                     f"{r.get('survivor_label')}; wall-clock {r['wall_s']:.0f} s; cache hits {s['cache_hits']}")
        if s.get("per_item"):
            lines.append(f"- per {r.get('item_label')[:-1] if r.get('item_label', '').endswith('s') else 'item'}: "
                         f"{s['per_item']['calls']} calls, {s['per_item']['tokens']} tokens, "
                         f"{_usd(s['per_item']['usd'])}")
        if s.get("per_survivor_usd") is not None:
            lines.append(f"- per surviving item: {_usd(s['per_survivor_usd'])}")
        lines.append(f"- billed {_usd(r.get('billed_usd'))} (balance {r.get('balance_before', {}) and r['balance_before'].get('used_quota')} -> "
                     f"{r.get('balance_after', {}) and r['balance_after'].get('used_quota')} quota, "
                     f"{r['start']} .. {r['end']}); estimated {_usd(s['total']['est_usd'])}"
                     + (f" (est/billed {s['est_vs_billed']})" if s["est_vs_billed"] else ""))
        lines.append(f"- returned models: {json.dumps(s['returned_models'])}\n")
        lines.append("By model:\n")
        lines.append(_group_table({**s["by_model"], "ALL": s["total"]}))
        lines.append("\nBy step:\n")
        lines.append(_group_table(s["by_step"]))
    lines.append("\n## All calls of this scale\n")
    s = summarize_rows(calls)
    # money of this scale = runs not nested in a recorded runner run (stage runs started on their own, or whose
    # runner has not finished yet, count themselves)
    runner_ids = {r["run_id"] for r in runs if r["stage"] == "runner"}
    billed_all = sum(r["billed_usd"] for r in runs if r.get("billed_usd") is not None
                     and (not r.get("parent_run_id") or r["parent_run_id"] not in runner_ids))
    lines.append(f"- billed over top-level runs: ${billed_all:.4f}; estimated over all calls: "
                 f"{_usd(s['total']['est_usd'])}\n")
    lines.append(_group_table({**s["by_model"], "ALL": s["total"]}))
    lines.append("\n" + _group_table(s["by_step"]))
    text = "\n".join(lines)
    d = USAGE_DIR(scale)
    d.mkdir(parents=True, exist_ok=True)
    (d / "summary.md").write_text(text, "utf-8")
    return text


# ------------------------------------------------------------------ calibration
WORDS = ("river mountain lantern copper harbor meadow violin pepper candle orbit marble falcon tunnel "
         "cedar parrot glacier saddle velvet anchor quartz bamboo thunder pillow lagoon ember walnut "
         "cobalt prairie sparrow ginger compass mosaic willow canyon").split()


def _calib_call(model, kind, i, rng, reasoning=True):
    if kind == "input":
        body = " ".join(rng.choice(WORDS) for _ in range(6000))
        msg = f"[{rng.random()}] Count nothing. {body}\nReply with the single word: ok"
        mt = 1024
    elif kind == "cached":
        body = " ".join(random.Random(4242).choice(WORDS) for _ in range(6000))
        msg = f"{body}\nReply with the single word: ok [{i}]"
        mt = 1024
    else:
        msg = f"[{rng.random()}] Write a story of about 1200 words about a lighthouse keeper. No title."
        mt = 6000
    return llm.chat(model, [{"role": "user", "content": msg}], max_tokens=mt, use_cache=False,
                    tag=f"calibrate.{kind}", reasoning=reasoning)


def calibrate(n: int = 3, settle: float = 25.0, reasoning: bool = True):
    """Measure effective USD/token rates per model: batches of input-heavy, cached-input and output-heavy
    calls, with balance snapshots (after a settle delay) around each batch. Solves the 3x3 system per model."""
    import numpy as np
    llm.RUN_CONTEXT.update({"scale": "calibration", "stage": "calibrate",
                            "run_id": f"calibrate-{time.strftime('%Y%m%dT%H%M%S')}"})
    rng = random.Random(time.time())
    out = {}
    for model in (llm.FLASH, llm.PRO):
        rows, deltas = [], []
        for kind in ("input", "cached", "output"):
            time.sleep(settle)
            b0 = llm.balance()
            toks = np.zeros(3)
            for i in range(n):
                r = _calib_call(model, kind, i, rng, reasoning)
                u = r["usage"]
                cached = u.get("cached_prompt_tokens") or 0
                toks += [(u["prompt_tokens"] or 0) - cached, cached, u["completion_tokens"] or 0]
            time.sleep(settle)
            b1 = llm.balance()
            d = (b1["used_quota"] - b0["used_quota"]) / llm.QUOTA_PER_USD
            rows.append(toks)
            deltas.append(d)
            print(f"{model} {kind}: tokens uncached/cached/out = {toks.tolist()} billed ${d:.5f}", flush=True)
        A, y = np.array(rows), np.array(deltas)
        sol, *_ = np.linalg.lstsq(A, y, rcond=None)
        out[model] = {"input": round(sol[0] * 1e6, 4), "cached_input": round(sol[1] * 1e6, 4),
                      "output": round(sol[2] * 1e6, 4), "batches": [
                          {"kind": k, "tokens": t.tolist(), "billed_usd": d} for k, t, d in
                          zip(("input", "cached", "output"), rows, deltas)]}
        print(model, {k: v for k, v in out[model].items() if k != "batches"}, flush=True)
    p = USAGE_DIR("calibration") / f"calibration_reasoning_{'on' if reasoning else 'off'}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"date": time.strftime("%Y-%m-%d %H:%M"), "reasoning": reasoning,
                             "prices_usd_per_1M": out}, indent=1))
    print("written", p)
    return out


def project(scale: str = "pilot", final_per_cell: int = 50, safety: float = 1.2, targets: int = 5) -> str:
    """Project calls, tokens, money and wall-clock of the full run from this scale's measured per-item rates
    and funnel (latest ok run of each stage)."""
    import math
    from .config import LANGS, TIERS
    from .common import read_report, stage_dir
    d = stage_dir(scale)
    s3, s4, s6, s7 = (read_report(d, k) or {} for k in ("s3", "s4", "s6", "s7"))

    def cands(cell):  # S4 input (after any S2-recheck drop), else S3 candidates
        b = (s4.get("funnel_per_cell", {}) or {}).get(cell)
        return b.get("candidates", 0) if b else (s3.get("per_cell", {}).get(cell, {}) or {}).get("candidates", 0)
    runs_all = load_runs(scale)
    calls = load_calls(scale)
    # per stage: every real call of this scale (each prompt is paid once thanks to the cache, so interrupted and
    # resumed runs add up to one fresh run), divided by the items of the largest run of that stage. Wall-clock
    # is estimated as the summed call latency / 6 (the proxy's concurrency), i.e. a throughput-bound run.
    per = {}
    for st in ("s3", "s4", "s7"):
        rows_ = [c for c in calls if c.get("stage") == st]
        items = max([r.get("items") or 0 for r in runs_all if r["stage"] == st] + [0])
        if not rows_ or not items:
            continue
        t = _agg(rows_)
        per[st] = {"items": items, "calls": t["calls"] / items,
                   "tokens": (t["prompt_tokens"] + t["completion_tokens"]) / items,
                   "usd": (t["est_usd"] or 0) / items,
                   "wall_s": sum(c["latency_s"] for c in rows_) / 6 / items}
    # yield per cell = usable (after dedup) / candidates
    cells, tier_y = {}, {}
    for t in TIERS:
        c = sum(cands(f"{l}-{t}") for l in LANGS)
        u = sum((s6.get("cells", {}).get(f"{l}-{t}", {}) or {}).get("available", 0) for l in LANGS)
        tier_y[t] = u / c if c else None
    need = 0
    rows = []
    for l in LANGS:
        for t in TIERS:
            c = cands(f"{l}-{t}")
            u = (s6.get("cells", {}).get(f"{l}-{t}", {}) or {}).get("available", 0)
            y = u / c if c and u else None
            yy = y or tier_y.get(t)
            n = math.ceil(final_per_cell / yy * safety) if yy else None
            need += n or 0
            rows.append([f"{l}-{t}", c, u, f"{y:.3f}" if y else "0 (tier avg used)" if yy else "n/a",
                         f"{(1 / yy):.1f}" if yy else "n/a", n])
    variants = final_per_cell * len(LANGS) * len(TIERS) * targets
    lines = [f"# Full-run projection from `{scale}` measurements\n",
             f"Target {final_per_cell} per language x tier ({final_per_cell * 15} native questions), x{targets} "
             f"translations ({variants} variants); safety factor {safety} on the candidate count for quota "
             f"constraints and selection losses. Per-item rates: all real calls of each stage at this scale (interrupted + resumed runs) / items of its largest run; wall-clock = summed latency / 6.\n",
             _table(["cell", "pilot candidates", "pilot usable", "yield", "candidates per usable item",
                     f"full candidates (=paths) needed"], rows),
             f"\nTotal candidates (one per path) needed: **{need}**.\n"]
    rows, tot = [], {"calls": 0, "usd": 0, "wall_s": 0}
    for st, n_items in (("s3", need), ("s4", need), ("s7", variants)):
        p = per.get(st)
        if not p:
            rows.append([st, n_items, "no pilot data", "", "", ""])
            continue
        c, u, w = p["calls"] * n_items, p["usd"] * n_items, p["wall_s"] * n_items
        tot["calls"] += c
        tot["usd"] += u
        tot["wall_s"] += w
        rows.append([st, n_items, f"{p['calls']:.2f}", f"{c:,.0f}", f"${u:,.2f}", f"{w / 3600:.1f} h"])
    lines.append(_table(["stage", "items", "calls/item (pilot)", "calls", "USD (est.)", "wall-clock @6"], rows))
    lines.append(f"\n**Total: {tot['calls']:,.0f} calls, ${tot['usd']:,.2f}, {tot['wall_s'] / 3600:.1f} h wall-clock at "
                 f"concurrency 6** (S1-S2 and S6/S8 not included; S6/S8 make no API calls).\n")
    text = "\n".join(lines)
    (USAGE_DIR(scale) / "projection.md").write_text(text, "utf-8")
    return text


def cli(main_fn):
    """Entry point wrapper for stage modules: a budget stop exits cleanly with code 3."""
    import sys
    try:
        main_fn()
    except llm.BudgetExceeded as e:
        print(f"STOPPED: {e}. Outputs were not written; rerun to resume from the LLM cache.", flush=True)
        sys.exit(3)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scale", default="pilot")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--balance", action="store_true")
    ap.add_argument("--project", action="store_true", help="project the full run from this scale's measurements")
    ap.add_argument("--reasoning", choices=["on", "off"], default="off", help="reasoning mode for --calibrate")
    args = ap.parse_args(argv)
    if args.balance:
        print(llm.balance())
        return
    if args.calibrate:
        calibrate(reasoning=args.reasoning == "on")
        return
    if args.project:
        print(project(args.scale))
        return
    print(rebuild(args.scale))


if __name__ == "__main__":
    main()
