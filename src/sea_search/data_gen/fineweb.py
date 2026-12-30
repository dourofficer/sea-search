"""Find web pages for entities in FineWeb-2 and re-fetch them live.

* FineWeb-2 subsets: th=tha_Thai, id=ind_Latn, vi=vie_Latn, ms=zsm_Latn, fil=fil_Latn
  (HF dataset HuggingFaceFW/fineweb-2, parquet shards of ~4.8 GB, row groups of 1000 rows).
* We never download whole shards: row groups are read with HTTP range requests, chosen at random
  among row groups from recent crawls (newest dump >= CC-MAIN-2022 by the row-group statistics, so the
  pages are more likely to still exist), up to a configurable row budget per language. Each row
  group read is cached under outputs/sea-queries-v2/cache/fineweb/.
* Names from the name table are matched with an Aho-Corasick automaton on normalised text.
* A web page is kept only if its live text still matches the crawl: the share of the crawl
  text's character 12-grams found in the live text (trafilatura extraction) must be >= 0.6.
"""
from __future__ import annotations

import gzip
import hashlib
import heapq
import json
import logging
import random
import re
import threading
import time
import urllib.parse
import urllib.robotparser
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

from .io import cache_dir
from .names import is_word_script, norm
from .wm import USER_AGENT

log = logging.getLogger("sea_v2.fineweb")

REPO = "HuggingFaceFW/fineweb-2"
CONFIGS = {"th": "tha_Thai", "id": "ind_Latn", "vi": "vie_Latn", "ms": "zsm_Latn", "fil": "fil_Latn"}
MIN_DUMP = "CC-MAIN-2022"  # row groups whose newest dump is at least this
COLUMNS = ["id", "url", "dump", "date", "text"]
LIVE_MATCH_MIN = 0.6


class FineWebUnavailable(RuntimeError):
    pass


# ------------------------------------------------------------------ row groups

def _fs():
    from huggingface_hub import HfFileSystem
    return HfFileSystem()


def rowgroup_index(lang: str) -> list[dict]:
    """[{file, rg, rows, dump_min, dump_max}] for every row group of the subset (cached)."""
    import pyarrow.parquet as pq

    cfg = CONFIGS[lang]
    cdir = cache_dir("fineweb") / cfg
    cdir.mkdir(parents=True, exist_ok=True)
    path = cdir / "rowgroups.json"
    if path.exists():
        return json.loads(path.read_text())
    fs = _fs()
    files = sorted(fs.glob(f"datasets/{REPO}/data/{cfg}/train/*.parquet"))
    if not files:
        raise FineWebUnavailable(f"no parquet files for {cfg}")
    out = []

    def meta(f):
        with fs.open(f, block_size=1 << 20) as fh:
            md = pq.ParquetFile(fh).metadata
            rows = []
            names = [md.schema.column(i).name for i in range(md.num_columns)]
            di = names.index("dump")
            for i in range(md.num_row_groups):
                rg = md.row_group(i)
                st = rg.column(di).statistics
                rows.append({"file": f, "rg": i, "rows": rg.num_rows,
                             "dump_min": st.min if st else None, "dump_max": st.max if st else None})
            return rows

    with ThreadPoolExecutor(8) as ex:
        for rows in ex.map(meta, files):
            out += rows
    path.write_text(json.dumps(out))
    log.info("%s: %d shards, %d row groups", cfg, len(files), len(out))
    return out


def select_rowgroups(lang: str, rows_budget: int, seed: int = 7) -> list[dict]:
    idx = rowgroup_index(lang)
    recent = [r for r in idx if (r["dump_max"] or "") >= MIN_DUMP]
    pool = recent if sum(r["rows"] for r in recent) >= rows_budget else idx
    rng = random.Random(f"{seed}-{lang}")
    pool = list(pool)
    rng.shuffle(pool)
    out, n = [], 0
    for r in pool:
        if n >= rows_budget:
            break
        out.append(r)
        n += r["rows"]
    return out


_META: dict = {}
_META_LOCKS: dict = defaultdict(threading.Lock)


