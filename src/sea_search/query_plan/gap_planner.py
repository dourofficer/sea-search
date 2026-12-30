"""Round-2 gap-query planner.

Given a question, its Round-1 queries, and the top-10 Round-1 documents ranked by Qwen3-Reranker-8B,
lists the facts needed to answer the question, marks each found (doc id + value) or missing,
and generates at most 4 targeted search queries for the missing facts only (substituting hop-1
entities discovered in the Round-1 documents). Strictly gold-free.
"""
from __future__ import annotations

import json
import re
import statistics
import time
from collections import Counter
from pathlib import Path

from ..io import iter_jsonl, read_jsonl, write_json, write_jsonl
from .config import (
    GAP_KIND,
    LANG_NAME,
    MAX_NEW_QUERIES,
    PLANNER_DOCS,
    PLANNER_DOC_CHARS,
    ROUND1_RESPONSES_DIR,
    ROUND1_RESPONSE_FILES,
    load_questions,
    load_rewrite_rows,
    norm_lang,
    selected_questions,
    setup_llm,
    target_langs,
    work_dir,
)
from .search_collect import REQUEST_KEYS

MODEL = "deepseek-v4.1-flash"
MAX_TOKENS = 2048
TEMPERATURE = 0.0
TAG = "gap_plan"

GAP_FILES = {"native": "test.gap.jsonl", "xlang": "test.xlang.gap.jsonl"}
REQUEST_FILES = {"native": "test.gap.requests.jsonl", "xlang": "test.xlang.gap.requests.jsonl"}

# Search languages accepted by the search-gpt engine; Filipino maps to "tl"; Brunei/VN fall back on region
ENGINE_LANGS = {"th", "id", "ms", "tl", "en", "zh", "fr", "de", "es", "it", "ar"}
SEARCH_LANG_ALIAS = {"fil": "tl"}
REGION_FALLBACK = {"bn": "my", "vn": "sg"}

SYSTEM = """You plan one extra round of web searches for a question. The question was already searched with the \
round-1 queries listed in the message, and the documents shown are the best ones those searches returned. Your job: \
find which facts needed to answer the question are still missing from these documents, and write new search queries \
for the missing facts only. You never answer the question, and you never use your own knowledge of the answer.

Step 1. List the facts needed to answer the question, in order. A fact is one value about one entity (a date, a \
number, a name, a place). A question that chains facts ("when was the founder of the company that built X born?") \
needs one fact per link: the first fact can be asked with the names in the question, and each later fact is about \
the entity that an earlier fact gives. A question that compares or relates several entities needs the same fact for \
each entity (the comparison or the arithmetic itself is not a fact). Most questions need 1 to 3 facts.

Step 2. For each fact, decide whether the documents state it.
- "found": a document states it explicitly. Give the document id (for example "D3") and the value as the document \
writes it, short.
- "missing": no document states it; or the documents only hint at it, or state it for a different entity, or \
disagree with no clear answer. A fact about an entity that a missing earlier fact would give is missing too.
Judge only from the documents. Never mark a fact found because you know it.

Step 3. For each missing fact, write new search queries.
- When an earlier fact is found, put its value into the query for the later fact: name the entity or value the \
document gives instead of repeating the description in the question. Example: for "When was the founder of the \
company that built Bridge X born?", if a document says Company Y built Bridge X, ask "Who founded Company Y?", not \
"Who founded the company that built Bridge X?".
- When an earlier fact of a chain is missing, write queries for that earliest missing fact only. A later fact whose \
entity is not yet known from the question or the documents gets no query (naming that entity would mean guessing \
it). Facts that do not depend on each other (for example the dates of two different entities) each get queries.
- Languages: use only the codes under "Allowed query languages". For each missing fact write one query in the first \
listed language (the language of the country the question is about) and one in English. Use another allowed \
language only for a fact about an entity of that language's country. In each language, write names the way pages in \
that language write them (local script and spelling), taking them from the question or the documents.
- New queries only: never repeat a round-1 query or reword it slightly. A new query asks for something the round-1 \
queries did not ask, or asks it with an entity or value that is now known from the documents.
- Do not add names, dates or values from memory: every name, date or value in a query must appear in the question \
or the documents.
- Each query is a short, natural search query for one fact, as a person would type it.
- At most 4 queries in total. If the missing facts need more, cover the earliest missing facts first.
- If no fact is missing, write no queries.

Return JSON only:
{"facts": [{"fact": 1, "need": "<the fact, in English, short>", "status": "found" or "missing", \
"doc": "<document id, or null>", "value": "<value as in the document, or null>"}], \
"queries": [{"fact": <number of the missing fact>, "lang": "<allowed code>", "query": "..."}]}"""


