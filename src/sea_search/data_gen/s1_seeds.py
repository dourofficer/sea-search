"""S1: seeds and name table from Wikidata.

A seed is a Wikidata entity with a Wikipedia page in the language of its country
(TH->th, ID->id, VN->vi, MY/BN->ms, PH->fil/tl), of one of six types, sampled evenly over
types and popularity buckets (by sitelink count). The name table holds every label, alias,
Wikipedia title and native-name value of each entity in th/id/vi/ms/fil/en/zh.

Run: PYTHONPATH=src .venv/bin/python -m sea_v2.s1_seeds --scale pilot|full
Outputs: outputs/sea-queries-v2/<scale>/seeds.jsonl, names.jsonl (seeds only; S2 adds path entities).
"""
from __future__ import annotations

import argparse
import logging
import random
import time
from collections import Counter, defaultdict

from . import wm
from .config import COUNTRIES, FROM_WIKI_CODE, LANG_COUNTRIES, LANGS, NAME_LANGS, TYPES, WD_LABEL_LANGS, WIKI_CODE, scale_cfg
from .io import write_jsonl, work_dir
from .relations import ALL_PIDS, NATIVE_NAME_PIDS

log = logging.getLogger("sea_v2.s1")

# popularity by number of Wikipedia sitelinks (absolute, same meaning in every language)
POP_BUCKETS = {"head": (30, 100000), "torso": (8, 29), "tail": (1, 7)}

# How an entity belongs to a country, and which classes (P31, optionally one P279 step) define a type.
TYPE_SPEC = {
    "person": {"link": "wdt:P27", "sub": False, "groups": [["Q5"]]},
    "place": {"link": "wdt:P17", "sub": True, "groups": [
        # settlements / administrative units (very large classes: queried on their own)
        ["Q515", "Q3957", "Q1549591", "Q5119"],
        ["Q486972", "Q56061"],
        # nature and landmarks
        ["Q8502", "Q4022", "Q23442", "Q23397", "Q46169", "Q473972", "Q40080", "Q34038", "Q8072", "Q39594", "Q35509"],
        ["Q41176", "Q44539", "Q5393308", "Q842402", "Q32815", "Q16970", "Q33506", "Q16560", "Q57821", "Q1248784",
         "Q483110", "Q12280", "Q55488", "Q22698", "Q570116", "Q2319498", "Q4989906", "Q839954"],
    ]},
    "work": {"link": "wdt:P495|wdt:P17", "sub": True, "groups": [
        ["Q11424", "Q5398426", "Q15416", "Q1259759", "Q24862", "Q202866", "Q23739", "Q1555508"],
        ["Q7366", "Q134556", "Q482994", "Q208569", "Q2188189", "Q105543609"],
        ["Q7725634", "Q8261", "Q571", "Q1004", "Q3305213", "Q7889", "Q4502142", "Q860861", "Q179700", "Q11032", "Q41298"],
    ]},
    "organisation": {"link": "wdt:P17|wdt:P495", "sub": True, "groups": [
        ["Q4830453", "Q783794", "Q891723", "Q22687", "Q46970", "Q18127", "Q2085381", "Q1616075", "Q15265344"],
        ["Q3918", "Q875538", "Q902104", "Q38723", "Q3914", "Q2385804", "Q16917", "Q1664720"],
        ["Q7278", "Q327333", "Q2659904", "Q79913", "Q163740", "Q7210356", "Q176799", "Q15911314"],
        ["Q476028", "Q4438121", "Q215380"],
    ]},
    "event": {"link": "wdt:P17", "sub": True, "groups": [
        ["Q178561", "Q198", "Q645883", "Q124734", "Q180684", "Q350604", "Q45382", "Q273120", "Q175331", "Q3199915", "Q2223653"],
        ["Q40231", "Q1076105", "Q858439"],
        ["Q8065", "Q7944", "Q8068", "Q3839081", "Q744913", "Q8092"],
        ["Q16510064", "Q27020041", "Q1079023", "Q18608583", "Q500834", "Q13406554", "Q167170", "Q625994", "Q868557",
         "Q2627975"],
    ]},
    "culture": {"link": "wdt:P495|wdt:P17|wdt:P2341", "sub": True, "groups": [
        ["Q746549", "Q2095", "Q1778821", "Q40050"],
        ["Q11639", "Q34379", "Q11417", "Q31629", "Q11635", "Q1792379", "Q188451"],
        ["Q41710", "Q34770", "Q2239243", "Q4271324", "Q178885", "Q11460", "Q3172759", "Q1445650", "Q132241"],
    ]},
}
# an entity found under several types keeps the first in this order
TYPE_PRIORITY = ["person", "work", "organisation", "event", "culture", "place"]


