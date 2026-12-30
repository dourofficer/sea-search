"""Cached, rate-limited access to Wikidata (WDQS SPARQL) and live Wikipedia pages.

Since 2026 the Wikimedia Action/REST APIs allow only 10 requests/min to clients whose
User-Agent carries no contact details, and we send no personal details. So:
  * Wikidata structure (labels, aliases, sitelinks, statements) comes from the SPARQL
    endpoint (query.wikidata.org), batched;
  * live Wikipedia text comes from the CDN-served article HTML (`/wiki/<title>`), parsed here.
At most 3 concurrent requests per service, Retry-After honoured, every response cached on disk
under outputs/sea-queries-v2/cache/ so reruns resume.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import random
import re
import threading
import time
import urllib.parse
from datetime import datetime, timezone

import requests

from .io import cache_dir

log = logging.getLogger("sea_v2.wm")

USER_AGENT = ("sea-queries-v2-builder/0.2 (multilingual QA dataset construction; "
              "polite, cached, <=3 concurrent requests) python-requests/" + requests.__version__)
SPARQL_URL = "https://query.wikidata.org/sparql"

_session_local = threading.local()


def session() -> requests.Session:
    s = getattr(_session_local, "s", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = USER_AGENT
        s.headers["Accept-Encoding"] = "gzip, deflate"
        _session_local.s = s
    return s


class Throttle:
    """At most `concurrency` requests in flight and at least `min_interval` s between starts."""

    def __init__(self, concurrency: int, min_interval: float):
        self.sem = threading.BoundedSemaphore(concurrency)
        self.min_interval = min_interval
        self.lock = threading.Lock()
        self.next_t = 0.0
        self.pause_until = 0.0

    def __enter__(self):
        self.sem.acquire()
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next_t, self.pause_until)
            self.next_t = t + self.min_interval
        if t > now:
            time.sleep(t - now)
        return self

    def __exit__(self, *a):
        self.sem.release()

    def pause(self, seconds: float):
        with self.lock:
            self.pause_until = max(self.pause_until, time.monotonic() + seconds)


THROTTLES = {
    "sparql": Throttle(2, 0.5),
    "qlever": Throttle(1, 1.0),
}
_throttle_lock = threading.Lock()


_WIKI_GLOBAL = threading.BoundedSemaphore(8)  # all Wikipedia hosts together


class _WikiThrottle(Throttle):
    def __enter__(self):
        _WIKI_GLOBAL.acquire()
        try:
            return super().__enter__()
        except BaseException:
            _WIKI_GLOBAL.release()
            raise

    def __exit__(self, *a):
        super().__exit__(*a)
        _WIKI_GLOBAL.release()


def get_throttle(name: str) -> Throttle:
    """Named throttle; "wiki:<host>" throttles are created on demand: at most 3 requests in
    flight per Wikipedia edition and 8 over all editions."""
    with _throttle_lock:
        if name not in THROTTLES:
            THROTTLES[name] = _WikiThrottle(3, 0.1)
        return THROTTLES[name]


def _sha(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def _cache_read(path):
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return None


def _cache_write(path, obj):
    tmp = path.with_suffix(path.suffix + f".{threading.get_ident()}.tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    tmp.replace(path)


class QueryTooHeavy(RuntimeError):
    """WDQS timed out on a query: retrying the same query would only burn our query-time budget."""


def http_get(url, *, throttle: str, params=None, headers=None, timeout=60, retries=6,
             ok_status=(200,), accept_status=(404,), heavy_check=None, data=None):
    """GET with throttle, retries and Retry-After. Returns the Response (status in ok/accept).

    `heavy_check(response) -> bool` marks responses that must not be retried (raises QueryTooHeavy).
    """
    th = get_throttle(throttle)
    last = None
    for attempt in range(retries):
        with th:
            try:
                if data is not None:
                    r = session().post(url, data=data, headers=headers, timeout=timeout)
                else:
                    r = session().get(url, params=params, headers=headers, timeout=timeout)
            except requests.Timeout as e:
                if heavy_check is not None:
                    raise QueryTooHeavy(str(e))
                last, r = e, None
            except requests.RequestException as e:
                last, r = e, None
        if r is not None:
            if r.status_code in ok_status or r.status_code in accept_status:
                return r
            last = f"HTTP {r.status_code}"
            if heavy_check is not None and heavy_check(r):
                raise QueryTooHeavy(f"{r.status_code} {r.text[:200]}")
            if r.status_code in (429, 503, 502, 504, 500):
                ra = r.headers.get("Retry-After")
                try:
                    wait = float(ra) if ra else 5.0 * (2 ** attempt)
                except ValueError:
                    wait = 5.0 * (2 ** attempt)
                wait = min(wait, 300) + random.random()
                log.warning("%s %s -> %s, waiting %.0fs", throttle, url[:120], r.status_code, wait)
                th.pause(wait)
                continue
            if r.status_code in (400, 403, 410):
                break
        else:
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET failed {url[:200]}: {last}")


def _wdqs_heavy(r) -> bool:
    return r.status_code == 504 or (r.status_code == 500 and "TimeoutException" in r.text)


# ------------------------------------------------------------------ SPARQL

QLEVER_URL = "https://qlever.dev/api/wikidata"
QLEVER_PREFIXES = """PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX p: <http://www.wikidata.org/prop/>
PREFIX ps: <http://www.wikidata.org/prop/statement/>
PREFIX pq: <http://www.wikidata.org/prop/qualifier/>
PREFIX psv: <http://www.wikidata.org/prop/statement/value/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX schema: <http://schema.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
"""


def sparql(query: str, *, cache=True, endpoint: str = "wdqs") -> list[dict]:
    """Run a SPARQL query; returns bindings as {var: value-string} dicts (cached on disk).

    endpoint: "wdqs" (query.wikidata.org, live data) or "qlever" (QLever's Wikidata index, a
    recent snapshot that answers large random-ordered queries the WDQS times out on).
    """
    path = cache_dir("sparql") / (_sha(endpoint + "\n" + query) + ".json.gz")
    if cache:
        hit = _cache_read(path)
        if hit is not None:
            return hit
    hdr = {"Accept": "application/sparql-results+json"}
    if endpoint == "qlever":
        q = {"query": QLEVER_PREFIXES + query}
        r = http_get(QLEVER_URL, throttle="qlever", params=None if len(query) > 1500 else q,
                     data=q if len(query) > 1500 else None, headers=hdr, timeout=180, accept_status=(),
                     heavy_check=lambda r: r.status_code in (400, 504) or "timeout" in r.text[:500].lower())
    else:
        q = {"query": query, "format": "json"}
        # long queries (batched VALUES) go by POST: long GET URLs are rejected with 503/414
        r = http_get(SPARQL_URL, throttle="sparql", params=None if len(query) > 1500 else q,
                     data=q if len(query) > 1500 else None, headers=hdr, timeout=75, accept_status=(),
                     heavy_check=_wdqs_heavy)
    data = r.json()
    rows = []
    for b in data["results"]["bindings"]:
        row = {}
        for k, v in b.items():
            val = v.get("value")
            if v.get("xml:lang"):
                row[k + "@lang"] = v["xml:lang"]
            if v.get("type") == "bnode":
                val = "_:somevalue"
            row[k] = val
        rows.append(row)
    if cache:
        _cache_write(path, rows)
    return rows


WD = "http://www.wikidata.org/entity/"


def qid_of(uri: str | None) -> str | None:
    if uri and uri.startswith(WD):
        return uri[len(WD):]
    return None


# ------------------------------------------------------------------ Wikidata entities via SPARQL

ENTITY_WIKIS = ["th", "id", "vi", "ms", "tl", "en", "zh"]
LABEL_LANGS = ["th", "id", "vi", "ms", "ms-arab", "tl", "fil", "en", "en-gb", "zh", "zh-hans", "zh-cn",
               "zh-hant", "zh-tw", "zh-hk", "zh-my", "zh-sg"]


def _names_query(qids):
    vals = " ".join("wd:" + q for q in qids)
    langs = ", ".join(f'"{l}"' for l in LABEL_LANGS)
    wikis = ", ".join(f"<https://{w}.wikipedia.org/>" for w in ENTITY_WIKIS)
    return f"""SELECT ?item ?kind ?lang ?val WHERE {{
  VALUES ?item {{ {vals} }}
  {{ ?item rdfs:label ?val . BIND("label" AS ?kind) BIND(LANG(?val) AS ?lang) FILTER(LANG(?val) IN ({langs})) }}
  UNION {{ ?item skos:altLabel ?val . BIND("alias" AS ?kind) BIND(LANG(?val) AS ?lang) FILTER(LANG(?val) IN ({langs})) }}
  UNION {{ ?art schema:about ?item ; schema:isPartOf ?wiki ; schema:name ?val . FILTER(?wiki IN ({wikis}))
          BIND("site" AS ?kind) BIND(STR(?wiki) AS ?lang) }}
  UNION {{ ?item wikibase:sitelinks ?val . BIND("count" AS ?kind) }}
}}"""


def _claims_query(qids, pids):
    # One UNION branch per property: much faster on WDQS than a variable predicate.
    vals = " ".join("wd:" + q for q in qids)
    branches = []
    for p in pids:
        branches.append(
            f'{{ ?item p:{p} ?st . ?st ps:{p} ?v ; wikibase:rank ?rank . BIND("{p}" AS ?prop) '
            f'OPTIONAL {{ ?st pq:P582 ?end }} '
            f'OPTIONAL {{ ?st psv:{p} ?vn . OPTIONAL {{ ?vn wikibase:timePrecision ?prec }} '
            f'OPTIONAL {{ ?vn wikibase:quantityUnit ?unit }} }} }}')
    return ("SELECT ?item ?prop ?st ?rank ?v ?end ?prec ?unit WHERE { VALUES ?item { " + vals + " } "
            + " UNION ".join(branches) + " }")


def _parse_value(row):
    v = row.get("v")
    if v is None:
        return None, None
    if v == "_:somevalue" or v.startswith("http://www.wikidata.org/.well-known/genid/"):
        return "somevalue", "somevalue"
    q = qid_of(v)
    if q:
        return q, "item"
    if row.get("prec") is not None or re.match(r"^-?\d{1,6}-\d\d-\d\dT", v):
        return v, "time"
    if row.get("unit") is not None:
        return v, "quantity"
    if row.get("v@lang"):
        return v, "mono"
    return v, "string"


def fetch_entities(qids, pids, *, batch=60, max_workers=3) -> dict[str, dict]:
    """Compact entity records for `qids` (labels, aliases, sitelinks, statements for `pids`).

    Record: {"qid", "labels": {lang: str}, "aliases": {lang: [str]}, "sitelinks": {wiki: title},
             "sitelink_count": int, "claims": {pid: [{"v", "t", "rank", "end", "prec", "unit", "lang"}]}}
    Cached per entity under outputs/sea-queries-v2/cache/entities/ keyed by the property set.
    """
    from concurrent.futures import ThreadPoolExecutor

    pids = sorted(set(pids))
    pkey = _sha(",".join(pids))[:10]
    cdir = cache_dir("entities") / pkey
    cdir.mkdir(parents=True, exist_ok=True)
    out, todo = {}, []
    for q in dict.fromkeys(qids):
        if not q or not re.match(r"^Q\d+$", q):
            continue
        hit = _cache_read(cdir / f"{q}.json.gz")
        if hit is not None:
            out[q] = hit
        else:
            todo.append(q)

    def work(chunk):
        try:
            return _work(chunk)
        except (QueryTooHeavy, RuntimeError) as e:
            if len(chunk) <= 4:
                log.error("entity batch failed for %s: %s", chunk, e)
                return {}
            log.warning("entity batch of %d failed (%s); splitting", len(chunk), str(e)[:80])
            h = len(chunk) // 2
            return {**work(chunk[:h]), **work(chunk[h:])}

    def _work(chunk):
        recs = {q: {"qid": q, "labels": {}, "aliases": {}, "sitelinks": {}, "sitelink_count": 0, "claims": {}}
                for q in chunk}
        for row in sparql(_names_query(chunk), cache=False):
            q = qid_of(row["item"])
            if q not in recs:
                continue
            kind, lang, val = row.get("kind"), row.get("lang"), row.get("val")
            if kind == "label":
                recs[q]["labels"][lang] = val
            elif kind == "alias":
                recs[q]["aliases"].setdefault(lang, []).append(val)
            elif kind == "site":
                w = re.match(r"https://([a-z\-]+)\.wikipedia\.org/", lang or "")
                if w:
                    recs[q]["sitelinks"][w.group(1)] = val
            elif kind == "count":
                recs[q]["sitelink_count"] = int(val)
        # statements, in property chunks to keep queries small
        for i in range(0, len(pids), 26):
            rows = sparql(_claims_query(chunk, pids[i:i + 26]), cache=False)
            seen = set()
            for row in rows:
                q = qid_of(row["item"])
                if q not in recs or row["st"] in seen:
                    continue
                seen.add(row["st"])
                pid = row["prop"]
                val, typ = _parse_value(row)
                rank = (row.get("rank") or "").rsplit("#", 1)[-1].replace("Rank", "").lower()
                c = {"v": val, "t": typ, "rank": rank, "end": row.get("end") is not None}
                if row.get("prec") is not None:
                    c["prec"] = int(row["prec"])
                if row.get("unit"):
                    c["unit"] = qid_of(row["unit"]) or row["unit"]
                if row.get("v@lang"):
                    c["lang"] = row["v@lang"]
                recs[q]["claims"].setdefault(pid, []).append(c)
        for q, rec in recs.items():
            _cache_write(cdir / f"{q}.json.gz", rec)
        return recs

    chunks = [todo[i:i + batch] for i in range(0, len(todo), batch)]
    if chunks:
        log.info("fetching %d entities from WDQS in %d batches", len(todo), len(chunks))
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for i, recs in enumerate(ex.map(work, chunks)):
            out.update(recs)
            if (i + 1) % 20 == 0:
                log.info("  entity batches %d/%d", i + 1, len(chunks))
    return out


def fetch_item_values(qids, pid: str, *, batch=200) -> dict[str, list[str]]:
    """{qid: [item values of wdt:<pid>]} (truthy statements), cached per entity under
    outputs/sea-queries-v2/cache/entities/wdt-<pid>/. Used for properties outside the main entity records
    (e.g. P106 occupation, for choosing comparable persons) without invalidating that cache."""
    cdir = cache_dir("entities") / f"wdt-{pid}"
    cdir.mkdir(parents=True, exist_ok=True)
    out, todo = {}, []
    for q in sorted(set(qids)):
        if not re.match(r"^Q\d+$", q or ""):
            continue
        hit = _cache_read(cdir / f"{q}.json.gz")
        if hit is not None:
            out[q] = hit
        else:
            todo.append(q)
    if todo:
        log.info("fetching %s for %d entities from WDQS", pid, len(todo))
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        vals = " ".join("wd:" + q for q in chunk)
        try:
            rows = sparql(f"SELECT ?item ?v WHERE {{ VALUES ?item {{ {vals} }} ?item wdt:{pid} ?v }}", cache=False)
        except (QueryTooHeavy, RuntimeError) as e:
            log.warning("%s batch failed (%s); entities left without values", pid, str(e)[:80])
            continue
        got = {q: [] for q in chunk}
        for r in rows:
            q, v = qid_of(r.get("item")), qid_of(r.get("v"))
            if q in got and v and v not in got[q]:
                got[q].append(v)
        for q, vs in got.items():
            _cache_write(cdir / f"{q}.json.gz", vs)
        out.update(got)
    return out


# ------------------------------------------------------------------ live Wikipedia pages

def wiki_url(wiki: str, title: str) -> str:
    return f"https://{wiki}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe="/:()',!*")


def fetch_wiki_page(wiki: str, title: str) -> dict | None:
    """Fetch the live article HTML and extract its text. Returns
    {"wiki", "title", "url", "pageid", "revid", "text", "fetched_at"} or None if missing.
    Cached (with the raw HTML) under outputs/sea-queries-v2/cache/wiki/<wiki>/.
    """
    from .wikitext import EXTRACT_VERSION, extract

    cdir = cache_dir("wiki") / wiki
    cdir.mkdir(parents=True, exist_ok=True)
    path = cdir / (_sha(title) + ".json.gz")
    hit = _cache_read(path)
    if hit is not None:
        if hit.get("missing"):
            return None
        # records without "xv" were written by extractor version 2 (older ones were deleted)
        if hit.get("xv", 2) != EXTRACT_VERSION and hit.get("html"):
            hit.update(extract(hit["html"], wiki))  # cached HTML, newer text extractor
            hit["xv"] = EXTRACT_VERSION
        return {k: v for k, v in hit.items() if k != "html"}
    url = wiki_url(wiki, title)
    try:
        r = http_get(url, throttle=f"wiki:{wiki}", timeout=60)
    except RuntimeError as e:
        log.warning("wiki fetch failed %s: %s", url, e)
        return None
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if r.status_code == 404:
        _cache_write(path, {"missing": True, "wiki": wiki, "title": title, "fetched_at": now})
        return None
    html = r.text
    meta = {}
    for key in ("wgArticleId", "wgRevisionId", "wgCurRevisionId"):
        m = re.search(r'"%s":(\d+)' % key, html)
        meta[key] = int(m.group(1)) if m else None
    m = re.search(r'"wgPageName":"((?:[^"\\]|\\.)*)"', html)
    canon = json.loads('"' + m.group(1) + '"').replace("_", " ") if m else title
    ext = extract(html, wiki)
    rec = {"wiki": wiki, "title": canon, "requested_title": title, "url": wiki_url(wiki, canon),
           "pageid": meta["wgArticleId"], "revid": meta["wgCurRevisionId"] or meta["wgRevisionId"],
           "fetched_at": now, "xv": EXTRACT_VERSION, **ext}
    _cache_write(path, {**rec, "html": html})
    return rec