def clean_text(t: str) -> str:
    t = re.sub(r"[ \t\r\f\v]+", " ", t or "")
    return re.sub(r"\s*\n\s*", "\n", t).strip()


def planner_input(question: dict, rewrite_row: dict, pool_row: dict, top_keys: list[str]) -> dict:
    """Build gold-free planner input reading ONLY question['query'] and question['country']."""
    docs = {d["key"]: d for d in pool_row["docs"]}
    shown = []
    for i, k in enumerate(top_keys[:PLANNER_DOCS], 1):
        d = docs[k]
        shown.append({
            "doc_id": f"D{i}",
            "key": k,
            "title": clean_text(d.get("title") or "")[:300],
            "url": d.get("url") or "",
            "text": clean_text(d.get("text") or "")[:PLANNER_DOC_CHARS],
        })
    return {
        "question": question["query"],
        "allowed_langs": target_langs(question["country"], rewrite_row.get("local_languages")),
        "round1": [{"lang": norm_lang(v["lang"]), "query": v["query"]} for v in rewrite_row["variants"]],
        "docs": shown,
    }


def planner_messages(inp: dict) -> list[dict]:
    langs = ", ".join(f"{l} ({LANG_NAME.get(l, l)})" for l in inp["allowed_langs"])
    r1 = "\n".join(f"- [{v['lang']}] {v['query']}" for v in inp["round1"])
    docs = "\n\n".join(
        f"[{d['doc_id']}] Title: {d['title'] or 'Unknown'}\nURL: {d['url'] or 'Unknown'}\nText: {d['text']}"
        for d in inp["docs"]
    )
    user = (
        f"Question: {inp['question']}\n\nAllowed query languages: {langs}\n\n"
        f"Round-1 queries (already searched):\n{r1}\n\n"
        f"Documents (the best {len(inp['docs'])} of the round-1 results):\n\n{docs}"
    )
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def valid_output(p) -> bool:
    if not isinstance(p, dict) or not isinstance(p.get("facts"), list) or not p["facts"]:
        return False
    if not isinstance(p.get("queries", []), list):
        return False
    for f in p["facts"]:
        if not isinstance(f, dict) or str(f.get("status", "")).strip().lower() not in ("found", "missing"):
            return False
    return all(isinstance(q, dict) and isinstance(q.get("query"), str) for q in p.get("queries", []))


def norm_query(s: str) -> str:
    s = " ".join((s or "").split()).casefold()
    return re.sub(r"[\s?？.。!！]+$", "", s)


def _int(x) -> int | None:
    try:
        return int(str(x).strip().lstrip("Ff").split()[0])
    except Exception:
        return None


def postprocess(parsed: dict, inp: dict, max_q: int = MAX_NEW_QUERIES) -> dict:
    """Normalize planner JSON and filter invalid, duplicate, out-of-language, found-fact, or over-cap queries."""
    doc_ids = {d["doc_id"] for d in inp["docs"]}
    facts = []
    for i, f in enumerate(parsed.get("facts") or [], 1):
        st = str(f.get("status", "")).strip().lower()
        doc = f.get("doc")
        doc = str(doc).strip().upper() if doc not in (None, "", "null") else None
        facts.append({
            "fact": _int(f.get("fact")) or i,
            "need": f.get("need"),
            "status": st,
            "doc": doc,
            "doc_known": doc in doc_ids if doc else None,
            "value": f.get("value") if st == "found" else None,
        })
    missing = {f["fact"] for f in facts if f["status"] == "missing"}
    seen = {norm_query(v["query"]) for v in inp["round1"]}
    allowed = set(inp["allowed_langs"])
    kept, dropped = [], []
    for q in parsed.get("queries") or []:
        text = " ".join(str(q.get("query") or "").split())
        lang = norm_lang(str(q.get("lang") or ""))
        row = {"fact": _int(q.get("fact")), "lang": lang, "query": text}
        if not missing:
            reason = "nothing_missing"
        elif not text:
            reason = "empty"
        elif lang not in allowed:
            reason = "lang_not_allowed"
        elif norm_query(text) in seen:
            reason = "repeat"
        elif row["fact"] is not None and row["fact"] not in missing:
            reason = "fact_found"
        elif len(kept) >= max_q:
            reason = "over_cap"
        else:
            reason = None
        if reason:
            dropped.append({**row, "reason": reason})
        else:
            seen.add(norm_query(text))
            kept.append(row)
    return {"facts": facts, "n_missing": len(missing), "queries": kept, "dropped": dropped}