def _file_meta(fs, file: str):
    """Parquet footer of a shard, read once per process: the footer of a ~4.8 GB shard is ~8 MB,
    four times the ~2 MB of the 5 columns of one row group."""
    import pyarrow.parquet as pq

    with _META_LOCKS[file]:
        md = _META.get(file)
        if md is None:
            with fs.open(file, block_size=1 << 20) as fh:
                md = pq.ParquetFile(fh).metadata
            _META[file] = md
    return md


def load_rowgroup(lang: str, rg: dict):
    """The row group as a list of dicts with COLUMNS (cached as parquet)."""
    import pyarrow.parquet as pq

    cfg = CONFIGS[lang]
    cdir = cache_dir("fineweb") / cfg
    cdir.mkdir(parents=True, exist_ok=True)
    name = rg["file"].rsplit("/", 1)[-1].replace(".parquet", "")
    path = cdir / f"{name}_rg{rg['rg']:05d}.parquet"
    if path.exists():
        return pq.read_table(path).to_pylist()
    for attempt in range(4):
        try:
            fs = _fs()
            md = _file_meta(fs, rg["file"])
            with fs.open(rg["file"], block_size=1 << 20) as fh:
                tb = pq.ParquetFile(fh, metadata=md).read_row_group(rg["rg"], columns=COLUMNS)
            tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
            pq.write_table(tb, tmp, compression="zstd")
            tmp.replace(path)
            return tb.to_pylist()
        except Exception as e:  # network hiccups
            log.warning("row group read failed (%s rg %d): %s", name, rg["rg"], e)
            time.sleep(5 * (attempt + 1))
    return []


# ------------------------------------------------------------------ scanning

def _automaton(entity_names: dict[str, list[str]]):
    import ahocorasick

    A = ahocorasick.Automaton()
    keys: dict[str, set] = defaultdict(set)
    for q, names in entity_names.items():
        for n in names:
            k = norm(n)
            if not k:
                continue
            if is_word_script(k):
                if len(k.replace(" ", "")) < 5:
                    continue
            elif len(k) < 4:
                continue
            keys[k].add(q)
    for k, qs in keys.items():
        A.add_word(k, (k, tuple(sorted(qs)), is_word_script(k)))
    A.make_automaton()
    return A, len(keys)


def _bounded(t: str, s: int, e: int) -> bool:
    return (s == 0 or not t[s - 1].isalnum()) and (e >= len(t) or not t[e].isalnum())


_W: dict = {}  # per-process automaton for the scan workers


def _worker_init(entity_names):
    _W["A"] = _automaton(entity_names)[0]


def _scan_rows(A, rows):
    """[(row, {qid: (count, names)}, names_here)] for rows that mention any entity."""
    out = []
    for row in rows:
        t = norm(row["text"] or "")
        found: dict[str, list] = {}
        names_here = set()
        for end, (k, qs, wordy) in A.iter(t):
            if wordy and not _bounded(t, end - len(k) + 1, end + 1):
                continue
            names_here.add(k)
            for q in qs:
                f = found.setdefault(q, [0, set()])
                f[0] += 1
                f[1].add(k)
        if found:
            out.append((row, found, names_here))
    return out


def _scan_rowgroup(lang, rg):
    rows = load_rowgroup(lang, rg)
    return len(rows), _scan_rows(_W["A"], rows)


