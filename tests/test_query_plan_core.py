"""Unit tests for the refactored two-round query planning pipeline (no API calls, no GPU)."""
from __future__ import annotations

import json

import pytest

from sea_search import llm
from sea_search.query_plan import (
    answer_prompt,
    config,
    evaluate,
    extract_pool,
    gap_planner,
    metrics,
    report,
    rerank,
    rewrite,
    search_collect,
    select_docs,
)


@pytest.fixture(autouse=True)
def no_api(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("unexpected LLM call")
    monkeypatch.setattr(llm, "_get_client", boom)
    monkeypatch.setenv("SEA_LLM_CACHE_ONLY", "1")


# ------------------------------------------------------------------ rewrite parsing
def test_parse_rewrite_dedup_and_translation_rules():
    raw = {
        "question_language": "en",
        "local_languages": ["th"],
        "variants": [
            {"query": "Who founded Thai Rak Thai?", "lang": "en", "kind": "translation"},  # dup of original
            {"query": "Who created Thai Rak Thai?", "lang": "en", "kind": "translation"},  # same lang as question
            {"query": "ใครเป็นผู้ก่อตั้งพรรคไทยรักไทย", "lang": "th", "kind": "translation"},
            {"query": "ใครก่อตั้งพรรคไทยรักไทย", "lang": "th", "kind": "translation"},  # second th translation dropped
            {"query": "Thai Rak Thai founder", "lang": "en", "kind": "subquery"},
            {"query": "bad kind", "lang": "en", "kind": "other"},
        ],
    }
    out = rewrite.parse_rewrite_response("Who founded Thai Rak Thai?", raw)
    assert out["variants"][0] == {"query": "Who founded Thai Rak Thai?", "lang": "en", "kind": "original"}
    assert len(out["variants"]) == 3
    assert [v["kind"] for v in out["variants"]] == ["original", "translation", "subquery"]


# ------------------------------------------------------------------ pooling & Round-2 merge
def _doc(rank, url, text="text", title="t"):
    return {"rank": rank, "url": url, "title": title, "text": text, "is_full_content": True}


def _vrow(i, kind, docs, status="ok"):
    return {"variant_index": i, "kind": kind, "status": status, "docs": docs if status == "ok" else []}


def test_norm_url_and_pool_dedup():
    assert extract_pool.norm_url("https://www.Example.com/a/") == extract_pool.norm_url("http://example.com/a#frag")
    assert extract_pool.norm_url("https://example.com/a?x=1") != extract_pool.norm_url("https://example.com/a?x=2")

    rows = [
        _vrow(0, "original", [_doc(1, "https://b.com"), _doc(3, "https://www.a.com/x/", "orig-A")]),
        _vrow(1, "translation", [_doc(1, "http://a.com/x", "trans-A")]),
    ]
    docs, orig = extract_pool.pool_question(rows)
    assert orig == ["ub.com", "ua.com/x"]
    a = next(d for d in docs if d["key"] == "ua.com/x")
    assert a["text"] == "orig-A" and a["best_rank"] == 1 and a["best_rank_variant"] == 1
    assert a["n_texts"] == 2


def test_merge_round2_pool_preserves_round1_text():
    v1 = [
        _vrow(0, "original", [_doc(1, "https://a.com/x", "A orig")]),
        _vrow(1, "translation", [_doc(3, "https://b.com", "B r1")]),
    ]
    r1_docs, orig = extract_pool.pool_question(v1)
    r1_pool = {"id": "q", "docs": r1_docs, "original_keys": orig, "variants": [{}, {}]}

    v2 = [
        _vrow(2, "gap", [_doc(1, "https://www.b.com/", "B r2"), _doc(2, "https://c.com", "C")]),
        _vrow(3, "gap", [_doc(1, "http://c.com/", "C other")]),
    ]
    docs, cnt = extract_pool.merge_round2_pool(r1_pool, v1, v2)
    by = {d["key"]: d for d in docs}
    assert set(by) == {"ua.com/x", "ub.com", "uc.com"}
    assert by["ub.com"]["text"] == "B r1" and not by["ub.com"]["new_in_round2"]
    assert by["uc.com"]["new_in_round2"] and by["uc.com"]["text"] == "C other"
    assert cnt["r1_docs_text_would_change"] == 1
    assert cnt["r1_docs_returned_again_in_round2"] == 1


def test_join_round2_responses_validation():
    planner = [{"id": "q", "queries": [{"variant_index": 3, "query": "x?", "lang": "en"}]}]
    ok = {
        "query_id": "q:03", "question_id": "q", "variant_index": 3, "query": "x?", "status": "ok",
        "candidates": [{"rank": 1, "url": "u", "title": "", "text": "t", "is_full_content": True}],
    }
    assert extract_pool.join_round2_responses(planner, [ok])["q"][0]["docs"][0]["url"] == "u"
    with pytest.raises(extract_pool.JoinError):
        extract_pool.join_round2_responses(planner, [{**ok, "query": "y?"}])
    with pytest.raises(extract_pool.JoinError):
        extract_pool.join_round2_responses(planner, [])


# ------------------------------------------------------------------ search conversion
def test_normalize_candidates_and_errors():
    req = {k: "x" for k in search_collect.REQUEST_KEYS}
    r = search_collect.normalize_response_row({
        **req, "status": "error", "error": "RuntimeError: search-gpt returned HTTP 503.", "candidates": None,
    })
    assert (r["status"], r["http_status"], r["candidates"]) == ("error", 503, None)

    r_schema = search_collect.normalize_response_row({
        **req, "status": "error", "error": "Missing results.webreader_candidates", "candidates": None,
    })
    assert (r_schema["status"], r_schema["http_status"]) == (search_collect.SCHEMA_STATUS, 200)

    raw = [{"content": "c", "extra_info": {"is_full_content": "true"}}, {"url": "u", "title": None}] * 3
    cands = search_collect.normalize_candidates(raw)
    assert len(cands) == 5 and [c["rank"] for c in cands] == [1, 2, 3, 4, 5]
    assert cands[0] == {"rank": 1, "url": "", "title": "", "text": "c", "text_source": "content", "is_full_content": True}
    assert cands[1] == {"rank": 2, "url": "u", "title": "", "text": "", "text_source": None, "is_full_content": False}


def test_convert_matches_round1_format():
    r1_file = config.ROUND1_RESPONSES_DIR / "rewrites" / "test.variants.jsonl"
    if not r1_file.exists():
        pytest.skip("Round-1 response file not present")
    with r1_file.open(encoding="utf-8") as f:
        line = next(f).rstrip("\n")
    row = json.loads(line)
    raw_cands = [
        {"url": c["url"], "title": c["title"], "content": "snippet",
         "extra_info": {"raw_content": c["text"], "is_full_content": c["is_full_content"]}}
        for c in (row["candidates"] or [])
    ]
    raw = {**{k: row[k] for k in search_collect.REQUEST_KEYS}, "status": row["status"], "error": None, "candidates": raw_cands}
    conv = search_collect.normalize_response_row(raw)
    assert json.dumps(conv, ensure_ascii=False, separators=(",", ":")) == line


# ------------------------------------------------------------------ gap planner
class _Watch(dict):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.read: set[str] = set()

    def __getitem__(self, k):
        self.read.add(k)
        return super().__getitem__(k)

    def get(self, k, default=None):
        self.read.add(k)
        return super().get(k, default)


def _fake_planner_inputs():
    sentinel = "ZZGOLDZZ"
    q = _Watch({
        "query": "Siapa gubernur provinsi tempat Gunung X berada?",
        "country": "ID", "lang": "id", "op": "bridge", "tier": "T2",
        "answer": sentinel + "ans", "facts": [{"answer": sentinel}],
    })
    rw = {
        "id": "x", "query": q["query"], "question_language": "id", "local_languages": ["id", "th", "ja"],
        "variants": [
            {"query": q["query"], "lang": "id", "kind": "original"},
            {"query": "Who is the governor of the province where Mount X is?", "lang": "en", "kind": "translation"},
        ],
    }
    docs = [{"key": f"k{i}", "url": f"https://site{i}.example/p", "title": f"Title {i}", "text": "word " * 500}
            for i in range(12)]
    pool = {"id": "x", "docs": docs}
    keys = [f"k{i}" for i in reversed(range(12))]
    q.read.clear()
    return q, rw, pool, keys, sentinel


def test_gap_planner_gold_isolation_and_postprocess():
    q, rw, pool, keys, sentinel = _fake_planner_inputs()
    inp = gap_planner.planner_input(q, rw, pool, keys)
    assert q.read <= {"query", "country"}
    assert sentinel not in json.dumps(gap_planner.planner_messages(inp))
    assert inp["allowed_langs"] == ["id", "th", "en"]
    assert len(inp["docs"]) == 10

    parsed = {
        "facts": [
            {"fact": 1, "need": "province", "status": "found", "doc": "d2", "value": "Jawa Barat"},
            {"fact": 2, "need": "governor", "status": "missing", "doc": None, "value": None},
        ],
        "queries": [
            {"fact": 2, "lang": "id", "query": "Siapa gubernur Jawa Barat?"},
            {"fact": 2, "lang": "en", "query": "Who is the governor of West Java?"},
            {"fact": 2, "lang": "en", "query": "who is the governor of west java"},  # dup
            {"fact": 1, "lang": "en", "query": "Province of Mount X"},  # found
            {"fact": 2, "lang": "ja", "query": "西ジャワ州知事"},  # disallowed lang
            {"fact": 2, "lang": "th", "query": "ผู้ว่าการชวาตะวันตก"},
            {"fact": 2, "lang": "en", "query": "West Java governor name"},
            {"fact": 2, "lang": "en", "query": "Extra over cap query"},
        ],
    }
    out = gap_planner.postprocess(parsed, inp)
    assert out["n_missing"] == 1
    assert out["facts"][0]["doc"] == "D2" and out["facts"][0]["doc_known"] is True
    assert len(out["queries"]) == 4
    assert [d["reason"] for d in out["dropped"]] == ["repeat", "fact_found", "lang_not_allowed", "over_cap"]


def test_search_request_reproduces_all_round1_headers():
    if not (config.ROUND1_RESPONSES_DIR / "rewrites" / "test.variants.jsonl").exists():
        pytest.skip("Round-1 search responses not present (gitignored; download separately)")
    res = gap_planner.check_request_mapping()
    assert res["rows_checked"] == 8096
    assert res["mismatches"] == 0


# ------------------------------------------------------------------ rerank & selection (V0–V3)
def test_rank_docs_and_selection_variants():
    docs = [{"key": k} for k in "abcdefg"]
    sc = {"a": [0, 1.0], "b": [0, 3.0], "c": [0, 3.0], "d": [0, -1], "e": [0, 0], "f": [0, 2], "g": [0, 5]}
    assert rerank.rank_docs(docs, sc) == ["g", "b", "c", "f", "a", "e", "d"]

    v0 = ["a", "b", "c", "d", "e", "n1", "f", "n2", "n3"]
    r1 = ["a", "b", "c", "d", "e", "f"]
    b = ["n2", "n1", "c", "n3"]

    assert select_docs.select_v1b(r1, b, v0) == ["a", "b", "c", "n1", "n2"]
    assert select_docs.select_v2(b, v0) == ["a", "b", "c", "n1", "n2"]
    assert select_docs.select_v2(["c"], v0) == ["a", "b", "c", "d", "e"]

    v1a_out = select_docs.select_v1a(r1, b, v0)
    assert set(v1a_out) == {"c", "a", "n2", "b", "n1"} and v1a_out == select_docs.order_by_v0(v1a_out, v0)

    v3_out = select_docs.select_v3(["a", "a", "d"], [{"a": 5.0, "n3": 2.0, "n1": 1.0}], v0)
    assert set(v3_out) == {"a", "d", "n3", "b", "c"}
    v3_cap = select_docs.select_v3(["f", "e", "d", "c", "b"], [{"n1": 1.0}, {"n2": 3.0}], v0)
    assert set(v3_cap) == {"n1", "n2", "f", "e", "d"}


# ------------------------------------------------------------------ prompt, metrics, report
def test_answer_prompt_and_metrics():
    p = {
        "id": "q", "country": "TH", "lang": "th", "query": "Q?",
        "variants": [{"query": "Q?"}, {"query": "round one query"}],
        "round2_variants": [{"query": "GAP QUERY TEXT"}],
        "docs": [{"key": "k", "url": "https://x.org/a", "title": "T", "text": "body"}],
    }
    msgs = evaluate.build_answer_messages(p, ["k"])
    assert len(msgs) == 2
    assert "Thailand" in msgs[0]["content"]
    assert "round one query" in msgs[1]["content"] and "GAP QUERY TEXT" not in msgs[1]["content"]

    s = report.merge_support({"1": ["a"], "2": []}, {"support": {"1": ["a", "n"], "2": ["m"]}})
    assert metrics.coverage(s, ["m"]) == (1, 2, False)
    assert metrics.coverage(s, ["n", "m"]) == (2, 2, True)
    assert 0.0 <= metrics.mcnemar_exact(10, 2) <= 1.0
    diff, lo, hi = metrics.paired_bootstrap([1.0, 1.0, 0.0, 1.0], [0.0, 0.0, 0.0, 1.0], ["c1", "c1", "c2", "c3"], n_boot=500)
    assert lo <= diff <= hi
