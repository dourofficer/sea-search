"""S2: pages and paths.

1. Expand the seeds along Wikidata relations (only statements with exactly one value and no end
   date, counted on the data) to linked entities (2 levels for T3 chains).
2. Fetch the live Wikipedia pages of seeds and linked entities in the path language; detect the
   language of each page with GlotLID; keep pages detected as the path language.
3. Verify every candidate fact on the subject's page (factcheck.Doc): a fact is usable only if the
   page states the object/value (name table + relation keywords, or date/number formats).
4. Scan FineWeb-2 for pages naming the entities; re-fetch them live, keep a page only if the live
   text still matches the crawl and is in the path language; verify facts on it (the subject must
   also be named next to the evidence).
5. Enumerate T1/T2/T3 paths (pathbuild), select a balanced set per language x tier, fetch the
   other-language Wikipedia pages of path entities (xref, for the S4 uniqueness check), write
   corpus.jsonl, paths.jsonl, names.jsonl and s2_stats.json.

Run: PYTHONPATH=src .venv/bin/python -m sea_v2.s2_paths --scale pilot|full [--no-fineweb]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import random
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import fineweb, langid, wm
from .config import COUNTRIES, LANG_COUNTRIES, LANGS, NAME_LANGS, TIERS, WIKI_CODE, scale_cfg
from .factcheck import Doc, wd_amount, wd_date
from .io import read_jsonl, work_dir, write_jsonl
from .names import NameTable, find_spans, norm
from .pathbuild import Fact, dedupe, enumerate_paths, select
from .relations import ALL_PIDS, REL, STRUCT_PIDS, UNITS
from .s1_seeds import name_row

log = logging.getLogger("sea_v2.s2")

COUNTRY_QIDS = set(COUNTRIES.values()) | {"Q334", "Q836", "Q424", "Q819", "Q574"}  # + SG, MM, KH, LA, TL
COUNTRY_CODE = {q: c for c, q in COUNTRIES.items()}
# Wikipedia and its mirrors are not "web" pages (FineWeb-2 contains tl/ms/th.wikipedia.org rows)
WIKI_HOST = re.compile(r"(^|\.)(wikipedia\.org|wikiwand\.com|wikizero\.com|wiki2\.org|wikiwix\.com|wikimili\.com)$")


def wiki_host(url: str) -> bool:
    from urllib.parse import urlsplit
    return bool(WIKI_HOST.search((urlsplit(url or "").hostname or "").lower()))
COUNTRY_PIDS = ("P27", "P17", "P495")
MIN_PAGE_CHARS = 300
MIN_T1_CHARS = 800
PASSAGE_SIDE = 600


# ------------------------------------------------------------------ facts on Wikidata

def fact_specs(rec: dict) -> list[dict]:
    """Usable statements of an entity: exactly one non-deprecated value, no end date."""
    out = []
    claims = rec.get("claims", {})
    for pid, meta in REL.items():
        cs = [c for c in claims.get(pid, []) if c.get("rank") != "deprecated"]
        if len(cs) != 1:
            continue
        c = cs[0]
        if c.get("end") or c.get("t") in (None, "somevalue") or c.get("v") is None:
            continue
        kind = meta["kind"]
        if kind == "item":
            if c["t"] != "item" or c["v"] == rec["qid"] or c["v"] in COUNTRY_QIDS:
                continue
            out.append({"pid": pid, "kind": "item", "object": c["v"], "value": None, "precision": None, "unit": None})
        elif kind == "date":
            if c["t"] != "time":
                continue
            d = wd_date(c["v"], c.get("prec"))
            if d:
                out.append({"pid": pid, "kind": "date", "object": None, "value": d[0], "precision": d[1], "unit": None})
        else:
            if c["t"] != "quantity":
                continue
            a = wd_amount(c["v"])
            u = c.get("unit")
            if a is None or (u not in (None, "Q199") and u not in UNITS):
                continue
            out.append({"pid": pid, "kind": "quantity", "object": None, "value": a, "precision": None,
                        "unit": None if u in (None, "Q199") else UNITS[u]})
    return out


def p31(rec: dict) -> list[str]:
    return sorted(c["v"] for c in rec.get("claims", {}).get("P31", []) if c.get("t") == "item"
                  and c.get("rank") != "deprecated")


def countries_of(rec: dict) -> list[str]:
    """Country codes (TH ID VN MY BN PH) of an entity: citizenship, country, country of origin."""
    out = []
    for pid in COUNTRY_PIDS:
        for c in rec.get("claims", {}).get(pid, []):
            code = COUNTRY_CODE.get(c.get("v")) if c.get("t") == "item" and c.get("rank") != "deprecated" else None
            if code and code not in out:
                out.append(code)
    return out


def comparison_classes(ctx: "Ctx", lg: str, seeds_l: dict) -> tuple[dict, dict]:
    """{qid: class key} for entities of language lg that may be compared, and {qid: occupations} for
    persons. Two entities are compared only if they share the key = country (of the cell) + entity type
    + first P31 class. Non-seeds get the type of the seeds sharing their P31 class and must have a
    country of the cell (citizenship, country or country of origin)."""
    cls_type = defaultdict(Counter)
    for q, s in seeds_l.items():
        if q in ctx.E and p31(ctx.E[q]):
            cls_type[p31(ctx.E[q])[0]][s["type"]] += 1
    out = {}
    for q in ctx.facts[lg]:
        rec = ctx.E.get(q)
        if not rec or not p31(rec):
            continue
        c31 = p31(rec)[0]
        if q in seeds_l:
            country, typ = seeds_l[q]["country"], seeds_l[q]["type"]
        else:
            country = next((c for c in LANG_COUNTRIES[lg] if c in countries_of(rec)), None)
            typ = cls_type[c31].most_common(1)[0][0] if cls_type.get(c31) else "?"
        if country:
            out[q] = f"{country}:{typ}:{c31}"
    persons = sorted(q for q, k in out.items() if "Q5" in p31(ctx.E[q])
                     and any(f.kind in ("date", "quantity") for f in ctx.facts[lg][q]))
    occ = wm.fetch_item_values(persons, "P106") if persons else {}
    return out, {q: frozenset(v) for q, v in occ.items()}


class PageNames:
    """Does a page name an entity? (any name of the name table that object_names keeps; whole page)."""

    def __init__(self, ctx: "Ctx", names: NameTable):
        self.ctx, self.names = ctx, names
        self.ntext: dict[str, str] = {}
        self.memo: dict[tuple, bool] = {}

    def __call__(self, doc_id: str, qid: str) -> bool:
        k = (doc_id, qid)
        if k not in self.memo:
            if doc_id not in self.ntext:
                self.ntext[doc_id] = norm(self.ctx.docs[doc_id]["text"])
            t = self.ntext[doc_id]
            self.memo[k] = any(find_spans(t, n) for n in object_names(self.names, qid))
        return self.memo[k]


def set_loo_risk(cands: dict, named: PageNames):
    """Leave-one-out pre-filter: risk = number of hop pairs (i < j) where page j names the subject of
    hop i, so page j alone may answer (e.g. a person's page listing the work the question names).
    bridge/chain: all pairs; years_between: (0, 1) only (hop 2 is an independent entity).
    bridge/chain with an entity answer also count each earlier page that already names the answer
    (the mirror case: the later pages are then not needed)."""
    for (tier, op), lst in cands.items():
        if op not in ("bridge", "chain", "years_between"):
            continue
        for c in lst:
            fs = c.facts
            pairs = [(0, 1)] if op == "years_between" else [(i, j) for j in range(1, len(fs)) for i in range(j)]
            c.risk = sum(named(fs[j].doc_id, fs[i].subject) for i, j in pairs)
            if op != "years_between" and fs[-1].kind == "item":
                c.risk += sum(named(f.doc_id, fs[-1].object) for f in fs[:-1])


def drop_year_named(cands: dict, names: NameTable, lang: str) -> dict:
    """Drop date comparisons whose named compared entity carries the compared year in its name
    ("Which came first, the 2013 King's Cup or the 2015 ... Cup?" is answered by the names). For
    years_between only C (hop 2) is named. Returns the number dropped per op."""
    memo, dropped = {}, Counter()

    def year_named(q, y):
        if (q, y) not in memo:
            ys = [str(y)] + ([str(y + 543)] if lang == "th" else [])
            memo[(q, y)] = any(re.search(r"(?<!\d)%s(?!\d)" % v, n) for n in names.names(q) for v in ys)
        return memo[(q, y)]

    for (tier, op), lst in list(cands.items()):
        if op not in ("comparison", "temporal", "years_between"):
            continue
        keep = []
        for c in lst:
            named = c.facts if op != "years_between" else c.facts[2:]
            if any(f.kind == "date" and year_named(f.subject, int(str(f.value)[:4])) for f in named):
                dropped[op] += 1
            else:
                keep.append(c)
        cands[(tier, op)] = keep
    return dict(dropped)


def supply_stats(cands: dict, tier: str, n: int) -> dict:
    """Per op: deduplicated candidates by penalty level and has_web (what selection can draw on)."""
    out = {}
    for op, lst in dedupe(cands, tier).items():
        by = Counter(f"p{c.penalty}" + ("w" if c.has_web else "") for c in lst)
        out[op] = {"n": len(lst), "web": sum(c.has_web for c in lst),
                   "penalty0": sum(c.penalty == 0 for c in lst), "by_level": dict(sorted(by.items()))}
    out["_target"] = n
    return out


# ------------------------------------------------------------------ helpers

def wiki_doc_id(lang: str, pageid) -> str:
    return f"wiki:{lang}:{pageid}"


def web_doc_id(url: str) -> str:
    return "web:" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def passage_around(text: str, start: int, end: int, side: int = PASSAGE_SIDE) -> str:
    lo = max(0, start - side)
    hi = min(len(text), end + side)
    nl = text.rfind("\n", 0, lo + 1)
    if nl >= 0 and start - nl < side * 1.6:
        lo = nl + 1
    nl = text.find("\n", hi)
    if nl >= 0 and nl - end < side * 1.6:
        hi = nl
    return text[lo:hi].strip()


def lead_passage(text: str, limit: int = 1500) -> str:
    if len(text) <= limit:
        return text.strip()
    cut = text.rfind("\n", 0, limit)
    if cut < limit // 2:
        cut = limit
    return text[:cut].strip()


class Ctx:
    """Everything S2 accumulates."""

    def __init__(self, scale: str, cfg: dict, rng: random.Random):
        self.scale, self.cfg, self.rng = scale, cfg, rng
        self.E: dict[str, dict] = {}            # entity records
        self.specs: dict[str, list] = {}         # qid -> usable fact specs
        self.pages: dict[tuple, dict] = {}       # (lang, qid) -> page record (path language)
        self.docs: dict[str, dict] = {}          # doc_id -> corpus row
        self.facts: dict[str, dict] = {lg: defaultdict(list) for lg in LANGS}   # lang -> qid -> [Fact]
        self.single: dict[str, dict] = {lg: defaultdict(list) for lg in LANGS}  # lang -> qid -> [doc_id]
        self.stats = {"pages": Counter(), "langid_mismatch": Counter(), "langid_mismatch_examples": defaultdict(list),
                      "facts_checked": Counter(), "facts_verified": Counter(), "web": {}, "fineweb": {}}

    def names(self) -> NameTable:
        return NameTable({q: name_row(r) for q, r in self.E.items()})


# ------------------------------------------------------------------ steps

def expand_entities(ctx: Ctx, seeds: list[dict]):
    cfg = ctx.cfg
    ctx.E.update(wm.fetch_entities([s["qid"] for s in seeds], ALL_PIDS))
    for q, r in ctx.E.items():
        ctx.specs[q] = fact_specs(r)
    # level 1: objects of the seeds' item facts
    l1 = {}
    for s in seeds:
        objs = [sp["object"] for sp in ctx.specs.get(s["qid"], []) if sp["kind"] == "item"]
        for o in objs[: cfg["max_linked_per_seed"]]:
            l1.setdefault(o, set()).add(s["lang"])
    log.info("level-1 entities: %d", len(l1))
    ctx.E.update(wm.fetch_entities(list(l1), ALL_PIDS))
    for q in l1:
        if q in ctx.E:
            ctx.specs[q] = fact_specs(ctx.E[q])
    # level 2: objects of level-1 item facts, only from level-1 entities with a page in a path language
    l2 = {}
    for q, langs in l1.items():
        rec = ctx.E.get(q)
        if not rec:
            continue
        if not any(WIKI_CODE[lg] in rec.get("sitelinks", {}) for lg in langs):
            continue
        objs = [sp["object"] for sp in ctx.specs.get(q, []) if sp["kind"] == "item"]
        for o in objs[: cfg["max_linked_per_entity"]]:
            l2.setdefault(o, set()).update(langs)
    log.info("level-2 entities: %d (%d new)", len(l2), sum(1 for o in l2 if o not in ctx.E))
    ctx.E.update(wm.fetch_entities([o for o in l2 if o not in ctx.E], ALL_PIDS))
    for q in l2:
        if q in ctx.E and q not in ctx.specs:
            ctx.specs[q] = fact_specs(ctx.E[q])
    # level 3: only names are needed (objects of the last chain hop)
    l3 = set()
    for q, langs in l2.items():
        rec = ctx.E.get(q)
        if not rec or not any(WIKI_CODE[lg] in rec.get("sitelinks", {}) for lg in langs):
            continue
        for sp in ctx.specs.get(q, []):
            if sp["kind"] == "item" and sp["object"] not in ctx.E:
                l3.add(sp["object"])
    log.info("level-3 entities (names only): %d", len(l3))
    ctx.E.update(wm.fetch_entities(list(l3), STRUCT_PIDS))
    return l1, l2


def fetch_lang_pages(ctx: Ctx, wanted: dict[str, set]):
    """Fetch path-language Wikipedia pages: wanted = {lang: {qid}}."""
    jobs = []
    for lg, qs in wanted.items():
        for q in qs:
            title = ctx.E.get(q, {}).get("sitelinks", {}).get(WIKI_CODE[lg])
            if title and (lg, q) not in ctx.pages:
                jobs.append((lg, q, title))
    jobs = _interleave(jobs, key=lambda j: j[0])
    log.info("fetching %d Wikipedia pages in the path languages", len(jobs))

    def work(job):
        lg, q, title = job
        return job, wm.fetch_wiki_page(WIKI_CODE[lg], title)

    done = 0
    with ThreadPoolExecutor(15) as ex:
        for (lg, q, title), page in ex.map(work, jobs):
            done += 1
            if done % 500 == 0:
                log.info("  pages %d/%d", done, len(jobs))
            if not page or not page.get("text"):
                ctx.stats["pages"][f"{lg}:missing"] += 1
                continue
            det, score = langid.detect(page["text"])
            page = {**page, "qid": q, "det_lang": det, "det_score": score}
            ctx.pages[(lg, q)] = page
            ctx.stats["pages"][f"{lg}:fetched"] += 1
            if det != lg:
                ctx.stats["langid_mismatch"][f"{lg}->{det}"] += 1
                ex_list = ctx.stats["langid_mismatch_examples"][lg]
                if len(ex_list) < 5:
                    ex_list.append({"title": page["title"], "detected": det, "score": score})


def _interleave(jobs, key):
    """Round-robin over wiki hosts so that the per-host limits run in parallel."""
    groups = defaultdict(list)
    for j in jobs:
        groups[key(j)].append(j)
    out = []
    lists = list(groups.values())
    for i in range(max((len(l) for l in lists), default=0)):
        for l in lists:
            if i < len(l):
                out.append(l[i])
    return out


def page_ok(ctx: Ctx, lg: str, q: str, min_chars=MIN_PAGE_CHARS) -> bool:
    p = ctx.pages.get((lg, q))
    return bool(p and p["det_lang"] == lg and len(p["text"]) >= min_chars)


def add_wiki_doc(ctx: Ctx, lg: str, page: dict, role: str) -> str:
    did = wiki_doc_id(lg, page["pageid"])
    if did not in ctx.docs:
        ctx.docs[did] = {"doc_id": did, "url": page["url"], "title": page["title"], "lang": page["det_lang"],
                         "lang_score": page["det_score"], "source": "wikipedia", "qid": page.get("qid"),
                         "text": page["text"], "fetched_at": page["fetched_at"], "revid": page.get("revid"),
                         "wiki_lang": lg, "role": role}
    elif role == "path":
        ctx.docs[did]["role"] = "path"
    return did


def object_names(names: NameTable, q: str) -> list[str]:
    """Names used to find an object on a page: every label, plus aliases that are not short
    single words (aliases like "Đảng" for the Communist Party of Vietnam match too much)."""
    out = []
    row = names.rows.get(q)
    if not row:
        return out
    for lg, lst in row["names"].items():
        for i, n in enumerate(lst):
            k = norm(n)
            if not k or n in out:
                continue
            if i == 0 or (" " in k and len(k) >= 5) or len(k.replace(" ", "")) >= 6:
                out.append(n)
    for n in row.get("native", []):
        k = norm(n)
        if k and n not in out and len(k.replace(" ", "")) >= 4:
            out.append(n)
    return out


def related_names(ctx: Ctx, names: NameTable, subject: str) -> list[str]:
    """Names of entities the subject links to in Wikidata (other owners of a date/number in a sentence)."""
    own = {norm(n) for n in names.names(subject)}
    objs = {c["v"] for cs in ctx.E.get(subject, {}).get("claims", {}).values() for c in cs
            if c.get("t") == "item" and c.get("v") != subject}
    return [n for o in sorted(objs) for n in object_names(names, o) if norm(n) not in own]


def verify_on_doc(ctx: Ctx, names: NameTable, doc: Doc, subject: str, doc_id: str, source: str,
                  subject_names=None) -> list[Fact]:
    out = []
    other = None
    for sp in ctx.specs.get(subject, []):
        pid, kind = sp["pid"], sp["kind"]
        ctx.stats["facts_checked"][f"{source}:{pid}"] += 1
        if kind == "item":
            onames = object_names(names, sp["object"])
            if not onames:
                continue
            ev = doc.find_item(pid, onames, subject_names=subject_names, exclude_names=names.names(subject))
        elif kind == "date":
            other = related_names(ctx, names, subject) if other is None else other
            ev = doc.find_date(pid, sp["value"], sp["precision"], subject_names=subject_names,
                               exclude_names=names.names(subject), other_names=other)
        else:
            other = related_names(ctx, names, subject) if other is None else other
            ev = doc.find_quantity(pid, sp["value"], subject_names=subject_names, exclude_names=names.names(subject),
                                   other_names=other)
        if not ev:
            continue
        ctx.stats["facts_verified"][f"{source}:{pid}"] += 1
        out.append(Fact(subject, pid, kind, sp["object"], sp["value"], sp["precision"], sp["unit"], doc_id, source,
                        ev["start"], ev["end"], ev["matched"]))
    return out


def verify_wiki(ctx: Ctx, names: NameTable, subjects: dict[str, set]):
    n = 0
    for lg, qs in subjects.items():
        for q in qs:
            if not page_ok(ctx, lg, q):
                continue
            page = ctx.pages[(lg, q)]
            did = wiki_doc_id(lg, page["pageid"])
            doc = Doc(page["text"], lg)
            fs = verify_on_doc(ctx, names, doc, q, did, "wikipedia")
            ctx.facts[lg][q] += fs
            n += len(fs)
    log.info("verified %d facts on Wikipedia pages", n)


def web_step(ctx: Ctx, names: NameTable, lg: str, seeds_l: set, subjects: set):
    """FineWeb-2 scan + live re-fetch for one language. Degrades to no web pages on failure."""
    cfg = ctx.cfg
    st = {"status": "ok"}
    ctx.stats["fineweb"][lg] = st
    ent_names = {}
    for q in subjects:
        ns = names.names(q, lg) + names.names(q, "en") + names.native(q)
        if ns:
            ent_names[q] = list(dict.fromkeys(ns))
    try:
        hits, scan_stats = fineweb.scan(lg, ent_names, cfg["fineweb_rows_per_lang"],
                                        cfg["fineweb_max_hits_per_entity"], seed=17)
        st.update(scan_stats)
    except Exception as e:  # dataset unreachable, auth, parquet errors ...
        log.error("FineWeb-2 scan failed for %s: %s: %s -- continuing without web pages", lg, type(e).__name__, e)
        st.update({"status": "unavailable", "error": f"{type(e).__name__}: {e}"})
        return
    # candidate rows: verify facts on the crawl text first (cheap), then re-fetch the best ones live
    cands = []
    st["wikipedia_rows_skipped"] = 0
    for q, rows in hits.items():
        snames = names.names(q)
        for row in rows:
            if wiki_host(row["url"]):
                st["wikipedia_rows_skipped"] += 1
                continue
            doc = Doc(row["text"], lg)
            fs = verify_on_doc(ctx, names, doc, q, "crawl", "crawl", subject_names=snames)
            about = q in seeds_l and row["count"] >= 2 and len(row["text"]) >= 500
            # facts a path can use from a web page (always its last hop): literal facts, and item facts
            # of non-seeds (bridge/chain ends); a seed's item fact on a web page is only a first hop
            useful = sum(1 for f in fs if f.kind != "item" or q not in seeds_l)
            if fs or about:
                cands.append((len(fs), about, q, row, useful))
    st["crawl_candidates"] = len(cands)
    st["crawl_candidates_useful"] = sum(1 for c in cands if c[4])
    cands.sort(key=lambda c: (-c[4], -c[0], -int(c[1])))
    # one live fetch per URL; at most 40% of the budget on T1-only pages
    budget = cfg["web_fetch_budget_per_lang"]
    picked, seen_urls, t1_only = [], set(), 0
    for c in cands:
        if len(picked) >= budget:
            break
        if c[3]["url"] in seen_urls:
            continue
        if c[0] == 0:
            if t1_only >= 0.4 * budget:
                continue
            t1_only += 1
        seen_urls.add(c[3]["url"])
        picked.append(c)
    st["live_fetches"] = len(picked)
    outcome = Counter()

    def work(c):
        return c, fineweb.fetch_live(c[3]["url"])

    with ThreadPoolExecutor(24) as ex:  # politeness is per host (robots.txt, 1 request/s)
        results = list(ex.map(work, picked))
    for (nf, about, q, row, _), live in results:
        if live.get("error") or live.get("status") != 200 or not live.get("text"):
            outcome["dead_or_error"] += 1
            continue
        score = fineweb.containment(row["text"], live["text"])
        if score < fineweb.LIVE_MATCH_MIN:
            outcome["changed"] += 1
            continue
        det, dscore = langid.detect(live["text"])
        if det != lg:
            outcome[f"lang_{det}"] += 1
            continue
        url = live.get("final_url") or row["url"]
        if wiki_host(url):
            outcome["wikipedia"] += 1
            continue
        did = web_doc_id(url)
        doc = Doc(live["text"], lg)
        snames = names.names(q)
        fs = verify_on_doc(ctx, names, doc, q, did, "web", subject_names=snames)
        is_about = False
        if about:
            # a T1 web page must be about the entity: named in the title, or >= 3 times with
            # the first mention near the top
            spans = [s for n in snames for s in find_spans(doc.ntext, n)]
            tnorm = norm(live.get("title") or "")
            in_title = any(find_spans(tnorm, n) for n in snames)
            is_about = bool(spans) and (in_title or (len(spans) >= 3 and min(s[0] for s in spans) < 1000))
        if not fs and not is_about:
            outcome["no_fact_on_live"] += 1
            continue
        outcome["kept"] += 1
        if did not in ctx.docs:
            ctx.docs[did] = {"doc_id": did, "url": url, "title": live.get("title"), "lang": det, "lang_score": dscore,
                             "source": "web", "qid": None, "text": live["text"], "fetched_at": live["fetched_at"],
                             "revid": None, "role": "candidate",
                             "crawl": {"fineweb_id": row["fineweb_id"], "url": row["url"], "dump": row["dump"],
                                       "date": row["date"], "match": round(score, 3)}}
        ctx.facts[lg][q] += fs
        if is_about:
            ctx.single[lg][q].append(did)
    st["live_outcome"] = dict(outcome)
    log.info("web %s: %s", lg, st)


# ------------------------------------------------------------------ path rows

def hop_row(ctx: Ctx, f: Fact) -> dict:
    d = ctx.docs[f.doc_id]
    text = d["text"]
    if f.pid is None:
        if d["source"] == "wikipedia":
            passage, evidence = lead_passage(text), None
        else:
            # web T1: around the first mention of the subject
            doc = Doc(text, d["lang"])
            spans = sorted(s for n in NameTable({f.subject: name_row(ctx.E[f.subject])}).names(f.subject)
                           for s in find_spans(doc.ntext, n))
            if spans:
                a, b = doc.orig_span(*spans[0])
                passage = passage_around(text, a, b, side=900)
            else:
                passage = lead_passage(text)
            evidence = None
    else:
        passage = passage_around(text, f.ev_start, f.ev_end)
        evidence = text[f.ev_start:f.ev_end].strip()
    rel = REL[f.pid]["label"] if f.pid else None
    return {"subject": f.subject, "pid": f.pid, "relation": rel, "object": f.object,
            "value": f.value if f.kind in ("date", "quantity") else None,
            "value_type": f.kind, "precision": f.precision, "unit": f.unit,
            "doc_id": f.doc_id, "url": d["url"], "title": d.get("title"), "source": d["source"],
            "passage": passage, "evidence": evidence, "matched": f.matched or None}


def cells_target(cfg: dict, lg: str, tier: str) -> int:
    """paths_per_cell is an int or {lang: {tier: n}}."""
    ppc = cfg["paths_per_cell"]
    return ppc if isinstance(ppc, int) else ppc[lg][tier]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scale", choices=["pilot", "full"], required=True)
    ap.add_argument("--no-fineweb", action="store_true", help="skip FineWeb-2 (no web pages)")
    ap.add_argument("--no-xref", action="store_true", help="skip other-language Wikipedia pages")
    ap.add_argument("--seed", type=int, default=29)
    ap.add_argument("--out", default=None,
                    help="write outputs to outputs/sea-queries-v2/<OUT>/ instead of outputs/sea-queries-v2/<scale>/ (seeds are still read from <scale>)")
    ap.add_argument("--smoke", type=int, default=0,
                    help="smoke test: use N seeds per language, 5000 FineWeb rows, write to outputs/sea-queries-v2/<scale>-smoke/")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpx2", "huggingface_hub", "urllib3", "fsspec"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logging.getLogger("trafilatura").setLevel(logging.ERROR)
    logging.getLogger("htmldate").setLevel(logging.ERROR)
    cfg = dict(scale_cfg(args.scale))
    out_dir = work_dir(args.scale)
    rng = random.Random(args.seed)
    t0 = time.time()
    timings = {}

    seeds = read_jsonl(out_dir / "seeds.jsonl")
    if not seeds:
        raise SystemExit(f"no seeds in {out_dir}; run s1_seeds first")
    if args.smoke:
        per = Counter()
        k = -(-args.smoke // 6)
        seeds = [s for s in seeds if (per.update([(s["lang"], s["type"])]) or per[(s["lang"], s["type"])] <= k)]
        cfg.update({"fineweb_rows_per_lang": 5000, "paths_per_cell": 5, "web_fetch_budget_per_lang": 20})
        out_dir = work_dir(args.scale + "-smoke")
    if args.out:
        out_dir = work_dir(args.out)
    ctx = Ctx(args.scale, cfg, rng)
    seed_by_q = {s["qid"]: s for s in seeds}

    # 1. entities
    l1, l2 = expand_entities(ctx, seeds)
    names = ctx.names()
    timings["entities"] = time.time() - t0

    # 2. pages in the path languages
    wanted = defaultdict(set)
    for s in seeds:
        wanted[s["lang"]].add(s["qid"])
    for q, langs in l1.items():
        for lg in langs:
            wanted[lg].add(q)
    for q, langs in l2.items():
        for lg in langs:
            wanted[lg].add(q)
    fetch_lang_pages(ctx, wanted)
    timings["pages"] = time.time() - t0

    # 3. facts on Wikipedia pages
    verify_wiki(ctx, names, wanted)
    for s in seeds:
        lg = s["lang"]
        if page_ok(ctx, lg, s["qid"], MIN_T1_CHARS):
            p = ctx.pages[(lg, s["qid"])]
            ctx.single[lg][s["qid"]].append(wiki_doc_id(lg, p["pageid"]))
    for (lg, q), p in ctx.pages.items():
        if page_ok(ctx, lg, q):
            add_wiki_doc(ctx, lg, p, "candidate")
    timings["verify"] = time.time() - t0

    # 4. web pages
    if args.no_fineweb:
        for lg in LANGS:
            ctx.stats["fineweb"][lg] = {"status": "skipped (--no-fineweb)"}
    else:
        for lg in LANGS:
            seeds_l = {s["qid"] for s in seeds if s["lang"] == lg}
            subjects = set(wanted[lg]) | {q for q in l2 if lg in l2[q]}
            web_step(ctx, names, lg, seeds_l, subjects)
    timings["web"] = time.time() - t0

    # 5. paths
    all_selected = []
    cand_counts, supply, year_dropped = {}, {}, {}
    named = PageNames(ctx, names)
    for lg in LANGS:
        seeds_l = {q: seed_by_q[q] for q in seed_by_q if seed_by_q[q]["lang"] == lg}
        cmp_key, occupations = comparison_classes(ctx, lg, seeds_l)
        cands = enumerate_paths(lg, seeds_l, ctx.facts[lg], ctx.single[lg], cmp_key, rng, subtype=occupations)
        set_loo_risk(cands, named)
        year_dropped[lg] = drop_year_named(cands, names, lg)
        log.info("dropped (compared entity named after the year) %s: %s", lg, year_dropped[lg])
        cand_counts[lg] = {f"{t}/{o}": len(v) for (t, o), v in sorted(cands.items())}
        cand_counts[lg].update({f"{t}/{o}/web": sum(c.has_web for c in v) for (t, o), v in sorted(cands.items())})
        log.info("candidates %s: %s", lg, cand_counts[lg])
        for tier in TIERS:
            n = cells_target(cfg, lg, tier)
            supply[f"{lg}/{tier}"] = supply_stats(cands, tier, n)
            log.info("supply %s/%s: %s", lg, tier, supply[f"{lg}/{tier}"])
            all_selected += select(cands, tier, n, seeds_l, rng)
    timings["paths"] = time.time() - t0

    # 6. rows, corpus, xref
    counters = Counter()
    path_rows = []
    path_entities = set()
    for c in sorted(all_selected, key=lambda c: (LANGS.index(c.lang), c.tier, c.op)):
        counters[(c.lang, c.tier, c.op)] += 1
        s = seed_by_q[c.seed]
        hops = [hop_row(ctx, f) for f in c.facts]
        for f in c.facts:
            ctx.docs[f.doc_id]["role"] = "path"
        last = c.facts[-1]
        answer = None
        if c.op in ("bridge", "chain"):
            answer = last.object if last.kind == "item" else last.value
        elif c.op == "years_between":
            answer = abs(int(str(c.facts[1].value)[:4]) - int(str(c.facts[2].value)[:4]))
        ents = c.entities
        path_entities.update(ents)
        path_rows.append({
            "path_id": f"{c.lang}-{c.tier}-{c.op}-{counters[(c.lang, c.tier, c.op)]:06d}",
            "lang": c.lang, "tier": c.tier, "op": c.op, "country": s["country"], "type": s["type"],
            "popularity": s["popularity"], "has_web": c.has_web, "entities": ents, "hops": hops,
            "xref_doc_ids": {}, "seed": c.seed, "hidden": c.hidden, "answer": answer,
            "sel": {"penalty": c.penalty, "loo_risk": c.risk, "cmp_score": c.cmp, "near": c.near}})
    xref = {} if args.no_xref else fetch_xref(ctx, path_rows)
    for r in path_rows:
        r["xref_doc_ids"] = {q: xref.get((q, r["lang"]), []) for q in r["entities"]}
    timings["xref"] = time.time() - t0

    corpus = [d for d in ctx.docs.values() if d["role"] in ("path", "xref")]
    name_qids = set(seed_by_q) | path_entities
    name_rows = [name_row(ctx.E[q]) for q in sorted(name_qids, key=lambda x: int(x[1:])) if q in ctx.E]
    write_jsonl(out_dir / "paths.jsonl", path_rows)
    write_jsonl(out_dir / "corpus.jsonl", corpus)
    write_jsonl(out_dir / "names.jsonl", name_rows)

    stats = {
        "scale": args.scale, "seconds": round(time.time() - t0), "timings": {k: round(v) for k, v in timings.items()},
        "seeds": len(seeds), "entities": len(ctx.E), "paths": len(path_rows), "corpus_rows": len(corpus),
        "corpus_by_role_source": Counter(f"{d['role']}:{d['source']}" for d in corpus),
        "names_rows": len(name_rows), "pages": dict(ctx.stats["pages"]),
        "langid_mismatch": dict(ctx.stats["langid_mismatch"]),
        "langid_mismatch_examples": dict(ctx.stats["langid_mismatch_examples"]),
        "facts_checked": dict(ctx.stats["facts_checked"]), "facts_verified": dict(ctx.stats["facts_verified"]),
        "fineweb": ctx.stats["fineweb"], "candidates": cand_counts, "supply": supply,
        "dropped_year_in_name": year_dropped,
        "targets": {f"{l}/{t}": cells_target(cfg, l, t) for l in LANGS for t in TIERS},
        "selected_penalty": {f"{l}/{t}/{o}": dict(Counter(r["sel"]["penalty"] for r in path_rows
                                                          if (r["lang"], r["tier"], r["op"]) == (l, t, o)))
                             for (l, t, o) in sorted(counters)},
        "selected_cmp_score": {f"{l}/{t}/{o}": dict(Counter(r["sel"]["cmp_score"] for r in path_rows
                                                            if (r["lang"], r["tier"], r["op"]) == (l, t, o)))
                               for (l, t, o) in sorted(counters) if o in ("comparison", "temporal", "years_between")},
        "selected_web": {f"{l}/{t}/{o}": sum(1 for r in path_rows if (r["lang"], r["tier"], r["op"]) == (l, t, o)
                                             and r["has_web"]) for (l, t, o) in sorted(counters)},
        "selected": {f"{l}/{t}/{o}": n for (l, t, o), n in sorted(counters.items())},
        "has_web": {f"{l}/{t}": sum(1 for r in path_rows if r["lang"] == l and r["tier"] == t and r["has_web"])
                    for l in LANGS for t in TIERS},
    }
    (out_dir / "s2_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1, default=dict))
    log.info("wrote %d paths, %d corpus rows, %d names in %.0fs", len(path_rows), len(corpus), len(name_rows),
             time.time() - t0)


def fetch_xref(ctx: Ctx, path_rows: list[dict]) -> dict:
    """Other-language Wikipedia pages (other SEA languages + en + zh) of every path entity."""
    langs = ctx.cfg["xref_langs"]
    jobs = set()
    for r in path_rows:
        for q in r["entities"]:
            sl = ctx.E.get(q, {}).get("sitelinks", {})
            for lg in langs:
                if lg != r["lang"] and WIKI_CODE[lg] in sl:
                    jobs.add((q, lg, sl[WIKI_CODE[lg]]))
    jobs = _interleave(sorted(jobs), key=lambda j: j[1])
    log.info("fetching %d other-language Wikipedia pages (xref)", len(jobs))

    def work(job):
        q, lg, title = job
        return job, wm.fetch_wiki_page(WIKI_CODE[lg], title)

    by_q = defaultdict(list)
    done = 0
    with ThreadPoolExecutor(15) as ex:
        for (q, lg, title), page in ex.map(work, jobs):
            done += 1
            if done % 500 == 0:
                log.info("  xref pages %d/%d", done, len(jobs))
            if not page or not page.get("text"):
                continue
            det, score = langid.detect(page["text"])
            page = {**page, "qid": q, "det_lang": det, "det_score": score}
            did = add_wiki_doc(ctx, lg, page, "xref")
            if ctx.docs[did]["role"] != "path":
                ctx.docs[did]["role"] = "xref"
            by_q[q].append(did)
    out = {}
    for r in path_rows:
        for q in r["entities"]:
            out[(q, r["lang"])] = [d for d in by_q.get(q, []) if ctx.docs[d]["wiki_lang"] != r["lang"]]
    return out


if __name__ == "__main__":
    main()
