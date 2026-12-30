"""Re-verify existing paths with the current fact-checking rules, without changing them.

Writes outputs/sea-queries-v2/<scale>/s2_recheck.jsonl: one row per path,
  {"path_id", "ok": bool, "failed_hops": [i, ...]}
A hop fails if, under the current rules (factcheck.Doc + relations keywords, matches inside the
subject's own name excluded, keyword within KW_NEAR characters), the hop's page no longer yields
evidence for its object/value inside the hop's passage. Use it to drop weak paths from a run made
with older rules (e.g. the first pilot run) instead of regenerating paths.

Run: PYTHONPATH=src .venv/bin/python -m sea_v2.recheck_s2 --scale pilot
"""
from __future__ import annotations

import argparse
import json
from collections import Counter

from .factcheck import Doc
from .io import iter_jsonl, read_jsonl, work_dir, write_jsonl
from .names import NameTable
from .s2_paths import object_names


def recheck_hop(h: dict, lang: str, doc: dict, names: NameTable) -> bool:
    if not h.get("pid"):
        return True
    text = doc["text"]
    off = text.find(h["passage"])
    if off < 0:
        return False
    d = Doc(text, lang)
    subj = names.names(h["subject"]) if doc["source"] == "web" else None
    excl = names.names(h["subject"])
    vt = h.get("value_type")
    if vt == "item":
        ev = d.find_item(h["pid"], object_names(names, h["object"]), subject_names=subj, exclude_names=excl)
    elif vt == "date":
        ev = d.find_date(h["pid"], h["value"], h["precision"], subject_names=subj, exclude_names=excl)
    else:
        ev = d.find_quantity(h["pid"], h["value"], subject_names=subj, exclude_names=excl)
    if not ev:
        return False
    # the evidence found under the new rules must lie in the passage given to the generator;
    # if not, look for another occurrence inside the passage only
    if off <= ev["pos"] < off + len(h["passage"]):
        return True
    pd = Doc(h["passage"], lang)
    if vt == "item":
        ev = pd.find_item(h["pid"], object_names(names, h["object"]), subject_names=subj, exclude_names=excl)
    elif vt == "date":
        ev = pd.find_date(h["pid"], h["value"], h["precision"], subject_names=subj, exclude_names=excl)
    else:
        ev = pd.find_quantity(h["pid"], h["value"], subject_names=subj, exclude_names=excl)
    return bool(ev)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", default="pilot")
    args = ap.parse_args(argv)
    d = work_dir(args.scale)
    names = NameTable.load(d / "names.jsonl")
    paths = read_jsonl(d / "paths.jsonl")
    need = {h["doc_id"] for p in paths for h in p["hops"]}
    docs = {r["doc_id"]: r for r in iter_jsonl(d / "corpus.jsonl") if r["doc_id"] in need}
    rows, fails = [], Counter()
    for p in paths:
        bad = [i for i, h in enumerate(p["hops"]) if not recheck_hop(h, p["lang"], docs[h["doc_id"]], names)]
        rows.append({"path_id": p["path_id"], "ok": not bad, "failed_hops": bad})
        if bad:
            fails[(p["lang"], p["tier"], p["op"])] += 1
    write_jsonl(d / "s2_recheck.jsonl", rows)
    n_bad = sum(1 for r in rows if not r["ok"])
    print(f"{n_bad}/{len(rows)} paths fail the current rules")
    print(json.dumps({"/".join(k): v for k, v in sorted(fails.items())}, indent=0))


if __name__ == "__main__":
    main()
