"""Path enumeration and balanced selection for S2.

Inputs are *verified facts*: a fact is (subject, pid, object|value) with the document that states
it (a Wikipedia page or a live-matched web page in the path language) and its evidence span.
"""
from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .factcheck import parse_iso

OP_SHARE = {"T1": {"single": 1.0},
            "T2": {"bridge": 0.55, "comparison": 0.45},
            "T3": {"chain": 0.4, "temporal": 0.3, "years_between": 0.3}}
# Preferred share of has_web paths per (lang, tier, op) when available. The pilot's web paths passed S4
# about half as often as Wikipedia-only ones (T2 0.10 vs 0.19), so ~0.6 web going in is needed for the
# S6 quota of 40% non-Wikipedia gold pages coming out.
WEB_SHARE = 0.6
MAX_SEED_USES = 2         # per (lang, tier): a seed starts at most this many paths
MAX_HIDDEN_USES = 2       # per (lang, tier): the same hidden entity at most this many times
# looser limits tried inside a penalty level before a riskier level is used (full run 2026-11-25: with the
# strict limits only, fil-T2 took 175 LOO-flagged bridges while 289 risk-free ones were left unused)
MID_SEED_USES, MID_HIDDEN_USES = 3, 4
CMP_PARTNERS = 8          # comparison partners kept per seed and attribute (best comparability first)
CMP_SAMPLE = 400          # partners scored per seed and attribute
NEAR_YEARS = 50           # dates "of similar magnitude": at most this many years apart
NEAR_RATIO = 5.0          # quantities "of similar magnitude": larger / smaller at most this


@dataclass(frozen=True)
class Fact:
    subject: str
    pid: str | None
    kind: str | None            # item | date | quantity | None (T1 single)
    object: str | None
    value: object               # ISO date string or number
    precision: str | None
    unit: str | None
    doc_id: str
    source: str                 # wikipedia | web
    ev_start: int = 0
    ev_end: int = 0
    matched: str = ""

    @property
    def target(self):
        return self.object if self.kind == "item" else (self.pid, str(self.value))


@dataclass
class Cand:
    lang: str
    tier: str
    op: str
    facts: list
    seed: str
    hidden: list = field(default_factory=list)
    # selection preferences (lower penalty first, then higher score); set by enumerate_paths / S2:
    # bridge/chain/years_between: risk = number of (earlier hop i, later hop j) pairs where page j names
    #   hop i's subject (leave-one-out risk); comparison/temporal/years_between: cmp = comparability score
    risk: int = 0
    cmp: int = 0
    near: bool = True          # years_between: C is in B's comparison class (same country and class)

    @property
    def penalty(self) -> int:
        if self.op in ("bridge", "chain"):
            return self.risk
        if self.op in ("comparison", "temporal"):
            return 0 if self.cmp >= 1 else 1
        if self.op == "years_between":
            return int(self.risk > 0) + int(not self.near)
        return 0

    @property
    def has_web(self):
        return any(f.source == "web" for f in self.facts)

    @property
    def entities(self):
        out = []
        for f in self.facts:
            for q in (f.subject, f.object):
                if q and q not in out:
                    out.append(q)
        return out


def _year(f: Fact) -> int:
    return parse_iso(str(f.value))[0]


def _distinct_docs(facts) -> bool:
    ids = [f.doc_id for f in facts]
    return len(set(ids)) == len(ids)


