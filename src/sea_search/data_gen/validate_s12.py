"""Validate S1-S2 outputs against SCHEMA.md and print a report.

Run: PYTHONPATH=src .venv/bin/python -m sea_v2.validate_s12 --scale pilot [--sample 25]
Checks: schema of seeds/names/corpus/paths, referential integrity, gold-page language ==
path language, passage is a substring of its page and states the hop's object/value
(re-checked on the passage alone), counts per language x tier x op, has_web share,
ms-vs-id language-detection sanity. Writes outputs/sea-queries-v2/<scale>/s2_validation.json.
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict

from . import langid
from .config import LANGS, NAME_LANGS, OPS, TIERS
from .factcheck import Doc
from .io import read_jsonl, work_dir
from .names import NameTable

SEED_KEYS = {"qid": str, "country": str, "type": str, "popularity": str, "sitelinks": dict, "sitelink_count": int}
CORPUS_KEYS = {"doc_id": str, "url": str, "lang": str, "lang_score": float, "source": str, "text": str,
               "fetched_at": str}
PATH_KEYS = {"path_id": str, "lang": str, "tier": str, "op": str, "country": str, "type": str, "popularity": str,
             "has_web": bool, "entities": list, "hops": list, "xref_doc_ids": dict}
HOP_KEYS = {"subject": str, "doc_id": str, "passage": str}
N_HOPS = {"single": 1, "bridge": 2, "comparison": 2, "chain": 3, "temporal": 3, "years_between": 3}


def _typecheck(row, spec, where, errors):
    for k, t in spec.items():
        if k not in row:
            errors.append(f"{where}: missing {k}")
        elif t is float and isinstance(row[k], (int, float)):
            continue
        elif not isinstance(row[k], t):
            errors.append(f"{where}: {k} is {type(row[k]).__name__}, want {t.__name__}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", default="pilot")
    ap.add_argument("--sample", type=int, default=25)
    args = ap.parse_args(argv)
    d = work_dir(args.scale)
    seeds = read_jsonl(d / "seeds.jsonl")
    names_rows = read_jsonl(d / "names.jsonl")
    corpus = read_jsonl(d / "corpus.jsonl")
    paths = read_jsonl(d / "paths.jsonl")
    names = NameTable.from_rows(names_rows)
    docs = {r["doc_id"]: r for r in corpus}
    errors, warnings = [], []
    rep = {}

    for i, s in enumerate(seeds):
        _typecheck(s, SEED_KEYS, f"seed {i}", errors)
    for r in names_rows:
        if set(r.get("names", {})) != set(NAME_LANGS):
            errors.append(f"names {r.get('qid')}: languages {sorted(r.get('names', {}))}")
        if not isinstance(r.get("native"), list):
            errors.append(f"names {r.get('qid')}: native not a list")
    if len(docs) != len(corpus):
        errors.append(f"corpus: {len(corpus) - len(docs)} duplicate doc_ids")
    for r in corpus:
        _typecheck(r, CORPUS_KEYS, f"corpus {r.get('doc_id')}", errors)
        if r["source"] == "wikipedia" and not r.get("revid"):
            warnings.append(f"corpus {r['doc_id']}: no revid")

    seed_q = {s["qid"] for s in seeds}
    bad_passage, bad_lang, no_value, missing_doc = [], [], [], []
    for p in paths:
        _typecheck(p, PATH_KEYS, p.get("path_id", "?"), errors)
        if p["tier"] not in TIERS or p["op"] not in OPS[p["tier"]]:
            errors.append(f"{p['path_id']}: bad tier/op")
        if len(p["hops"]) != N_HOPS[p["op"]]:
            errors.append(f"{p['path_id']}: {len(p['hops'])} hops for {p['op']}")
        ids = [h["doc_id"] for h in p["hops"]]
        if len(set(ids)) != len(ids):
            errors.append(f"{p['path_id']}: repeated gold document")
        if p["has_web"] != any(h["doc_id"].startswith("web:") for h in p["hops"]):
            errors.append(f"{p['path_id']}: has_web inconsistent")
        if p.get("seed") and p["seed"] not in seed_q:
            errors.append(f"{p['path_id']}: seed not in seeds.jsonl")
        for q in p["entities"]:
            if q not in names:
                errors.append(f"{p['path_id']}: entity {q} missing from names.jsonl")
        for q, xs in p["xref_doc_ids"].items():
            for x in xs:
                if x not in docs:
                    errors.append(f"{p['path_id']}: xref {x} not in corpus")
                elif docs[x]["source"] != "wikipedia" or docs[x].get("wiki_lang") == p["lang"]:
                    errors.append(f"{p['path_id']}: xref {x} is not an other-language Wikipedia page")
        for j, h in enumerate(p["hops"]):
            _typecheck(h, HOP_KEYS, f"{p['path_id']} hop {j}", errors)
            doc = docs.get(h["doc_id"])
            if not doc:
                missing_doc.append(p["path_id"])
                continue
            if doc["lang"] != p["lang"]:
                bad_lang.append((p["path_id"], h["doc_id"], doc["lang"]))
            if h["passage"] not in doc["text"]:
                bad_passage.append((p["path_id"], j))
            if h.get("pid"):
                pd = Doc(h["passage"], p["lang"])
                subj = names.names(h["subject"]) if h["doc_id"].startswith("web:") else None
                excl = names.names(h["subject"])
                if h.get("value_type") == "item":
                    ok = pd.find_item(h["pid"], names.names(h["object"]), subject_names=subj, exclude_names=excl)
                elif h.get("value_type") == "date":
                    ok = pd.find_date(h["pid"], h["value"], h["precision"], subject_names=subj, exclude_names=excl)
                else:
                    ok = pd.find_quantity(h["pid"], h["value"], subject_names=subj, exclude_names=excl)
                if not ok:
                    no_value.append((p["path_id"], j))
                if h.get("evidence") and h["evidence"] not in h["passage"]:
                    errors.append(f"{p['path_id']} hop {j}: evidence not in passage")
    if missing_doc:
        errors.append(f"{len(missing_doc)} hops point to missing corpus docs")
    if bad_lang:
        errors.append(f"{len(bad_lang)} gold pages not in the path language: {bad_lang[:5]}")
    if bad_passage:
        errors.append(f"{len(bad_passage)} passages are not substrings of their page: {bad_passage[:5]}")
    if no_value:
        errors.append(f"{len(no_value)} passages do not state the hop's object/value: {no_value[:5]}")

    # ---- counts
    cnt = Counter((p["lang"], p["tier"], p["op"]) for p in paths)
    cell = Counter((p["lang"], p["tier"]) for p in paths)
    web = Counter((p["lang"], p["tier"]) for p in paths if p["has_web"])
    rep["counts"] = {f"{l}/{t}/{o}": cnt[(l, t, o)] for l in LANGS for t in TIERS for o in OPS[t]}
    rep["cells"] = {f"{l}/{t}": cell[(l, t)] for l in LANGS for t in TIERS}
    rep["has_web"] = {f"{l}/{t}": web[(l, t)] for l in LANGS for t in TIERS}
    rep["has_web_share"] = round(sum(web.values()) / max(1, len(paths)), 3)
    rep["types"] = dict(Counter(p["type"] for p in paths))
    rep["popularity"] = dict(Counter(p["popularity"] for p in paths))
    rep["value_types_last_hop"] = dict(Counter(f"{p['op']}:{p['hops'][-1].get('value_type')}" for p in paths))
    rep["relations"] = dict(Counter(h["relation"] for p in paths for h in p["hops"] if h.get("relation")).most_common(40))

    # ---- language detection sanity (ms vs id)
    lid = defaultdict(Counter)
    for r in corpus:
        key = f"{r['source']}:{r.get('wiki_lang', r['lang'])}"
        lid[key][r["lang"]] += 1
    rep["corpus_detected_lang"] = {k: dict(v) for k, v in sorted(lid.items())}
    psg = defaultdict(Counter)
    for p in paths:
        if p["lang"] in ("ms", "id"):
            for h in p["hops"]:
                psg[p["lang"]][langid.detect(h["passage"])[0]] += 1
    rep["ms_id_passage_detection"] = {k: dict(v) for k, v in psg.items()}

    # ---- spot-check sample
    rng = random.Random(5)
    sample = []
    multi = [p for p in paths if p["tier"] != "T1"]
    for p in rng.sample(multi, min(args.sample, len(multi))):
        h = rng.choice(p["hops"])
        obj = names.best(h["object"], p["lang"]) or names.best(h["object"], "en") if h.get("object") else None
        sample.append({"path_id": p["path_id"], "subject": names.best(h["subject"], p["lang"]) or names.best(h["subject"], "en"),
                       "relation": h.get("relation"), "object": obj, "value": h.get("value"),
                       "doc": h["doc_id"], "evidence": (h.get("evidence") or "")[:300]})
    rep["spot_check_sample"] = sample
    rep["errors"] = errors[:200]
    rep["n_errors"] = len(errors)
    rep["n_warnings"] = len(warnings)
    rep["totals"] = {"seeds": len(seeds), "names": len(names_rows), "corpus": len(corpus), "paths": len(paths)}
    (d / "s2_validation.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1))

    print(f"seeds {len(seeds)}  names {len(names_rows)}  corpus {len(corpus)}  paths {len(paths)}")
    print(f"errors {len(errors)}  warnings {len(warnings)}")
    for e in errors[:20]:
        print("  ERR", e)
    print("\nlang  " + "  ".join(f"{t}:{o}" for t in TIERS for o in OPS[t]) + "   web(T1/T2/T3)")
    for l in LANGS:
        print(f"{l:4s}  " + "  ".join(f"{cnt[(l, t, o)]:>{len(t) + len(o) + 1}d}" for t in TIERS for o in OPS[t])
              + "   " + "/".join(str(web[(l, t)]) for t in TIERS))
    print(f"\nhas_web share: {rep['has_web_share']}")
    print("corpus detected lang:", json.dumps(rep["corpus_detected_lang"], ensure_ascii=False))
    print("ms/id passage detection:", rep["ms_id_passage_detection"])
    print("\nspot check:")
    for s in sample:
        print(f"  {s['path_id']}: {s['subject']} --{s['relation']}--> {s['object'] or s['value']}\n      {s['evidence'][:200]}")


if __name__ == "__main__":
    main()