def search_request(
    qid: str,
    src_id: str | None,
    country: str,
    variant_index: int,
    kind: str,
    query: str,
    lang: str,
) -> dict:
    """Build one canonical search request row using Round 1's language/region mapping."""
    sl = norm_lang(lang) if lang else lang
    eng = SEARCH_LANG_ALIAS.get(sl, sl)
    lang_fb = eng not in ENGINE_LANGS
    reg = country.lower()
    return {
        "query_id": f"{qid}:{variant_index:02d}",
        "question_id": qid,
        "source_question_id": src_id or qid,
        "variant_index": variant_index,
        "kind": kind,
        "query": query,
        "source_lang": lang,
        "source_country": country,
        "source_sregion": reg,
        "sregion": REGION_FALLBACK.get(reg, reg),
        "language_fallback": lang_fb,
        "region_fallback": reg in REGION_FALLBACK,
        "lang": "en" if lang_fb else eng,
    }


def gap_row(rewrite_row: dict, plan: dict) -> dict:
    return {
        "id": rewrite_row["id"],
        "query": rewrite_row["query"],
        "question_language": rewrite_row.get("question_language"),
        "local_languages": rewrite_row.get("local_languages"),
        "variants": [
            {"query": q["query"], "lang": q["lang"], "kind": GAP_KIND, "variant_index": q["variant_index"]}
            for q in plan["queries"]
        ],
        "model": plan.get("model_returned"),
        "usage": plan.get("usage"),
    }


def check_request_mapping(
    questions: list[dict] | None = None,
    rewrites: dict[str, dict] | None = None,
    responses_dir: Path | None = None,
) -> dict:
    """Verify search_request() reproduces every in-scope Round-1 response request header."""
    qs = {q["id"]: q for q in (questions if questions is not None else load_questions())}
    rw = rewrites if rewrites is not None else load_rewrite_rows()
    rdir = Path(responses_dir) if responses_dir else ROUND1_RESPONSES_DIR
    n = bad = 0
    examples = []
    for fn in ROUND1_RESPONSE_FILES:
        for r in iter_jsonl(rdir / fn):
            q = qs.get(r["question_id"])
            if q is None:
                continue
            v = rw[q["id"]]["variants"][r["variant_index"]]
            lang = q["lang"] if v["kind"] == "original" else v["lang"]
            mine = search_request(q["id"], q["src_id"], q["country"], r["variant_index"], v["kind"], v["query"], lang)
            theirs = {k: r[k] for k in REQUEST_KEYS}
            n += 1
            if mine != theirs:
                bad += 1
                if len(examples) < 5:
                    examples.append({"ours": mine, "round1": theirs})
    return {"rows_checked": n, "mismatches": bad, "examples": examples}


def plan_gap_queries(
    question: str,
    country: str,
    round1_variants: list[dict],
    top_docs: list[dict],
    *,
    local_languages: list[str] | None = None,
    max_queries: int = MAX_NEW_QUERIES,
) -> dict:
    """Single-question API: run the gap planner on one question and its Round-1 top-10 docs."""
    llm = setup_llm()
    shown = [
        {
            "doc_id": f"D{i}",
            "key": d.get("key", f"doc{i}"),
            "title": clean_text(d.get("title") or "")[:300],
            "url": d.get("url") or "",
            "text": clean_text(d.get("text") or "")[:PLANNER_DOC_CHARS],
        }
        for i, d in enumerate(top_docs[:PLANNER_DOCS], 1)
    ]
    inp = {
        "question": question,
        "allowed_langs": target_langs(country, local_languages),
        "round1": [{"lang": norm_lang(v.get("lang")), "query": v["query"]} for v in round1_variants],
        "docs": shown,
    }
    res = llm.chat(
        MODEL, planner_messages(inp), max_tokens=MAX_TOKENS, temperature=TEMPERATURE,
        json=True, tag=TAG, reasoning="off", validate=valid_output, resample=2,
    )
    if not res.get("valid"):
        return {"valid": False, "facts": [], "n_missing": None, "queries": [], "dropped": [], "raw": res.get("content")}
    pp = postprocess(res["parsed"], inp, max_q=max_queries)
    return {"valid": True, **pp, "docs": shown, "model_returned": res.get("model_returned"), "usage": res.get("usage")}


