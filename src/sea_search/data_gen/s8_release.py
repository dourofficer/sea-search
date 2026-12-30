"""S8: release folder + native-speaker spot-check sheet.

outputs/sea-queries-v2/<scale>/{test,test.xlang,pool}.jsonl -> data/sea-queries-v2/queries/
(dev scales: outputs/sea-queries-v2/<scale>/release/)
  test.jsonl, test.xlang.jsonl, pool.jsonl, corpus.jsonl (gold pages), names.jsonl, README.md,
  review/spotcheck.csv (+ one CSV per review language; 10% per language, ms and fil first)

The human spot-check itself has NOT happened: `meta.review` is null on every row.
"""
from __future__ import annotations

import csv
import json
import math
import random
import shutil
import time
from collections import Counter, defaultdict

from .. import llm
from .common import (STAGE_CFG, excerpt, load_inputs, log, read_report, release_dir, scale_parser,
                     write_jsonl, write_report)
from .config import LANGS, TIERS
from .io import iter_jsonl, read_jsonl
from .usage import stage_run

REVIEW_ORDER = ["ms", "fil", "th", "id", "vi", "en"]


def _passage(text: str, evidence: str | None, width=1500) -> str:
    t = text or ""
    if evidence:
        i = -1
        for k in (60, 30, 15):
            i = t.find(evidence[:k].strip())
            if i >= 0:
                break
        if i < 0:  # evidence was whitespace-normalised: locate it in a squashed copy, map back roughly
            from .common import squash
            j = squash(t).find(squash(evidence)[:40])
            i = j if j >= 0 else -1
        if i >= 0:
            s = max(0, i - width // 3)
            return t[s:s + width]
    return t[:width]


def role(f, names) -> str:
    def nm(q):
        return names.best(q, "en") or q
    if not f.get("relation") and not f.get("object") and f.get("value") is None:
        return f"fact about {nm(f['subject'])}"
    obj = nm(f["object"]) if f.get("object") else f.get("value")
    return f"{nm(f['subject'])} --[{f.get('relation') or f.get('pid')}]--> {obj}"


def _cb(r):
    if not r:
        return None
    return {"model_returned": r.get("model_returned"), "correct": r.get("correct"), "n": r.get("n"),
            "rate": r.get("rate"), "answers": r.get("answers")}


def release_row(c: dict, corpus, names, xlang: bool = False) -> dict:
    gold, facts = [], []
    for f in c["facts"]:
        d = corpus.get(f["doc_id"]) or {}
        ev = f.get("quote")
        facts.append({"sub_question": f["sub_question"], "answer": f["answer"], "url": d.get("url") or f.get("url"),
                      "doc_id": f["doc_id"], "evidence": ev, "stated_in": None,
                      **({"answer_src": f.get("answer_src"), "sub_question_src": f.get("sub_question_src")}
                         if xlang else {})})
        gold.append({"url": d.get("url"), "doc_id": f["doc_id"], "title": d.get("title"), "lang": d.get("lang"),
                     "source": d.get("source"), "qid": d.get("qid") or f["subject"], "role": role(f, names),
                     "evidence": ev, "text": _passage(d.get("text"), ev), "fetched_at": d.get("fetched_at"),
                     "revid": d.get("revid")})
    ch = c.get("checks", {})
    s3 = ch.get("step3") or {}
    s4 = ch.get("step4") or {}
    crit = ch.get("criteria") if xlang else s4.get("criteria")
    meta = {
        "type": c.get("type"), "popularity": c.get("popularity"), "hidden_names": c.get("hidden_names", []),
        "hidden_qids": c.get("hidden_qids", []), "path_id": c["path_id"], "cand_id": c["cand_id"],
        "has_web": any(g["source"] == "web" for g in gold),
        "tier_original": c.get("tier_original", c["tier"]),
        "demoted_from": ({"tier": c["demoted_from"]["tier"], "op": c["demoted_from"]["op"]}
                         if c.get("demoted_from") else None),
        "closed_book": {"flash": _cb(ch.get("closed_book_flash")), "pro": _cb(ch.get("closed_book_pro"))},
        "closed_book_correct": bool((ch.get("closed_book_flash") or {}).get("correct", 0) >= 2),
        "closed_book_pro_rate": (ch.get("closed_book_pro") or {}).get("rate"),
        "model_returned": {"generate": c["gen"]["model_returned"],
                           "closed_book_flash": (ch.get("closed_book_flash") or {}).get("model_returned"),
                           "closed_book_pro": (ch.get("closed_book_pro") or {}).get("model_returned"),
                           "grounded": (s3.get("grounded") or {}).get("model_returned"),
                           "uniqueness": (s4.get("uniqueness") or {}).get("model_returned"),
                           "criteria": (crit or {}).get("model_returned")},
        "checks": {"step1_repairs": (ch.get("step1") or {}).get("repairs", []),
                   "grounded_answer": (s3.get("grounded") or {}).get("answer"),
                   "leave_one_out": [{k: x[k] for k in ("removed", "answer", "answerable")} for x in s3.get("loo", [])],
                   "uniqueness": {k: (s4.get("uniqueness") or {}).get(k) for k in ("status", "conflicts", "sources")},
                   "criteria": {"verdict": (crit or {}).get("verdict"),
                                "items": [{"id": i.get("id"), "verdict": i.get("verdict")}
                                          for i in (crit or {}).get("items", [])]}},
        "review": None,
    }
    row = {"id": c["id"], "lang": c["lang"], "tier": c["tier"], "op": c["op"], "question": c["question"],
           "answer": c["answer"], "answer_type": c.get("answer_type"), "answer_value": c.get("answer_value"),
           "aliases": c.get("aliases", []), "facts": facts, "sub_questions": [f["sub_question"] for f in facts],
           "gold": gold, "entities": c["entities"], "country": c.get("country"),
           "assumes_country": c.get("assumes_country"), "locality": None, "meta": meta}
    if xlang:
        tr = c.get("translation", {})
        row["src_id"], row["src_lang"] = c["src_id"], c["src_lang"]
        row["meta"]["translation"] = {k: tr.get(k) for k in ("model", "model_returned", "attempts", "names_used",
                                                               "country_stated", "back_translation", "bt_judge",
                                                               "bt_model_returned")}
        row["meta"]["model_returned"]["translate"] = tr.get("model_returned")
        row["meta"]["model_returned"]["back_translation"] = tr.get("bt_model_returned")
    return row


def spotcheck(test, xlang, out_dir, rng):
    rows = []
    src_q = {t["id"]: t["question"] for t in test}
    by_lang = defaultdict(list)
    for r in test:
        by_lang[r["lang"]].append(("native", r))
    for r in xlang:
        by_lang[r["lang"]].append(("translated", r))
    order = 0
    summary = {}
    for lang in REVIEW_ORDER:
        items = by_lang.get(lang, [])
        nat = [x for x in items if x[0] == "native"]
        tr = [x for x in items if x[0] == "translated"]
        pick = rng.sample(nat, math.ceil(0.1 * len(nat))) if nat else []
        pick += rng.sample(tr, math.ceil(0.1 * len(tr))) if tr else []
        summary[lang] = {"native": len([p for p in pick if p[0] == "native"]),
                         "translated": len([p for p in pick if p[0] == "translated"]),
                         "of_native": len(nat), "of_translated": len(tr)}
        for kind, r in pick:
            order += 1
            rows.append({
                "order": order, "review_lang": lang, "kind": kind, "id": r["id"], "tier": r["tier"], "op": r["op"],
                "question": r["question"], "answer": r["answer"], "aliases": " | ".join(r["aliases"]),
                "source_question": src_q.get(r.get("src_id"), "") if kind == "translated" else "",
                "gold_urls": " ".join(g["url"] or "" for g in r["gold"]),
                "evidence": " || ".join((f.get("evidence") or "")[:300] for f in r["facts"]),
                "facts": " || ".join(f"{f['sub_question']} -> {f['answer']}" for f in r["facts"]),
                "verdict (PASS/WARN/FAIL)": "", "issue (language/names/ambiguous/answer/other)": "",
                "note": ""})
    review = out_dir / "review"
    if review.exists():
        shutil.rmtree(review)
    review.mkdir(parents=True)
    if rows:
        cols = list(rows[0].keys())
        with open(review / "spotcheck.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        for lang in REVIEW_ORDER:
            lr = [r for r in rows if r["review_lang"] == lang]
            if lr:
                with open(review / f"spotcheck_{lang}.csv", "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=cols)
                    w.writeheader()
                    w.writerows(lr)
    return summary, len(rows)


def usage_section(scale: str) -> str:
    """API usage and money of this scale's runs (sea_v2.usage ledger)."""
    from . import usage
    calls, runs = usage.load_calls(scale), usage.load_runs(scale)
    if not calls:
        return "\n## API usage\n\nNo ledger rows for this scale.\n"
    s = usage.summarize_rows(calls)
    t = s["total"]
    billed = sum(r["billed_usd"] for r in runs if r.get("billed_usd") is not None and not r.get("parent_run_id"))
    out = ["\n## API usage and cost\n",
           f"{t['calls']} API calls recorded for this build scale (cache hits not counted); "
           f"{t['prompt_tokens']:,} input tokens, {t['reasoning_tokens']:,} reasoning tokens, "
           f"{t['output_tokens']:,} visible output tokens. Money billed (account balance delta over the runs): "
           f"${billed:.2f}; estimated from measured per-token prices: "
           + (f"${t['est_usd']:.2f}" if t["est_usd"] is not None else "unknown (prices not configured)") +
           f". Details: `notes/api-usage/sea-queries-v2/{scale}/summary.md`.\n"]
    rows = [[k, a["calls"], f"{a['prompt_tokens']:,}", f"{a['reasoning_tokens']:,}", f"{a['output_tokens']:,}",
             a["latency_median"], "unknown" if a["est_usd"] is None else f"${a['est_usd']:.3f}"]
            for k, a in {**s["by_step"]}.items()]
    out.append(_table(["step", "calls", "input tokens", "reasoning tokens", "output tokens", "median latency s",
                       "estimated USD"], rows))
    return "\n".join(out)


def _table(header, rows):
    s = "| " + " | ".join(header) + " |\n|" + "|".join("---" for _ in header) + "|\n"
    for r in rows:
        s += "| " + " | ".join(str(x) for x in r) + " |\n"
    return s


def readme(scale, test, xlang, pool, corpus_n, names_n, d, spot, spot_n) -> str:
    s3, s4, s6, s7 = (read_report(d, k) or {} for k in ("s3", "s4", "s6", "s7"))
    lines = []
    lines.append("---\nlanguage: [th, id, vi, ms, fil, en]\ntask_categories: [question-answering, text-retrieval]\n"
                 "pretty_name: SEA Queries v2\nconfigs:\n- config_name: native\n  default: true\n  data_files: "
                 "[{split: test, path: test.jsonl}]\n- config_name: xlang\n  data_files: [{split: test, path: "
                 "test.xlang.jsonl}]\n- config_name: pool\n  data_files: [{split: train, path: pool.jsonl}]\n"
                 "- config_name: corpus\n  data_files: [{split: corpus, path: corpus.jsonl}]\n---\n")
    lines.append("# SEA Queries v2\n")
    if scale == "pilot":
        lines.append("> **Build scale: `pilot`.** This is a pilot build that measures the pipeline's pass "
                     "rates; it is not the 750-question release. Counts below are pilot counts.\n")
    elif scale != "full":
        lines.append(f"> **Build scale: `{scale}`.** Development build (hand-made fixture or S2 smoke output); "
                     f"not a pilot and not a release.\n")
    lines.append("> **Not yet reviewed by humans.** The native-speaker spot-check (10% per language, Malay and "
                 "Filipino first) has not happened; the sample sheet is in `review/`. `meta.review` is null on "
                 "every row.\n>\n> **Locality (S5) is deferred.** No independent web search was available, so "
                 "`locality` and every `facts[*].stated_in` are `null`, the 60%-local-only selection quota was not "
                 "applied, and the uniqueness check in S4 compared facts only against the entity's Wikipedia pages "
                 "in other languages (not web search results).\n")
    lines.append("Search questions written natively in Thai, Indonesian, Vietnamese, Malay and Filipino. Each "
                 "question has a short gold answer, the facts needed to reach it, and the pages (gold documents) "
                 "that state each fact. Questions were generated backwards from pages chosen first "
                 "(`notes/wp1.1.md`), filtered by programmatic checks, a closed-book test, a grounded and "
                 "leave-one-out test, a uniqueness check and a criteria checklist (`src/criteria/v2/`).\n")
    lines.append("## Files\n")
    lines.append(_table(["File", "Rows", "Content"], [
        ["`test.jsonl`", len(test), "Native questions: the question is in the language of its gold pages."],
        ["`test.xlang.jsonl`", len(xlang), "Cross-language variants of test questions (en + the other SEA "
                                           "languages); gold pages unchanged."],
        ["`pool.jsonl`", len(pool), "Training pool (th, id, vi only); no entity shared with the test set."],
        ["`corpus.jsonl`", corpus_n, "The gold pages (full text) of test and pool questions."],
        ["`names.jsonl`", names_n, "Name table: every stored name of each entity, per language."],
        ["`review/spotcheck*.csv`", spot_n, "Sample for the native-speaker spot-check (not yet done)."]]))
    # counts per lang x tier
    lines.append("\n## Questions per language and tier\n")
    tc = Counter((r["lang"], r["tier"]) for r in test)
    xc = Counter((r["src_lang"], r["tier"]) for r in xlang)
    rows = [[l] + [tc[(l, t)] for t in TIERS] + [sum(tc[(l, t)] for t in TIERS)] +
            [sum(xc[(l, t)] for t in TIERS)] for l in LANGS]
    lines.append(_table(["lang", "T1", "T2", "T3", "native total", "variants (from this lang)"], rows))
    oc = Counter((r["tier"], r["op"]) for r in test)
    lines.append("\nOperations in the test set: " + ", ".join(f"{t} {o}: {n}" for (t, o), n in sorted(oc.items())) + "\n")
    lines.append("\nNon-Wikipedia gold page: " + f"{sum(1 for r in test if r['meta']['has_web'])} of {len(test)} native questions.\n")

    # funnel
    lines.append("\n## Pass rates of every stage\n")
    lines.append("### Funnel per language and tier\n")
    f4 = s4.get("funnel_per_cell", {})
    s6c = s6.get("cells", {})
    s7c = s7.get("per_source_cell", {})
    s3c = s3.get("per_cell", {})
    rows = []
    for l in LANGS:
        for t in TIERS:
            k = f"{l}-{t}"
            a = s3c.get(k, {})
            b = f4.get(k, {})
            avail = s6c.get(k, {}).get("available", 0)
            cand = b.get("candidates", a.get("candidates", 0))
            ratio = f"{cand / avail:.1f}" if avail else "n/a"
            gen_fail = sum(v for kk, v in a.items() if kk.startswith("skipped_") and kk not in
                           ("skipped_s2_recheck", "skipped_years_between_dates"))
            rows.append([k, a.get("paths", 0), a.get("jobs", 0), gen_fail, a.get("candidates", 0),
                         b.get("dropped_s2_recheck", 0) + a.get("skipped_s2_recheck", 0), cand,
                         b.get("step1", 0), b.get("step2", 0),
                         b.get("step3", 0), b.get("step4", 0), avail, s6c.get(k, {}).get("selected", 0),
                         f"{s7c.get(k, {}).get('passed', 0)}/{s7c.get(k, {}).get('attempted', 0)}", ratio])
    lines.append(_table(["cell", "paths", "S3 jobs", "S3 generator skip/error", "S3 candidates",
                         "paths dropped (S2 recheck)", "S4 input", "S4.1 programmatic", "S4.2 closed-book",
                         "S4.3 grounded+LOO", "S4.4 unique+criteria", "after dedup", "S6 selected",
                         "S7 variants passed/attempted", "candidates per usable item"], rows))
    lines.append("\n`paths` = S2 paths of the cell; S3 generates one candidate per job (a job = one path; only part "
                 "of the paths is used when a cell has more than it needs, preferring paths with a low S2 risk penalty "
                 "and a non-Wikipedia page); paths flagged by the S2 recheck were dropped before any model call.\n")
    lines.append("\n`candidates per usable item` = S4 input / verified items left after near-duplicate removal: "
                 "the oversampling ratio this build implies (n/a where nothing survived).\n")
    lines.append("\nS4 counts are by the candidate's original tier; T3 items demoted to T2 in step 3 are counted "
                 f"in their T3 row ({s4.get('demoted_T3_to_T2', 0)} demoted).\n")
    lines.append("### S3 generation\n")
    lines.append(f"- jobs {s3.get('jobs')}, candidates {s3.get('candidates')}, skipped {s3.get('skipped')} "
                 f"({json.dumps(s3.get('skip_reasons', {}), ensure_ascii=False)}); oversampling ratio: "
                 f"{'one candidate per path (pilot)' if s3.get('ratio') is None else 'per-cell table in src/sea_v2/common.py'}\n")
    lines.append("### S4 filters\n")
    rates = s4.get("pass_rate_per_step", {})
    tot = s4.get("funnel_total", {})
    lines.append(_table(["step", "in", "pass", "pass rate"], [
        ["1 programmatic", tot.get("candidates"), tot.get("step1"), rates.get("step1")],
        ["2 closed-book (flash x3)", tot.get("step1"), tot.get("step2"), rates.get("step2")],
        ["3 grounded + leave-one-out (pro)", tot.get("step2"), tot.get("step3"), rates.get("step3")],
        ["4 uniqueness + criteria (pro)", tot.get("step3"), tot.get("step4"), rates.get("step4")]]))
    lines.append("\nRejection reasons (count of candidates; a step-1 candidate can have several):\n")
    for st, rs in (s4.get("reject_reasons") or {}).items():
        lines.append(f"- {st}: " + ", ".join(f"{k} {v}" for k, v in rs.items()))
    lines.append(f"\nMean pro closed-book rate over verified items: {s4.get('pro_closed_book_rate_mean')} "
                 f"(stored per item in `meta.closed_book.pro`; a flag, not a filter).\n")
    lines.append("### S6 selection\n")
    if s6.get("excluded_by_review"):
        lines.append(f"- {len(s6['excluded_by_review'])} verified items were excluded by hand after the gate review "
                     f"before S7 (a reviewer read samples of every language; `outputs/sea-queries-v2/{scale}/s6_exclude.json`):\n")
        lines.append(_table(["cand_id", "reason"], [[x["cand_id"], x["reason"]] for x in s6["excluded_by_review"]]))
    lines.append(f"- verified {s6.get('verified')} (after those exclusions), after near-duplicate removal (bge-m3, cos >= 0.92; same path; "
                 f"same entities+answer) {s6.get('after_dedup')}, selected {s6.get('test')}, pool {s6.get('pool')} "
                 f"({json.dumps(s6.get('pool_per_lang', {}))}); target per cell {s6.get('final_per_cell')}.\n")
    short = []
    for k, v in sorted((s6.get("cells") or {}).items()):
        q = {n: x for n, x in v.get("quotas", {}).items() if isinstance(x, dict) and x.get("shortfall")}
        if v.get("shortfall") or q:
            short.append([k, f"{v['selected']}/{v['target']}",
                          "; ".join(f"{n} {x['selected']}/{x['min']}" for n, x in q.items()) or "-"])
    if short:
        lines.append("Shortfalls (selected/target):\n")
        lines.append(_table(["cell", "questions", "quota shortfalls"], short))
    lines.append("\nThe local-only quota is disabled (S5 deferred).\n")
    lines.append("### S7 cross-language variants\n")
    lines.append(f"- {s7.get('translated_items')} test questions translated (cap per cell: {s7.get('cap_per_cell')}), "
                 f"{s7.get('variants_attempted')} variants attempted, {s7.get('variants_passed')} passed.\n")
    lines.append("- Outcomes: " + json.dumps(s7.get("totals", {})) + "\n")
    pt = s7.get("per_target", {})
    lines.append(_table(["target language", "attempted", "passed"],
                        [[k, v.get("attempted"), v.get("passed")] for k, v in pt.items()]))
    if s7.get("criteria_fail_items"):
        lines.append("\nFailed criteria items among variants dropped at grading: " +
                     json.dumps(s7["criteria_fail_items"]) + "\n")
    lines.append("\n### Spot-check sample\n")
    lines.append(_table(["review language", "native", "translated"],
                        [[k, f"{v['native']} of {v['of_native']}", f"{v['translated']} of {v['of_translated']}"]
                         for k, v in spot.items()]))
    notes = d / "build_notes.md"
    if notes.exists():
        lines.append("\n## Build notes\n\n" + notes.read_text("utf-8").strip() + "\n")
    lines.append(usage_section(scale))
    lines.append(FORMAT_DOC)
    from . import usage as _u
    _calls = _u.load_calls(scale)
    _on = [r for r in _calls if r.get("reasoning_on")]
    _leaks = sum(1 for r in _calls if r.get("reasoning_on") is False and (r.get("reasoning_tokens") or 0) > 0)
    _on_by = Counter(f"`{r.get('tag')}` ({r.get('reasoning') or 'on'})" for r in _on)
    from .config import LLM_REASONING
    _cfg_on = sorted(k for k, v in LLM_REASONING.items() if v not in (False, "off") and k != "calibrate")
    lines.append(f"\n## Models\n\nGeneration and translation: `deepseek-v4.1-flash`; verification: `deepseek-v4-pro`; "
                 f"closed-book reader: `deepseek-v4.1-flash`. The model name returned by the API is stored on every "
                 f"row in `meta.model_returned`. Models returned in this build: "
                 f"{', '.join(sorted(models_seen(test + xlang)))}.\n\n"
                 f"Reasoning (\"thinking\") was disabled (`thinking: {{type: disabled}}`) on every call except the "
                 f"S4 step-3 grounded call (all gold pages) of the multi-hop ops, which used `reasoning_effort: low` "
                 f"(config `LLM_REASONING`: {', '.join(f'`{k}`' for k in _cfg_on) or 'none'}; decided 2026-11-25 "
                 f"after `outputs/sea-queries-v2/exp_reasoning/report.md`). Leave-one-out, closed-book, judges, uniqueness, grading, "
                 f"generation and translation ran with reasoning off. Recorded calls: {len(_calls) - len(_on)} of "
                 f"{len(_calls)} with reasoning off ({_leaks} of them still reported reasoning tokens); with reasoning "
                 f"on: " + (", ".join(f"{k} {n}" for k, n in sorted(_on_by.items())) or "none") + ".\n")
    lines.append(f"\nBuilt {time.strftime('%Y-%m-%d %H:%M')} by `src/sea_v2/s8_release.py --scale {scale}`.\n")
    return "\n".join(lines)


def models_seen(rows) -> set:
    out = set()

    def walk(x):
        if isinstance(x, str):
            out.add(x)
        elif isinstance(x, (list, tuple)):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            for y in x.values():
                walk(y)
    for r in rows:
        walk(r["meta"]["model_returned"])
    return {m for m in out if m}


FORMAT_DOC = """
## Question format

One JSON object per line (`test.jsonl`, `pool.jsonl`). Fields added in v2 are marked *v2*.

```json
{
  "id": "th-T2-bridge-0001230",       // <lang>-<tier>-<op>-<S2 path number><variant>; suffix d = demoted from T3
  "lang": "th",                       // language of the question: th | id | vi | ms | fil (+ en in xlang)
  "tier": "T2",                       // T1 | T2 | T3 (number of gold pages)
  "op": "bridge",                     // single | bridge | comparison | chain | temporal | years_between
  "question": "...",
  "answer": "...",                    // Thai year answers are Buddhist-era years; the CE year is an alias
  "answer_type": "place",             // v2: person|place|organisation|work|date|year|number|other
  "answer_value": null,               // v2: CE ISO date/year for dates, plain number for numbers, else null
  "aliases": ["..."],                 // other accepted forms of the same value
  "facts": [                          // one per hop, in reasoning order
    {"sub_question": "...", "answer": "...", "url": "...", "doc_id": "wiki:th:123",
     "evidence": "exact sentence(s) of the page that state the fact",
     "stated_in": null}               // v2: languages the fact is stated in (S5, deferred: null)
  ],
  "sub_questions": ["..."],
  "gold": [                           // the pages that state the facts, same order
    {"url": "...", "doc_id": "...", "title": "...", "lang": "th", "source": "wikipedia",  // wikipedia | web
     "qid": "Q...", "role": "A --[director]--> B", "evidence": "...",
     "text": "passage of the page around the evidence", "fetched_at": "...", "revid": 123}
  ],
  "entities": ["Q...", "Q..."],
  "country": "TH",                    // v2: TH | ID | VN | MY | BN | PH
  "assumes_country": false,           // v2: true if the question relies on the reader assuming the country
  "locality": null,                   // v2: local-only | en-available | multi (S5, deferred: null)
  "meta": {
    "type": "work", "popularity": "torso",
    "hidden_names": ["..."], "hidden_qids": ["Q..."],     // entities the question describes without naming
    "path_id": "...", "cand_id": "...", "has_web": false,
    "tier_original": "T3", "demoted_from": {"tier": "T3", "op": "chain"},   // v2: set when S4 demoted a T3
    "closed_book": {"flash": {"correct": 0, "n": 2, "rate": 0.0, "answers": []},
                    "pro":   {"correct": 1, "n": 3, "rate": 0.333, "answers": []}},   // v2
    "closed_book_correct": false,     // flash correct >= 2 of 3 (always false in test: those were dropped)
    "closed_book_pro_rate": 0.333,
    "model_returned": {"generate": "deepseek-v4.1-flash-1017", "...": "..."},          // v2
    "checks": {"step1_repairs": [], "grounded_answer": "...", "leave_one_out": [],
               "uniqueness": {"status": "ok|no_xref_pages", "conflicts": [], "sources": {}},
               "criteria": {"verdict": "PASS", "items": [{"id": "IN-1", "verdict": "PASS"}]}},
    "review": null                    // filled by the native-speaker spot-check (not yet done)
  }
}
```

A cross-language variant (`test.xlang.jsonl`) has the same fields, with these differences:

- `id` is the source id plus a language suffix; `src_id` and `src_lang` point back to the source.
- `lang`, `question`, `answer`, `aliases` and the sub-questions and answers in `facts` are in the variant's
  language; `facts[*].answer_src` / `sub_question_src` keep the source-language forms.
- `aliases` also contains the source answer and aliases, so an answer in either language scores as correct.
- `gold`, `entities` and `country` are those of the source question. Every entity name in a variant comes from
  the name table (checked by code); when the source relied on the reader assuming the country, the variant
  states it.
- `meta.translation` holds the back-translation, its judgement, the names used and the number of attempts;
  `meta.closed_book.flash` is the closed-book test of the variant itself; `meta.checks.criteria` is the
  `out_lang.md` grading.

## Corpus format

```json
{"doc_id": "wiki:th:12345", "url": "...", "title": "...", "lang": "th", "lang_score": 0.99,
 "source": "wikipedia", "qid": "Q...", "fetched_at": "...", "revid": 123, "text": "full page text"}
```
Every `gold[*].doc_id` / `facts[*].doc_id` is the `doc_id` of exactly one corpus row.

## Notes for use

- Score a predicted answer against `answer` and `aliases`. Dates: compare at the precision of the gold value
  (`answer_value`). Thai Buddhist-era year = CE + 543.
- Another page may state the same fact; `facts` lets retrieval be scored per fact rather than per URL.
- Filter on `meta.closed_book_pro_rate` to measure retrieval without the stronger model's own knowledge.
"""


def main(argv=None):
    ap = scale_parser("S8: write the release folder and the spot-check sheet")
    args = ap.parse_args(argv)
    with stage_run(args.scale, "s8", args.max_usd) as run:
        return _main(args, run)


def _main(args, run):
    d, corpus, names = load_inputs(args.scale)
    test_in = read_jsonl(d / "test.jsonl")
    xl_in = read_jsonl(d / "test.xlang.jsonl")
    pool_in = read_jsonl(d / "pool.jsonl")
    out = release_dir(args.scale)
    out.mkdir(parents=True, exist_ok=True)
    test = [release_row(c, corpus, names) for c in test_in]
    xlang = [release_row(c, corpus, names, xlang=True) for c in xl_in]
    pool = [release_row(c, corpus, names) for c in pool_in]
    write_jsonl(out / "test.jsonl", test)
    write_jsonl(out / "test.xlang.jsonl", xlang)
    write_jsonl(out / "pool.jsonl", pool)
    doc_ids, qids = [], set()
    for r in test + pool:
        for g in r["gold"]:
            if g["doc_id"] not in doc_ids:
                doc_ids.append(g["doc_id"])
        qids |= set(r["entities"])
    keep = ("doc_id", "url", "title", "lang", "lang_score", "source", "qid", "fetched_at", "revid", "text")
    corpus_rows = [{k: corpus[i].get(k) for k in keep} for i in doc_ids if i in corpus]
    write_jsonl(out / "corpus.jsonl", corpus_rows)
    name_rows = [names.rows[q] for q in sorted(qids) if q in names.rows]
    write_jsonl(out / "names.jsonl", name_rows)
    spot, spot_n = spotcheck(test, xlang, out, random.Random(11))
    (out / "README.md").write_text(readme(args.scale, test, xlang, pool, len(corpus_rows), len(name_rows), d, spot,
                                          spot_n), "utf-8")
    rep = {"scale": args.scale, "out": str(out), "test": len(test), "xlang": len(xlang), "pool": len(pool),
           "corpus": len(corpus_rows), "names": len(name_rows), "spotcheck": spot}
    run.items = run.survivors = len(test) + len(xlang) + len(pool)
    run.item_label, run.survivor_label = "rows read", "rows released"
    write_report(d, "s8", rep)
    log("s8", f"wrote {out}: test={len(test)} xlang={len(xlang)} pool={len(pool)} corpus={len(corpus_rows)}")
    return rep


if __name__ == "__main__":
    from .usage import cli
    cli(main)
