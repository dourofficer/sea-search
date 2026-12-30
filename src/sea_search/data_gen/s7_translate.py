"""S7: cross-language variants (see notes/wp1.1.md, S7).

test.jsonl -> test.xlang.jsonl + xlang_rejected.jsonl (+ reports/s7.json)

Each test question is translated by flash into English and the other four SEA languages. Checks, in order:
1. script check (code): every entity named in the source question is written with a name from the name
   table (target-language name, else source-language name / English label / native name); hidden entities
   stay hidden in every script; names the model reports outside the table must be copied from the source;
   the country is stated when the source assumed it; no now/current words; answer not in the question;
   language id of the question.
2. back-translation by pro, compared with the source.
   A failure at 1 or 2 triggers one regeneration with the problems as feedback; a second failure drops it.
3. closed-book test with flash (x3, dropped if >= 2/3 correct).
4. grading by pro against out_lang.md + the hop file; pass only if no item fails.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from .. import llm
from .common import (COUNTRY_ALT, COUNTRY_IN, GEN_MODEL, S7_TARGET_ORDER, STAGE_CFG, VERIFY_MODEL, compound_question,
                     load_inputs, log, now_words_in, scale_parser, strip_names, write_jsonl, write_report)
from .io import read_jsonl
from .usage import stage_run
from .langid import detect
from .names import contains, norm
from .prompts import backtranslate_prompt, translate_prompt
from .s4_filter import (COMPARE_OPS, answer_in_text, closed_book, grade, hidden_leaks, item_for_grading,
                        question_lang_ok)


def table_forms(names, qid, tgt, src_lang) -> list[str]:
    """Names a translation may use for `qid` in `tgt`, preferred first: the target-language names; otherwise
    the English (Latin-script) label, the native name, then the source-language name (OUT-2's order)."""
    tg = names.names(qid, tgt)
    if tg:
        return tg[:6]
    out = []
    for n in names.names(qid, "en")[:3] + names.native(qid)[:2] + names.names(qid, src_lang)[:3]:
        if n not in out:
            out.append(n)
    return out


def check_forms(names, qid, tgt, src_lang) -> list[str]:
    """Every table name accepted by the script check (target, source, English, native)."""
    out = []
    for n in names.names(qid, tgt) + names.names(qid, src_lang) + names.names(qid, "en") + names.native(qid):
        if n not in out:
            out.append(n)
    return out


def script_check(src: dict, var: dict, tgt: str, names) -> list[str]:
    probs = []
    q = var.get("question") or ""
    if not q or not var.get("answer"):
        return ["empty_question_or_answer"]
    nq = norm(q)
    hidden = set(src.get("hidden_qids", []))
    for qid in src["entities"]:
        if qid in hidden:
            continue
        if not names.find_in(src["question"], [qid]):
            continue  # the source question does not name this entity
        forms = check_forms(names, qid, tgt, src["lang"])
        if forms and not any(contains(nq, f) for f in forms):
            probs.append(f"entity {qid} is not written with a listed name; use one of "
                         f"{table_forms(names, qid, tgt, src['lang'])[:4]}")
    leaks = hidden_leaks(q, src, names)
    if leaks:
        probs.append(f"hidden entity named in the question: {[l[1] for l in leaks][:3]}")
    allowed_any = set()
    for qid in src["entities"]:
        allowed_any |= {norm(n) for n in check_forms(names, qid, tgt, src["lang"])}
    country_forms = {norm(x) for cc in COUNTRY_IN.values() for x in cc.values()} | \
                    {norm(x) for xs in COUNTRY_ALT.values() for x in xs}
    for u in var.get("names_used") or []:
        if not isinstance(u, dict):
            continue
        t, s_, qid = str(u.get("target") or ""), str(u.get("source") or ""), u.get("qid")
        if not t or norm(t) not in nq:
            continue
        if qid and qid in hidden:
            continue  # a description of a hidden entity, not a name (leaks are checked above)
        if qid and qid in src["entities"]:
            if norm(t) not in {norm(n) for n in check_forms(names, qid, tgt, src["lang"])} and \
                    not any(contains(norm(t), n) for n in check_forms(names, qid, tgt, src["lang"])):
                probs.append(f"name '{t}' for {qid} is not in the name table")
        elif norm(t) != norm(s_) and norm(t) not in allowed_any and norm(t) not in country_forms \
                and norm(t) not in norm(src["question"]):
            probs.append(f"name '{t}' (source '{s_}') is neither from the name table nor copied from the source")
    if src.get("assumes_country"):
        cc = src.get("country")
        forms = [COUNTRY_IN.get(cc, {}).get(tgt, "")] + list(COUNTRY_IN.get(cc, {}).values()) + COUNTRY_ALT.get(cc, [])
        if not any(f and contains(nq, f) for f in forms):
            probs.append(f"the country is not stated (write '{COUNTRY_IN.get(cc, {}).get(tgt, cc)}')")
    nw = now_words_in(q, tgt)
    if nw:
        probs.append(f"time-dependent words {nw}")
    if src["op"] not in COMPARE_OPS:
        if answer_in_text(q, [var["answer"], src["answer"]] + list(var.get("aliases") or []),
                          src.get("answer_value"), src.get("answer_type")):
            probs.append("the answer appears in the question")
    named = [n for qid in src["entities"] for n in check_forms(names, qid, tgt, src["lang"])]
    if src["op"] not in COMPARE_OPS and compound_question(strip_names(q, named), tgt):
        probs.append("the question asks two questions; ask one question with one answer")
    ok_lang, linfo = question_lang_ok(q, tgt, named)
    if not ok_lang:
        probs.append(f"question detected as '{linfo['detected']}', not {tgt}"
                     + (f" (Indonesian words: {linfo['indonesian_words']})" if linfo.get("indonesian_words") else ""))
    return probs


def translate_one(src: dict, tgt: str, names) -> dict:
    hidden = set(src.get("hidden_qids", []))
    allowed = [{"qid": q, "role": "hidden" if q in hidden else "named",
                "allowed": table_forms(names, q, tgt, src["lang"])} for q in src["entities"]]
    cc = src.get("country")
    cname = COUNTRY_IN.get(cc, {}).get(tgt, cc)
    attempts, feedback, models = [], None, set()
    var = None
    for attempt in range(2):
        prompt = translate_prompt(src, tgt, allowed, cname, bool(src.get("assumes_country")), feedback)
        r = llm.chat(GEN_MODEL, [{"role": "user", "content": prompt}], max_tokens=3072, json=True,
                     tag="s7.translate", validate=lambda p: isinstance(p, dict) and isinstance(p.get("question"), str)
                     and p.get("answer") not in (None, "") and isinstance(p.get("facts", []), list))
        models.add(r["model_returned"])
        var = r.get("parsed")
        var = var if isinstance(var, dict) else {}
        probs = script_check(src, var, tgt, names)
        rec = {"attempt": attempt, "question": var.get("question"), "script_problems": probs}
        if not probs:
            b = llm.chat(VERIFY_MODEL, [{"role": "user", "content": backtranslate_prompt(src, var, tgt)}],
                         max_tokens=2048, json=True, tag="s7.back_translate",
                         validate=lambda p: isinstance(p, dict) and isinstance(p.get("same_meaning"), bool)
                         and isinstance(p.get("answer_equivalent"), bool))
            bt = b.get("parsed")
            bt = bt if isinstance(bt, dict) else {}
            rec["back_translation"] = bt
            rec["bt_model_returned"] = b["model_returned"]
            if bt.get("same_meaning") is True and bt.get("answer_equivalent") is True:
                attempts.append(rec)
                return {"ok": True, "var": var, "attempts": attempts, "models": sorted(models)}
            feedback = ("A back-translation check found these problems: " +
                        "; ".join(map(str, bt.get("problems") or ["meaning or answer differs"])) +
                        f"\nBack-translation of your question: {bt.get('back_translation')}")
        else:
            feedback = "A script check found these problems: " + "; ".join(probs)
        attempts.append(rec)
    last = attempts[-1]
    reason = "script_check" if last.get("script_problems") else "back_translation"
    return {"ok": False, "reason": reason, "var": var, "attempts": attempts, "models": sorted(models)}


def build_variant(src: dict, tgt: str, t: dict) -> dict:
    var = t["var"]
    aliases = []
    src_forms = [src["answer"]] + src.get("aliases", [])
    for a in (var.get("aliases") or []):
        a = str(a)
        # a Buddhist-era year in a non-Thai alias mixes eras ('22 January 2507'): drop it
        if tgt != "th" and any(int(y) >= 2300 for y in re.findall(r"\b(\d{4})\b", a)):
            continue
        if a and a not in aliases and norm(a) != norm(var.get("answer", "")):
            aliases.append(a)
    for a in src_forms:
        a = str(a)
        if a and a not in aliases and norm(a) != norm(var.get("answer", "")):
            aliases.append(a)
    vfacts = var.get("facts") or []
    facts = []
    for i, f in enumerate(src["facts"]):
        vf = vfacts[i] if i < len(vfacts) and isinstance(vfacts[i], dict) else {}
        facts.append({**f, "sub_question": vf.get("sub_question") or f["sub_question"],
                      "answer": vf.get("answer") or f["answer"], "answer_src": f["answer"],
                      "sub_question_src": f["sub_question"]})
    last = t["attempts"][-1]
    return {**{k: v for k, v in src.items() if k not in ("checks", "split")},
            "id": f"{src['id']}-{tgt}", "src_id": src["id"], "src_lang": src["lang"], "lang": tgt,
            "question": var["question"], "answer": str(var["answer"]), "aliases": aliases, "facts": facts,
            "src_question": src["question"], "src_answer": src["answer"],
            "translation": {"model": GEN_MODEL, "model_returned": t["models"], "attempts": len(t["attempts"]),
                            "names_used": var.get("names_used"), "country_stated": var.get("country_stated"),
                            "back_translation": (last.get("back_translation") or {}).get("back_translation"),
                            "bt_judge": {k: v for k, v in (last.get("back_translation") or {}).items()
                                         if k != "back_translation"},
                            "bt_model_returned": last.get("bt_model_returned"),
                            "history": t["attempts"]},
            "checks": {}}


def process(src: dict, tgt: str, names, corpus) -> dict:
    t = translate_one(src, tgt, names)
    if not t["ok"]:
        return {"ok": False, "step": t["reason"], "src_id": src["id"], "lang": tgt, "detail": t}
    v = build_variant(src, tgt, t)
    cb = closed_book(v, names, GEN_MODEL, tag="s7.closed_book_flash")
    v["checks"]["closed_book_flash"] = cb
    if cb["correct"] >= 2:
        return {"ok": False, "step": "closed_book", "src_id": src["id"], "lang": tgt, "variant": v,
                "detail": f"{cb['correct']}/{cb['n']}"}
    nm = {q: {lg: names.names(q, lg)[:4] for lg in (tgt, src["lang"], "en") if names.names(q, lg)}
          for q in src["entities"]}
    item = item_for_grading(v, corpus, extra={"src_question": src["question"], "src_answer": src["answer"],
                                              "src_lang": src["lang"], "names": nm})
    ok, ginfo = grade(item, "out_lang.md", v["tier"], "s7.criteria")
    v["checks"]["criteria"] = ginfo
    if not ok:
        return {"ok": False, "step": "criteria", "src_id": src["id"], "lang": tgt, "variant": v,
                "detail": [f.get("id") for f in ginfo["fails"]] or ginfo["missing_items"]}
    return {"ok": True, "variant": v}


def main(argv=None):
    ap = scale_parser("S7: cross-language variants")
    ap.add_argument("--targets", default=None,
                    help="comma-separated target languages, in this order (default: all, en th id vi ms fil)")
    args = ap.parse_args(argv)
    with stage_run(args.scale, "s7", args.max_usd) as run:
        return _main(args, run)


def _main(args, run):
    cfg = STAGE_CFG[args.scale]
    d, corpus, names = load_inputs(args.scale)
    test = read_jsonl(d / "test.jsonl")
    cap = cfg["s7_max_per_cell"]
    chosen, per = [], Counter()
    for c in test:
        k = (c["lang"], c["tier"])
        if cap is None or per[k] < cap:
            chosen.append(c)
            per[k] += 1
    targets = [t for t in S7_TARGET_ORDER if t in cfg["s7_targets"]] + \
              [t for t in cfg["s7_targets"] if t not in S7_TARGET_ORDER]
    if args.targets:
        targets = [t for t in args.targets.split(",") if t]
    # target-major order (en first, then th, id, vi, ms, fil): the thread pool takes jobs in this order, so a budget
    # stop leaves the earlier target languages complete
    jobs = [(c, t) for t in targets for c in chosen if t != c["lang"]]
    if args.limit:
        jobs = jobs[:args.limit]
    log("s7", f"{len(test)} test items, {len(chosen)} translated (cap {cap}/cell) -> {len(jobs)} variants")
    res = llm.pmap(lambda j: process(j[0], j[1], names, corpus), jobs, desc="s7 translate")
    out, rej = [], []
    stats = defaultdict(Counter)
    for (c, tgt), r in zip(jobs, res):
        key = f"{c['lang']}->{tgt}"
        stats[key]["attempted"] += 1
        if isinstance(r, Exception):
            step = "not_run_budget" if "SEA_LLM_CACHE_ONLY" in str(r) else "llm_error"
            rej.append({"src_id": c["id"], "lang": tgt, "step": step, "detail": str(r)})
            stats[key][step] += 1
        elif r["ok"]:
            out.append(r["variant"])
            stats[key]["passed"] += 1
            if r["variant"]["translation"]["attempts"] > 1:
                stats[key]["passed_after_regeneration"] += 1
        else:
            rej.append({k: v for k, v in r.items() if k != "ok"})
            stats[key][f"dropped_{r['step']}"] += 1
    write_jsonl(d / "test.xlang.jsonl", out)
    write_jsonl(d / "xlang_rejected.jsonl", rej)
    tot = Counter()
    for v in stats.values():
        tot.update(v)
    by_tgt, by_src_tier = defaultdict(Counter), defaultdict(Counter)
    src_by_id = {c["id"]: c for c in chosen}
    for (c, tgt), r in zip(jobs, res):
        ok = not isinstance(r, Exception) and r["ok"]
        by_tgt[tgt]["attempted"] += 1
        by_tgt[tgt]["passed"] += ok
        by_src_tier[f"{c['lang']}-{c['tier']}"]["attempted"] += 1
        by_src_tier[f"{c['lang']}-{c['tier']}"]["passed"] += ok
    rep = {"scale": args.scale, "test_items": len(test), "translated_items": len(chosen), "cap_per_cell": cap,
           "variants_attempted": len(jobs), "variants_passed": len(out), "totals": dict(tot),
           "per_pair": {k: dict(v) for k, v in sorted(stats.items())},
           "per_target": {k: dict(v) for k, v in sorted(by_tgt.items())},
           "per_source_cell": {k: dict(v) for k, v in sorted(by_src_tier.items())},
           "criteria_fail_items": dict(Counter(i for r in rej if r.get("step") == "criteria"
                                               for i in (r.get("detail") or []))),
           "llm": llm.stats_summary()}
    run.items, run.survivors = len(jobs), len(out)
    run.item_label, run.survivor_label = "variants attempted", "variants passed"
    write_report(d, "s7", rep)
    log("s7", f"variants passed {len(out)}/{len(jobs)}; {dict(tot)}")
    return rep


if __name__ == "__main__":
    from .usage import cli
    cli(main)