def scan(lang: str, entity_names: dict[str, list[str]], rows_budget: int, max_hits_per_entity: int,
         workers: int = 8, seed: int = 7) -> tuple[dict[str, list[dict]], dict]:
    """Rows of the FineWeb-2 subset that mention the entities. Returns ({qid: [hit]}, stats).

    hit: {"fineweb_id", "url", "dump", "date", "text", "count", "names"}; at most
    `max_hits_per_entity` rows per entity, those with the most mentions first. Names matching
    more than 3% of all scanned rows (one-word names only) are treated as common words and ignored.
    Row groups are scanned in `workers` processes (threads if processes are unavailable).
    """
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor

    A, n_keys = _automaton(entity_names)
    rgs = select_rowgroups(lang, rows_budget, seed)
    log.info("fineweb %s: scanning %d row groups (%d rows) for %d names of %d entities", lang, len(rgs),
             sum(r["rows"] for r in rgs), n_keys, len(entity_names))
    per_entity: dict[str, list] = defaultdict(list)
    name_rows: dict[str, int] = defaultdict(int)
    n_rows = 0
    # Only the rows with the most mentions are kept per entity while scanning (a min-heap of keep_k);
    # keeping every matching row (with its text) took ~50 GB for vie_Latn at 2M rows. keep_k leaves room
    # for rows that drop out after the generic-name filter below.
    keep_k = 4 * max_hits_per_entity
    seq = 0

    def collect(res):
        nonlocal n_rows, seq
        n, hits = res
        n_rows += n
        for row, found, names_here in hits:
            for k in names_here:
                name_rows[k] += 1
            for q, (count, names) in found.items():
                seq += 1
                h = per_entity[q]
                if len(h) < keep_k:
                    heapq.heappush(h, (count, seq, row, names))
                elif count > h[0][0]:
                    heapq.heapreplace(h, (count, seq, row, names))

    done = 0
    try:
        with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"), initializer=_worker_init,
                                 initargs=(entity_names,)) as ex:
            for res in ex.map(_scan_rowgroup, [lang] * len(rgs), rgs, chunksize=2):
                collect(res)
                done += 1
                if done % 50 == 0:
                    log.info("  fineweb %s: %d/%d row groups", lang, done, len(rgs))
    except Exception as e:  # e.g. no process support: fall back to threads
        log.warning("process pool failed (%s); scanning with threads", e)
        per_entity.clear(); name_rows.clear(); n_rows = 0
        with ThreadPoolExecutor(workers) as ex:
            for rows in ex.map(lambda rg: load_rowgroup(lang, rg), rgs):
                collect((len(rows), _scan_rows(A, rows)))
    # a one-word name found in > 3% of all rows is most likely a common word, not the entity
    generic = {k for k, c in name_rows.items()
               if n_rows and c / n_rows > 0.03 and (" " not in k if is_word_script(k) else len(k) < 6)}
    out = {}
    for q, lst in per_entity.items():
        good = []
        for count, _, row, names in lst:
            names = names - generic
            if names:
                good.append((count, row, names))
        good.sort(key=lambda x: -x[0])
        if good:
            out[q] = [{"fineweb_id": r["id"], "url": r["url"], "dump": r["dump"], "date": r["date"],
                       "text": r["text"], "count": c, "names": sorted(ns)} for c, r, ns in good[:max_hits_per_entity]]
    stats = {"rows_scanned": n_rows, "row_groups": len(rgs), "names": n_keys,
             "generic_names_dropped": len(generic), "entities_with_hits": len(out)}
    log.info("fineweb %s: %s", lang, stats)
    return out, stats


# ------------------------------------------------------------------ live re-fetch

_robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_robots_lock = threading.Lock()
_domain_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_domain_next: dict[str, float] = defaultdict(float)
_http_local = threading.local()


def _session():
    s = getattr(_http_local, "s", None)
    if s is None:
        s = requests.Session()
        s.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml",
                          "Accept-Language": "*"})
        _http_local.s = s
    return s


def _allowed(url: str) -> bool:
    p = urllib.parse.urlsplit(url)
    base = f"{p.scheme}://{p.netloc}"
    with _robots_lock:
        if base in _robots:
            rp = _robots[base]
            return True if rp is None else rp.can_fetch(USER_AGENT, url)
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = _session().get(base + "/robots.txt", timeout=10)
        if r.status_code >= 500:
            rp = False
        elif r.status_code >= 400:
            rp = None
        else:
            rp.parse(r.text.splitlines())
    except requests.RequestException:
        rp = None  # unreachable robots.txt: the page fetch itself will fail if the host is down
    with _robots_lock:
        _robots[base] = rp if rp is not False else None
    if rp is False:
        return False
    return True if rp is None else rp.can_fetch(USER_AGENT, url)