def _seed_query(link, country_q, classes, sub, wiki, lo, hi, limit, order):
    cl = " ".join("wd:" + c for c in classes)
    p31 = "wdt:P31/wdt:P279?" if sub else "wdt:P31"
    o = 'ORDER BY MD5(CONCAT(STR(?item), "sea-v2-seeds"))' if order else ""
    return f"""SELECT DISTINCT ?item ?title ?sl WHERE {{
  ?item {link} wd:{country_q} .
  ?item {p31} ?cls . VALUES ?cls {{ {cl} }}
  ?item wikibase:sitelinks ?sl . FILTER(?sl >= {lo} && ?sl <= {hi})
  ?art schema:about ?item ; schema:isPartOf <https://{wiki}.wikipedia.org/> ; schema:name ?title .
}} {o} LIMIT {limit}"""


def candidates(country: str, typ: str, lang: str, bucket: str, limit: int) -> list[dict]:
    """Candidate seeds for one (country, type, popularity bucket); random order when WDQS allows it."""
    spec = TYPE_SPEC[typ]
    lo, hi = POP_BUCKETS[bucket]
    wiki = WIKI_CODE[lang]
    out = {}
    per_group = max(50, limit // len(spec["groups"]) + 1)
    for classes in spec["groups"]:
        rows = None
        for order in (True, False):
            q = _seed_query(spec["link"], COUNTRIES[country], classes, spec["sub"], wiki, lo, hi, per_group, order)
            try:
                rows = wm.sparql(q, endpoint="qlever")
                break
            except (wm.QueryTooHeavy, RuntimeError):
                log.warning("query too heavy (%s %s %s order=%s), retrying %s", country, typ, bucket, order,
                            "without ORDER BY" if order else "-> skipped")
        for r in rows or []:
            q = wm.qid_of(r["item"])
            if q and q not in out:
                out[q] = {"qid": q, "country": country, "type": typ, "lang": lang, "title": r["title"],
                          "sitelink_count": int(r["sl"]), "bucket": bucket}
    return list(out.values())


def native_names(rec: dict) -> list[str]:
    out = []
    for pid in NATIVE_NAME_PIDS:
        for c in rec.get("claims", {}).get(pid, []):
            if c.get("rank") == "deprecated" or c.get("t") not in ("mono", "string"):
                continue
            if c["v"] and c["v"] not in out:
                out.append(c["v"])
    return out


def name_row(rec: dict) -> dict:
    """names.jsonl row from a compact entity record (see wm.fetch_entities)."""
    names = {}
    mono = defaultdict(list)  # monolingual native-name values by pipeline language
    wd2pipe = {}
    for pl, codes in WD_LABEL_LANGS.items():
        for c in codes:
            wd2pipe[c] = pl
    for pid in NATIVE_NAME_PIDS:
        for c in rec.get("claims", {}).get(pid, []):
            if c.get("t") == "mono" and c.get("rank") != "deprecated" and c.get("lang") in wd2pipe:
                mono[wd2pipe[c["lang"]]].append(c["v"])
    for pl in NAME_LANGS:
        lst = []
        for code in WD_LABEL_LANGS[pl]:
            lab = rec.get("labels", {}).get(code)
            if lab and lab not in lst:
                lst.append(lab)
        title = rec.get("sitelinks", {}).get(WIKI_CODE[pl])
        if title and title not in lst:
            lst.append(title)
        for code in WD_LABEL_LANGS[pl]:
            for a in rec.get("aliases", {}).get(code, []):
                if a not in lst:
                    lst.append(a)
        for v in mono.get(pl, []):
            if v not in lst:
                lst.append(v)
        names[pl] = lst
    return {"qid": rec["qid"], "names": names, "native": native_names(rec)}


def pipe_sitelinks(rec: dict) -> dict:
    return {FROM_WIKI_CODE[w]: t for w, t in rec.get("sitelinks", {}).items() if w in FROM_WIKI_CODE}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scale", choices=["pilot", "full"], required=True)
    ap.add_argument("--seed", type=int, default=13)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    cfg = scale_cfg(args.scale)
    out_dir = work_dir(args.scale)
    rng = random.Random(args.seed)
    t0 = time.time()

    per_type = cfg["seeds_per_lang_type"]
    per_bucket = -(-per_type // 3)
    limit = cfg["sparql_limit_per_query"]

    # 1. candidates per (lang, type, bucket)
    pools: dict[tuple, list[dict]] = {}
    for lang in LANGS:
        for typ in TYPES:
            for bucket in POP_BUCKETS:
                cands = []
                for country in LANG_COUNTRIES[lang]:
                    cands += candidates(country, typ, lang, bucket, limit)
                pools[(lang, typ, bucket)] = cands
                log.info("candidates %s %-12s %-5s %5d", lang, typ, bucket, len(cands))

    # 2. resolve type clashes (an entity keeps its highest-priority type)
    types_of = defaultdict(set)
    for (lang, typ, bucket), cands in pools.items():
        for c in cands:
            types_of[(lang, c["qid"])].add(typ)
    for key in list(pools):
        lang, typ, bucket = key
        pools[key] = [c for c in pools[key]
                      if min(types_of[(lang, c["qid"])], key=TYPE_PRIORITY.index) == typ]

    # 3. sample evenly over buckets; a short bucket is topped up from the others
    chosen = []
    used = set()
    for lang in LANGS:
        for typ in TYPES:
            picked = []
            spare = []
            for bucket in POP_BUCKETS:
                cands = [c for c in pools[(lang, typ, bucket)] if c["qid"] not in used]
                rng.shuffle(cands)
                picked += cands[:per_bucket]
                spare += cands[per_bucket:]
            rng.shuffle(spare)
            while len(picked) < per_type and spare:
                picked.append(spare.pop())
            for c in picked[:per_type]:
                used.add(c["qid"])
                chosen.append(c)

    # 4. entity data (labels, aliases, sitelinks, statements) for the seeds
    recs = wm.fetch_entities([c["qid"] for c in chosen], ALL_PIDS)
    seeds, names = [], []
    for c in chosen:
        rec = recs.get(c["qid"])
        if not rec:
            continue
        sl = pipe_sitelinks(rec)
        if c["lang"] not in sl:  # sitelink vanished between queries
            continue
        seeds.append({"qid": c["qid"], "country": c["country"], "type": c["type"], "popularity": c["bucket"],
                      "lang": c["lang"], "sitelinks": sl, "sitelink_count": rec.get("sitelink_count") or c["sitelink_count"]})
        names.append(name_row(rec))
    write_jsonl(out_dir / "seeds.jsonl", seeds)
    write_jsonl(out_dir / "names.jsonl", names)

    cnt = Counter((s["lang"], s["type"], s["popularity"]) for s in seeds)
    log.info("wrote %d seeds, %d name rows in %.0fs", len(seeds), len(names), time.time() - t0)
    for lang in LANGS:
        log.info("  %s: %s", lang, "  ".join(
            f"{t}={'/'.join(str(cnt[(lang, t, b)]) for b in POP_BUCKETS)}" for t in TYPES))


if __name__ == "__main__":
    main()
