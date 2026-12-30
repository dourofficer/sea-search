"""Round-1 query rewriter: turns an input question into translations and single-fact sub-queries.

Uses the shared sea_search.llm client (disk cache, retries, concurrency slots, budget guard).
Variant 0 is always the unchanged original question; at most max_variants (default 10) are returned.
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

from ..io import append_jsonl, iter_jsonl
from .config import norm_lang, setup_llm

MODEL = "deepseek-v4.1-flash"
MAX_VARIANTS = 10
MAX_TOKENS = 4096
KINDS = ("translation", "subquery")

SYSTEM = """You rewrite a question into search queries for a web search engine. The queries are \
searched all at once and their results are merged, so together they must bring back every page \
needed to answer the question. You never answer the question.

Step 1. Find the local languages: for each person, place, organisation or work named in the \
question, the main language of the country it belongs to (for example Thai for a Thai \
politician, Indonesian for an Indonesian power plant, Vietnamese for a Vietnamese association). \
The pages that hold the answer are most often written in these languages, whatever the language \
of the question. Most questions have one local language; a question that names entities of two \
countries has two. If the question shows no country, the local language is the language of the \
question.

Step 2. Write the variants. There are two kinds.
- "translation": the whole question, with the same meaning, in a language other than the \
language of the question. Write one in each local language and one in English. Never write a \
translation in the language the question is already in.
- "subquery": a question that asks for one fact only, a strict part of the original. Use it \
when the question names several entities (one subquery per entity, asking for the property \
that the question compares or needs, in the local language of that entity) or when it chains \
several facts (one subquery for the first fact of the chain, the one that can be asked with \
the names given in the question). Write each subquery in the local language first, then in \
English if there is room. A question about a single fact of a single entity gets no subquery.

Rules.
- Do not paraphrase. Two variants in the same language must ask for different things. A \
variant that asks for the same thing as the whole question, in other words, is not a subquery.
- Do not add facts from memory. A variant must not contain a name, place, date or answer that \
is not in the question, even when you know it. For "Who governs the province where Mount X \
is?", the subquery is "Which province is Mount X in?"; a query that names the province is \
forbidden. The only addition allowed is the local form of a name that is in the question.
- Names: in a local-language variant, write each name the way local pages write it, in the \
local script and spelling (for example Thai script for a Thai person). If you are not sure of \
the local form, keep the name as it is in the question.
- Keep every constraint of the question (names, dates, numbers, places, qualifiers) with the \
same meaning. Do not replace a name by a related or more familiar one.
- Every variant is a natural question that a person would type, not a keyword list.
- At most {n} variants. Fewer is better when the question is simple.

Return JSON only:
{{"question_language": "<ISO 639-1 code>", "local_languages": ["<ISO 639-1 code>"], \
"variants": [{{"query": "...", "lang": "<ISO 639-1 code>", "kind": "translation" | "subquery"}}]}}"""


def parse_rewrite_response(query: str, res: dict, max_variants: int = MAX_VARIANTS) -> dict:
    """Validate and deduplicate raw rewriter JSON into the canonical variants dict."""
    qlang = res.get("question_language")
    variants = [{"query": query, "lang": qlang, "kind": "original"}]
    seen = {" ".join(query.split()).casefold()}
    translation_langs: set[str] = set()
    raw = res.get("variants")
    for v in raw if isinstance(raw, list) else []:
        if len(variants) >= max_variants:
            break
        if not isinstance(v, dict):
            continue
        q = " ".join(str(v.get("query") or "").split())
        kind, lang = v.get("kind"), v.get("lang")
        if not q or q.casefold() in seen or kind not in KINDS:
            continue
        if kind == "translation":
            nl = norm_lang(lang)
            if nl and (nl == norm_lang(qlang) or nl in translation_langs):
                continue
            if nl:
                translation_langs.add(nl)
        seen.add(q.casefold())
        variants.append({"query": q, "lang": lang, "kind": kind})
    return {
        "question_language": qlang,
        "local_languages": res.get("local_languages"),
        "variants": variants,
    }


def rewrite_query(query: str, *, max_variants: int = MAX_VARIANTS, model: str = MODEL) -> dict:
    """Rewrite one question into Round-1 search variants."""
    if max_variants < 1:
        raise ValueError("max_variants must be at least 1")
    llm = setup_llm()
    msgs = [
        {"role": "system", "content": SYSTEM.format(n=max(0, max_variants - 1))},
        {"role": "user", "content": "Question: " + query},
    ]
    r = llm.chat(
        model, msgs, max_tokens=MAX_TOKENS, temperature=0.0, json=True, reasoning="off",
        tag="rewrite", validate=lambda j: isinstance(j, dict),
    )
    parsed = r.get("parsed") if isinstance(r.get("parsed"), dict) else {}
    out = parse_rewrite_response(query, parsed, max_variants=max_variants)
    out["model"] = r.get("model_returned")
    out["usage"] = r.get("usage") or {}
    return out


def _load_done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    done = set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            done.add(json.loads(line)["id"])
        except (json.JSONDecodeError, KeyError, TypeError):
            print(f"{path}:{n}: unreadable line ignored", file=sys.stderr)
    return done


def rewrite_file(
    in_path: Path,
    out_path: Path,
    *,
    field: str = "question",
    max_variants: int = MAX_VARIANTS,
    workers: int = 6,
    max_usd: float | None = None,
) -> tuple[int, int]:
    """Resumable batch rewrite of a JSONL question file. Returns (processed, failed)."""
    llm = setup_llm()
    if max_usd is not None:
        llm.set_budget(max_usd)

    rows, seen_ids = [], set()
    for r in iter_jsonl(in_path):
        if r["id"] in seen_ids:
            continue
        seen_ids.add(r["id"])
        rows.append(r)

    done = _load_done_ids(out_path)
    todo = [r for r in rows if r["id"] not in done]
    print(f"[rewrite] {len(rows)} total, {len(done)} done, {len(todo)} to do -> {out_path}", flush=True)
    if not todo:
        return 0, 0

    lock = threading.Lock()

    def _one(r: dict):
        res = rewrite_query(r[field], max_variants=max_variants)
        append_jsonl(out_path, {"id": r["id"], "query": r[field], **res}, lock)
        return True

    try:
        results = llm.pmap(_one, todo, workers=workers, desc="rewrite")
    finally:
        if max_usd is not None:
            llm.set_budget(None)
    fails = sum(isinstance(x, Exception) for x in results)
    return len(todo), fails