def run_planner(
    *,
    smoke: bool | None = None,
    out_root: Path | None = None,
    max_usd: float | None = 7.5,
    r1_size: str = "8B",
) -> dict:
    """Batch Round-2 gap planner over Round-1 top-10 reranked documents."""
    llm = setup_llm()
    out = work_dir(smoke, out_root)
    qs = selected_questions(smoke=smoke)
    rewrites = load_rewrite_rows()
    cfg = {r["id"]: r["configs"][f"rerank_{r1_size}@10"] for r in read_jsonl(out / "round1" / "configs" / "configs.jsonl")}
    want = {q["id"] for q in qs}
    pools = {r["id"]: r for r in iter_jsonl(out / "round1" / "pool" / "pools.jsonl") if r["id"] in want}

    items = [{"q": q, "rw": rewrites[q["id"]], "inp": planner_input(q, rewrites[q["id"]], pools[q["id"]], cfg[q["id"]])}
             for q in qs]

    if max_usd is not None:
        llm.set_budget(max_usd)
    t0 = time.time()
    try:
        raw_results = llm.pmap(
            lambda it: llm.chat(
                MODEL, planner_messages(it["inp"]), max_tokens=MAX_TOKENS, temperature=TEMPERATURE,
                json=True, tag=TAG, reasoning="off", validate=valid_output, resample=2,
            ),
            items, desc="gap_plan",
        )
    finally:
        if max_usd is not None:
            llm.set_budget(None)

    rows = []
    for it, res in zip(items, raw_results):
        q, rw, inp = it["q"], it["rw"], it["inp"]
        base = {
            "id": q["id"], "set": q["set"], "lang": q["lang"], "country": q["country"],
            "op": q["op"], "tier": q["tier"], "allowed_langs": inp["allowed_langs"],
            "n_round1": len(rw["variants"]),
            "docs": [{"doc_id": d["doc_id"], "key": d["key"], "url": d["url"]} for d in inp["docs"]],
        }
        if isinstance(res, Exception) or not res.get("valid"):
            err = str(res) if isinstance(res, Exception) else "invalid planner JSON after resamples"
            rows.append({**base, "valid": False, "error": err, "facts": [], "n_missing": None,
                         "queries": [], "dropped": [], "raw": None if isinstance(res, Exception) else res.get("content")})
        else:
            pp = postprocess(res["parsed"], inp)
            start = len(rw["variants"])
            for i, qq in enumerate(pp["queries"]):
                qq["variant_index"] = start + i
            rows.append({**base, "valid": True, **pp, "raw": res["parsed"],
                         "model_returned": res.get("model_returned"), "usage": res.get("usage"),
                         "cached": res.get("cached"), "resamples": res.get("resamples"),
                         "finish_reason": res.get("finish_reason")})

    gap_dir = out / "round2" / "gap_queries"
    gap_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(gap_dir / "planner.jsonl", rows)

    by_id = {r["id"]: r for r in rows}
    qmeta = {q["id"]: q for q in qs}
    counts = {}
    for st in ("native", "xlang"):
        order = [rid for rid, rw in rewrites.items() if rw["_set"] == st and rid in by_id]
        gap_rows_out, req_rows_out = [], []
        for rid in order:
            p = by_id[rid]
            if not p["queries"]:
                continue
            gap_rows_out.append(gap_row(rewrites[rid], p))
            q = qmeta[rid]
            for qq in p["queries"]:
                req_rows_out.append(search_request(rid, q["src_id"], q["country"], qq["variant_index"],
                                                   GAP_KIND, qq["query"], qq["lang"]))
        write_jsonl(gap_dir / GAP_FILES[st], gap_rows_out)
        write_jsonl(gap_dir / REQUEST_FILES[st], req_rows_out)
        counts[st] = {"questions_with_queries": len(gap_rows_out), "requests": len(req_rows_out)}

    nq = [len(r["queries"]) for r in rows]
    stats = {
        "questions": len(rows),
        "valid": sum(r["valid"] for r in rows),
        "new_queries": sum(nq),
        "new_queries_mean": round(statistics.mean(nq), 3) if nq else 0.0,
        "questions_zero_queries": sum(1 for n in nq if n == 0),
        "query_langs": dict(Counter(qq["lang"] for r in rows for qq in r["queries"]).most_common()),
        "dropped": dict(Counter(d["reason"] for r in rows for d in r["dropped"]).most_common()),
        "wall_s": round(time.time() - t0, 1),
        "files": counts,
    }
    write_json(gap_dir / "stats.json", stats)
    return stats