def enumerate_paths(lang: str, seeds: dict, facts_by_subject: dict, single_docs: dict, cmp_class: dict,
                    rng: random.Random, subtype: dict | None = None) -> dict[tuple, list[Cand]]:
    """All candidate paths of one language, by (tier, op).

    seeds: {qid: seed row} (seeds of this language)
    facts_by_subject: {qid: [Fact]} verified facts whose doc is in this language
    single_docs: {qid: [doc_id]} documents usable for a T1 single path about qid
    cmp_class: {qid: class key} entities of the same key may be compared (the key includes the country)
    subtype: {qid: frozenset of subtypes} for entities whose class is coarse (persons: occupations);
        entities not in it count as the same subtype as others of their class
    """
    out = defaultdict(list)
    wiki_facts = {q: [f for f in fs if f.source == "wikipedia"] for q, fs in facts_by_subject.items()}

    # ---- T1 single
    for s in seeds:
        for d in single_docs.get(s, []):
            out[("T1", "single")].append(Cand(lang, "T1", "single", [
                Fact(s, None, None, None, None, None, None, d, "web" if d.startswith("web:") else "wikipedia")], s))

    # ---- T2 bridge / T3 chain
    for s in seeds:
        for h1 in wiki_facts.get(s, []):
            if h1.kind != "item":
                continue
            b = h1.object
            for h2 in facts_by_subject.get(b, []):
                if h2.kind == "item" and h2.object in (s, b):
                    continue
                if h2.pid == h1.pid and h2.kind == "item":
                    continue  # "father of the father": allowed in chains only
                fs = [h1, h2]
                if _distinct_docs(fs):
                    out[("T2", "bridge")].append(Cand(lang, "T2", "bridge", fs, s, [b]))
            for h2 in wiki_facts.get(b, []):
                if h2.kind != "item" or h2.object in (s, b):
                    continue
                c = h2.object
                for h3 in facts_by_subject.get(c, []):
                    if h3.kind == "item" and h3.object in (s, b, c):
                        continue
                    fs = [h1, h2, h3]
                    if _distinct_docs(fs):
                        out[("T3", "chain")].append(Cand(lang, "T3", "chain", fs, s, [b, c]))

    # ---- comparison pools: literal facts by (pid, class); the class key carries the country, so only
    # entities of the same country and class are compared. Partners are ranked by comparability
    # (_pair_score: same subtype/occupation, similar magnitude of the compared value).
    subtype = subtype or {}
    groups = defaultdict(list)
    for q, fs in facts_by_subject.items():
        if q not in cmp_class:
            continue
        for f in fs:
            if f.kind in ("date", "quantity"):
                groups[(f.pid, cmp_class[q])].append(f)
    for key, gfs in groups.items():
        by_subj = defaultdict(list)
        for f in gfs:
            by_subj[f.subject].append(f)
        subjects = list(by_subj)
        if len(subjects) < 2:
            continue
        partners_of = {}
        for a in subjects:
            if a not in seeds:
                continue
            fa = next((f for f in by_subj[a] if f.source == "wikipedia"), None)
            if fa is None:
                continue
            others = [b for b in subjects if b != a]
            if len(others) > CMP_SAMPLE:
                others = rng.sample(others, CMP_SAMPLE)
            scored = []
            for b in others:
                opts = {}
                for f2 in by_subj[b]:  # best partner fact per source (wikipedia / web)
                    if f2.doc_id != fa.doc_id and _distinct_values(fa, f2):
                        sc = _pair_score(fa, f2, subtype)
                        if f2.source not in opts or sc > opts[f2.source][0]:
                            opts[f2.source] = (sc, f2)
                if opts:
                    scored.append((max(o[0] for o in opts.values()), rng.random(), b, opts))
            scored.sort(key=lambda x: (-x[0], x[1]))
            partners_of[a] = (fa, scored)
            keep = scored[:CMP_PARTNERS] + [x for x in scored[CMP_PARTNERS:] if "web" in x[3]][:CMP_PARTNERS // 2]
            for _, _, b, opts in keep:
                for sc, f2 in opts.values():
                    out[("T2", "comparison")].append(Cand(lang, "T2", "comparison", [fa, f2], a, cmp=sc))
        # temporal: a seed and two partners of the same class, three distinct years
        if gfs[0].kind != "date":
            continue
        for a, (fa, scored) in partners_of.items():
            top = [x[2] for x in scored[:2 * CMP_PARTNERS]]
            made = 0
            for i in range(len(top)):
                for j in range(i + 1, len(top)):
                    if made >= 6:
                        break
                    b, c = top[i], top[j]
                    if not any(f.source == "web" for f in by_subj[c]) and any(f.source == "web" for f in by_subj[b]):
                        b, c = c, b  # the web page, if any, is the last hop
                    f2 = next((f for f in by_subj[b] if f.source == "wikipedia" and _year(f) != _year(fa)), None)
                    if f2 is None:
                        continue
                    f3s = sorted(by_subj[c], key=lambda f: f.source != "web")
                    for f3 in f3s:
                        fs3 = [fa, f2, f3]
                        if len({_year(f) for f in fs3}) == 3 and _distinct_docs(fs3):
                            sc = min(_pair_score(fa, f2, subtype), _pair_score(fa, f3, subtype),
                                     _pair_score(f2, f3, subtype))
                            out[("T3", "temporal")].append(Cand(lang, "T3", "temporal", fs3, a, cmp=sc))
                            made += 1
                            break

    # ---- years_between: bridge to a dated hidden entity B + another dated entity C, C preferably of B's
    # comparison class (same country and class: near=True), else any comparable entity with the same date pid
    dated = defaultdict(list)  # pid -> facts of comparable entities
    for key, fs in groups.items():
        if fs and fs[0].kind == "date":
            dated[key[0]] += fs
    for s in seeds:
        for h1 in wiki_facts.get(s, []):
            if h1.kind != "item":
                continue
            b = h1.object
            for h2 in wiki_facts.get(b, []):
                if h2.kind != "date":
                    continue
                kb = cmp_class.get(b)
                near = [f for f in groups.get((h2.pid, kb), []) if f.subject not in (s, b)] if kb else []
                pool, is_near = (near, True) if near else (
                    [f for f in dated.get(h2.pid, []) if f.subject not in (s, b)], False)
                rng.shuffle(pool)
                pool = pool[:60]
                pool.sort(key=lambda f: -_pair_score(h2, f, subtype))
                got = set()  # one web and one Wikipedia variant
                for h3 in pool:
                    if h3.source in got or _year(h3) == _year(h2):
                        continue
                    fs = [h1, h2, h3]
                    if _distinct_docs(fs):
                        out[("T3", "years_between")].append(Cand(lang, "T3", "years_between", fs, s, [b],
                                                                  cmp=_pair_score(h2, h3, subtype), near=is_near))
                        got.add(h3.source)
                        if len(got) == 2:
                            break
    return out


def _pair_score(f1: Fact, f2: Fact, subtype: dict) -> int:
    """Comparability of two same-attribute facts (0-2): +1 same subtype (persons: a shared occupation;
    other entities: the class key already fixes the subtype), +1 similar magnitude of the value."""
    s = 0
    sa, sb = subtype.get(f1.subject), subtype.get(f2.subject)
    if (sa is None and sb is None) or (sa and sb and sa & sb):
        s += 1
    if f1.kind == "date":
        s += abs(_year(f1) - _year(f2)) <= NEAR_YEARS
    else:
        try:
            x, y = float(f1.value), float(f2.value)
            s += min(x, y) > 0 and max(x, y) / min(x, y) <= NEAR_RATIO
        except (TypeError, ValueError):
            pass
    return int(s)


def _distinct_values(f1: Fact, f2: Fact) -> bool:
    if f1.kind == "date":
        return _year(f1) != _year(f2)
    try:
        a, b = float(f1.value), float(f2.value)
    except (TypeError, ValueError):
        return False
    if f1.unit != f2.unit:
        return False
    lo, hi = min(a, b), max(a, b)
    return lo > 0 and hi / lo >= 1.1


def dedupe(cands: dict[tuple, list[Cand]], tier: str) -> dict[str, list[Cand]]:
    """Candidates of one tier by op, without duplicate hop sequences."""
    avail = {}
    for op in OP_SHARE[tier]:
        seen, lst = set(), []
        for c in cands.get((tier, op), []):
            key = tuple((f.subject, f.pid, f.doc_id) for f in c.facts)
            if op in ("comparison", "temporal"):  # order of the compared entities does not matter
                key = tuple(sorted(key, key=str))
            if key not in seen:
                seen.add(key)
                lst.append(c)
        avail[op] = lst
    return avail


def select(cands: dict[tuple, list[Cand]], tier: str, n: int, seeds: dict, rng: random.Random) -> list[Cand]:
    """Pick n paths of one (lang, tier): op quotas; inside an op, lower penalty first (Cand.penalty),
    the web share inside each penalty level, then spread over seeds/types."""
    shares = OP_SHARE[tier]
    avail = dedupe(cands, tier)
    for lst in avail.values():
        rng.shuffle(lst)
    # op quotas; what an op cannot fill goes to the others
    quota = {op: int(round(n * sh)) for op, sh in shares.items()}
    first = max(shares, key=shares.get)
    quota[first] += n - sum(quota.values())
    deficit = 0
    for op in quota:
        if len(avail[op]) < quota[op]:
            deficit += quota[op] - len(avail[op])
            quota[op] = len(avail[op])
    while deficit > 0 and any(len(avail[op]) > quota[op] for op in quota):
        for op in sorted(quota, key=lambda o: -shares[o]):
            if deficit > 0 and len(avail[op]) > quota[op]:
                quota[op] += 1
                deficit -= 1

    seed_uses = Counter()
    hidden_uses = Counter()
    chosen = []
    for op, q in quota.items():
        # preference: lower penalty (leave-one-out risk, poor comparability) first; inside a penalty level
        # the web share, then higher comparability score; random otherwise (pool is shuffled)
        pool = sorted(avail[op], key=lambda c: (c.penalty, -c.cmp))
        levels = sorted({c.penalty for c in pool})
        want_web = int(round(q * WEB_SHARE))
        picked = []

        def take(lst, k, limits=(MAX_SEED_USES, MAX_HIDDEN_USES)):
            by_type = defaultdict(list)
            for c in reversed(lst):  # pop() returns the most preferred first
                by_type[seeds.get(c.seed, {}).get("type", "?")].append(c)
            types = list(by_type)
            rng.shuffle(types)
            got = 0
            while got < k and any(by_type.values()):
                for t in types:
                    if got >= k:
                        break
                    while by_type[t]:
                        c = by_type[t].pop()
                        if limits and (seed_uses[c.seed] >= limits[0]
                                       or any(hidden_uses[h] >= limits[1] for h in c.hidden)):
                            continue
                        if any(c is p for p in picked):
                            continue
                        picked.append(c)
                        seed_uses[c.seed] += 1
                        for h in c.hidden:
                            hidden_uses[h] += 1
                        got += 1
                        break
            return got

        for lv in levels:
            web = [c for c in pool if c.penalty == lv and c.has_web]
            nonweb = [c for c in pool if c.penalty == lv and not c.has_web]
            for lim in ((MAX_SEED_USES, MAX_HIDDEN_USES), (MID_SEED_USES, MID_HIDDEN_USES)):
                n_web = sum(c.has_web for c in picked)
                take(web, min(want_web - n_web, q - len(picked)), lim)
                take(nonweb, q - len(picked), lim)
                take(web, q - len(picked), lim)
        if len(picked) < q:  # relax diversity limits rather than leave the cell short
            take(pool, q - len(picked), None)
        chosen += picked[:q]
    return chosen