def fetch_live(url: str) -> dict:
    """Fetch a URL politely (robots.txt, 1 request/s per host) and extract its main text.

    Returns {"url", "final_url", "status", "text", "fetched_at", "error"} (cached on disk).
    """
    import trafilatura

    cdir = cache_dir("web")
    h = hashlib.sha1(url.encode()).hexdigest()
    path = cdir / h[:2] / f"{h}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as f:
            rec = json.load(f)
        rec.pop("html", None)
        return rec
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rec = {"url": url, "final_url": None, "status": None, "text": "", "title": None, "fetched_at": now, "error": None}
    html = None
    try:
        if not _allowed(url):
            rec["error"] = "robots"
        else:
            host = urllib.parse.urlsplit(url).netloc
            with _domain_locks[host]:
                wait = _domain_next[host] - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                try:
                    r = _session().get(url, timeout=20, stream=True, allow_redirects=True)
                    body = r.raw.read(3_000_000, decode_content=True)
                    r.close()
                finally:
                    _domain_next[host] = time.monotonic() + 1.0
            rec["status"] = r.status_code
            rec["final_url"] = r.url
            ctype = r.headers.get("Content-Type", "")
            if r.status_code == 200 and ("html" in ctype or not ctype):
                enc = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else None
                try:
                    html = body.decode(enc or "utf-8", errors="replace")
                except LookupError:
                    html = body.decode("utf-8", errors="replace")
                rec["text"] = trafilatura.extract(html, include_comments=False, include_tables=False,
                                                  favor_precision=False) or ""
                m = re.search(r"<title[^>]*>(.*?)</title>", html[:200000], re.S | re.I)
                if m:
                    import html as _html
                    rec["title"] = re.sub(r"\s+", " ", _html.unescape(m.group(1))).strip()[:300] or None
            elif r.status_code == 200:
                rec["error"] = f"content-type {ctype[:40]}"
    except Exception as e:  # DNS errors, TLS errors, timeouts, decoding problems ...
        rec["error"] = f"{type(e).__name__}: {str(e)[:150]}"
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump({**rec, "html": html}, f, ensure_ascii=False)
    tmp.replace(path)
    return rec


def prefetch(lang: str, rows_budget: int, seed: int = 17, workers: int = 16) -> dict:
    """Download (cache) the row groups that `scan(lang, ..., rows_budget, seed=seed)` will read,
    with `workers` parallel readers. Safe to run next to S2 (cache writes are atomic)."""
    rgs = select_rowgroups(lang, rows_budget, seed)
    t0, done, empty = time.time(), 0, 0
    with ThreadPoolExecutor(workers) as ex:
        for rows in ex.map(lambda rg: len(load_rowgroup(lang, rg)), rgs):
            done += 1
            empty += rows == 0
            if done % 100 == 0:
                log.info("prefetch %s: %d/%d row groups (%.2f/s, %d failed)", lang, done, len(rgs),
                         done / (time.time() - t0), empty)
    st = {"lang": lang, "row_groups": len(rgs), "failed": empty, "seconds": round(time.time() - t0)}
    log.info("prefetch done: %s", st)
    return st


def main(argv=None):
    """Prefetch FineWeb-2 row groups for a scale: python -m sea_v2.fineweb --scale full [--workers 16]"""
    import argparse

    from .config import LANGS, scale_cfg

    ap = argparse.ArgumentParser(description="prefetch FineWeb-2 row groups used by S2")
    ap.add_argument("--scale", choices=["pilot", "full"], required=True)
    ap.add_argument("--langs", nargs="*", default=LANGS)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--seed", type=int, default=17, help="must match the seed web_step passes to scan()")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpx2", "huggingface_hub", "urllib3", "fsspec"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    for lg in args.langs:
        prefetch(lg, scale_cfg(args.scale)["fineweb_rows_per_lang"], args.seed, args.workers)



def _shingles(text: str, k: int = 12) -> list[str]:
    t = norm(text).replace(" ", "")
    return [t[i:i + k] for i in range(0, max(0, len(t) - k + 1))]


def containment(crawl: str, live: str, sample: int = 3000) -> float:
    """Share of the crawl text's character 12-grams that occur in the live text."""
    a = _shingles(crawl)
    if not a or not live:
        return 0.0
    if len(a) > sample:
        step = len(a) / sample
        a = [a[int(i * step)] for i in range(sample)]
    b = set(_shingles(live))
    return sum(1 for s in a if s in b) / len(a)


if __name__ == "__main__":
    main()
