"""Offline smoke & integration tests verifying handover assets, imports, GlotLID, CLIs, and end-to-end workflows."""
from __future__ import annotations

import importlib
import json
import pkgutil
import subprocess
import sys

import pytest

import sea_search
from sea_search import io, llm, paths
from sea_search.data_gen import langid, prompts
from sea_search.query_plan import (
    config,
    evaluate,
    extract_pool,
    gap_planner,
    report,
    rerank,
    rewrite,
    search_client,
    select_docs,
)


def test_all_modules_import_cleanly():
    modules = [m.name for m in pkgutil.walk_packages(sea_search.__path__, prefix="sea_search.")]
    assert len(modules) >= 35
    for name in modules:
        importlib.import_module(name)


def test_handover_assets_and_criteria_present():
    assert paths.GLOTLID_MODEL.exists(), f"Missing GlotLID model at {paths.GLOTLID_MODEL}"
    for name in ("1_hop.md", "2_hop.md", "3_hop.md", "in_lang.md", "out_lang.md"):
        assert len(prompts.criteria_text(name)) > 100
    assert (paths.QUERIES_DIR / "test.jsonl").exists()
    assert (paths.QUERIES_DIR / "test.xlang.jsonl").exists()
    assert (paths.REWRITES_DIR / "test.variants.jsonl").exists()
    assert (paths.ROUND2_QUERIES_DIR / "planner.jsonl").exists()


def test_glotlid_detects_all_target_languages():
    samples = {
        "th": "ประเทศไทยตั้งอยู่ในภูมิภาคเอเชียตะวันออกเฉียงใต้และมีเมืองหลวงคือกรุงเทพมหานคร",
        "id": "Indonesia adalah negara kepulauan terbesar di dunia yang terletak di Asia Tenggara.",
        "vi": "Việt Nam là một quốc gia nằm ở phía đông bán đảo Đông Dương thuộc khu vực Đông Nam Á.",
        "ms": "Malaysia ialah sebuah negara persekutuan yang terletak di Asia Tenggara dengan ibu negara Kuala Lumpur.",
        "fil": "Ang Pilipinas ay isang kapuluang bansa sa Timog-Silangang Asya na ang kabisera ay Maynila.",
        "en": "Singapore is an island city-state in maritime Southeast Asia.",
    }
    for want, txt in samples.items():
        got, score = langid.detect(txt)
        assert got == want, f"GlotLID mismatch for {want}: got {got} ({score})"


def test_full_offline_query_plan_pipeline_smoke(tmp_path):
    qs = config.load_questions()
    assert len(qs) == 1371
    if not (paths.ROUND1_RESPONSES_DIR / "rewrites" / "test.variants.jsonl").exists():
        pytest.skip("Round-1/2 search responses not present (gitignored; download separately)")

    r1_stats = extract_pool.run_round1_extract_and_pool(smoke=True, out_root=tmp_path)
    assert r1_stats["questions"] == 20 and r1_stats["total_pooled_docs"] > 0

    out = config.work_dir(True, tmp_path)
    r1_pools = io.read_jsonl(out / "round1" / "pool" / "pools.jsonl")
    r1_rr = [
        {
            "id": p["id"],
            "model": "mock-8B",
            "scores": (sc := {d["key"]: [0.9 - 0.01 * i, 2.0 - 0.1 * i] for i, d in enumerate(p["docs"])}),
            "ranking": rerank.rank_docs(p["docs"], sc),
        }
        for p in r1_pools
    ]
    io.write_jsonl(out / "round1" / "rerank" / "8B.jsonl", r1_rr)

    c1_stats = select_docs.run_round1_configs(sizes=("8B",), smoke=True, out_root=tmp_path)
    assert c1_stats["questions"] == 20

    smoke_ids = {p["id"] for p in r1_pools}
    real_planner = [r for r in io.read_jsonl(paths.ROUND2_QUERIES_DIR / "planner.jsonl") if r["id"] in smoke_ids]
    io.write_jsonl(out / "round2" / "gap_queries" / "planner.jsonl", real_planner)

    r2_stats = extract_pool.run_round2_pool(smoke=True, out_root=tmp_path)
    assert r2_stats["questions"] == 20
    assert r2_stats["pool_size_r12_mean"] >= r2_stats["pool_size_r1_mean"]

    r2_pools = io.read_jsonl(out / "round2" / "pool" / "pools.jsonl")
    r2_shard = [
        {"id": p["id"], "model": "mock-8B", "scores": {d["key"]: [0.95, 3.5] for d in p["docs"] if d["new_in_round2"]}}
        for p in r2_pools
        if any(d["new_in_round2"] for d in p["docs"])
    ]
    io.write_jsonl(out / "round2" / "rerank" / "8B_new.shard0of1.jsonl", r2_shard)
    m2 = rerank.merge_round2_rerank(size="8B", nshards=1, smoke=True, out_root=tmp_path)
    assert m2["questions"] == 20

    gp = select_docs.build_gap_pairs(smoke=True, out_root=tmp_path)
    assert gp["pairs"] > 0
    pairs_rows = io.read_jsonl(out / "round2" / "selection" / "pairs.jsonl")
    gap_shard = [
        {"id": r["id"], "scores": [[x["key"], x["variant_index"], 0.85, 2.5] for x in r["pairs"]]}
        for r in pairs_rows
    ]
    io.write_jsonl(out / "round2" / "selection" / "gap8B.shard0of1.jsonl", gap_shard)
    mg = rerank.merge_gap_scores(size="8B", nshards=1, smoke=True, out_root=tmp_path)
    assert mg["pairs"] == gp["pairs"]

    vrows = select_docs.build_selection_variants(smoke=True, out_root=tmp_path)
    assert len(vrows) == 20

    gold = config.load_gold()
    f1, f2, j1, j2, j3 = [], [], [], [], []
    for p in r2_pools:
        qid = p["id"]
        n_f = len(gold[qid]["facts"])
        first_key = p["docs"][0]["key"]
        f1.append({"id": qid, "support": {str(i): [first_key] for i in range(1, n_f + 1)}, "evidence": {str(i): {} for i in range(1, n_f + 1)}})
        f2.append({"id": qid, "support": {str(i): [] for i in range(1, n_f + 1)}, "evidence": {str(i): {} for i in range(1, n_f + 1)}})
        j1.append({"id": qid, "verdict": "correct"})
        j2.append({"id": qid, "verdict": "correct"})
        j3.append({"id": qid, "verdict": "correct"})
    io.write_jsonl(out / "round1" / "judge_facts" / "facts.jsonl", f1)
    io.write_jsonl(out / "round2" / "judge_facts" / "new_facts.jsonl", f2)
    io.write_jsonl(out / "round1" / "judge_answer" / "rerank_8B.jsonl", j1)
    io.write_jsonl(out / "round2" / "judge_answer" / "rerank_8B.jsonl", j2)
    io.write_jsonl(out / "round2" / "selection" / "judge_answer" / "V3.jsonl", j3)

    cov, choice = select_docs.evaluate_selection_coverage(smoke=True, out_root=tmp_path)
    assert choice["best"] in config.SELECTION_VARIANTS and "all" in cov
    ge = report.evaluate_gap_planner(smoke=True, out_root=tmp_path)
    assert ge["n_valid"] == 20
    rep_v3 = report.build_report(variant="V3", smoke=True, out_root=tmp_path)
    assert rep_v3["overall"]["n"] == 20
    assert (out / "round2" / "selection" / "V3" / "report.md").exists()


def test_mocked_llm_rewrite_planner_and_eval(monkeypatch, tmp_path):
    def fake_chat(model, messages, **kwargs):
        tag = kwargs.get("tag", "")
        if tag == "rewrite":
            obj = {
                "question_language": "en",
                "local_languages": ["th"],
                "variants": [{"query": "ใครก่อตั้งพรรคไทยรักไทย", "lang": "th", "kind": "translation"}],
            }
            return {"content": json.dumps(obj), "parsed": obj, "valid": True, "model_returned": model, "usage": {}}
        if tag == "gap_plan":
            obj = {
                "facts": [{"fact": 1, "need": "founder", "status": "missing", "doc": None, "value": None}],
                "queries": [{"fact": 1, "lang": "th", "query": "ผู้ก่อตั้งพรรคไทยรักไทย"}],
            }
            return {"content": json.dumps(obj), "parsed": obj, "valid": True, "model_returned": model, "usage": {}}
        if tag.startswith("answer."):
            return {"content": "Thaksin Shinawatra", "finish_reason": "stop", "model_returned": model, "usage": {}, "cached": False}
        if tag == "judge_answer":
            obj = {"verdict": "correct", "reason": "Matches gold."}
            return {"content": json.dumps(obj), "parsed": obj, "valid": True, "model_returned": model, "usage": {}, "cached": False}
        if tag == "judge_facts":
            obj = {"facts": [{"fact": 1, "supporting": [{"doc": "D1", "evidence": "quote"}]}]}
            return {"content": json.dumps(obj), "parsed": obj, "valid": True, "model_returned": model, "usage": {}, "cached": False}
        raise AssertionError(f"unexpected tag {tag}")

    monkeypatch.setattr(llm, "chat", fake_chat)

    rw = rewrite.rewrite_query("Who founded Thai Rak Thai?")
    assert len(rw["variants"]) == 2 and rw["variants"][1]["lang"] == "th"

    gp = gap_planner.plan_gap_queries(
        "Who founded Thai Rak Thai?", "TH", rw["variants"],
        [{"key": "k1", "title": "T", "url": "https://ex.com", "text": "body"}],
    )
    assert gp["valid"] and len(gp["queries"]) == 1

    gold = config.load_gold()
    sample_id = next(qid for qid, g in gold.items() if len(g["facts"]) == 1 and config.in_scope(qid, g["lang"]))
    g = gold[sample_id]
    pool_row = {
        "id": sample_id, "country": g["country"], "lang": g["lang"], "query": g["question"],
        "variants": [{"query": g["question"]}],
        "docs": [{"key": "k1", "url": "https://ex.com", "title": "T", "text": "body"}],
    }
    ans_path = tmp_path / "answers.jsonl"
    jud_path = tmp_path / "judge_answer.jsonl"
    fac_path = tmp_path / "judge_facts.jsonl"
    assert evaluate.run_answers([(pool_row, ["k1"])], ans_path, config_name="V3") == (1, 0)
    assert evaluate.run_judge_answers(ans_path, jud_path, config_name="V3") == (1, 0)
    assert evaluate.run_judge_facts([(sample_id, pool_row["docs"])], fac_path) == (1, 0)
    assert io.read_jsonl(jud_path)[0]["verdict"] == "correct"
    assert io.read_jsonl(fac_path)[0]["support"]["1"] == ["k1"]


def test_mocked_search_client(monkeypatch):
    class FakeResp:
        ok = True
        status_code = 200
        text = json.dumps({"results": {"webreader_candidates": [{"url": "https://a.com", "title": "A"}]}})

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers, data, timeout):
            assert "Authorization" in headers and "timestamp" in headers
            return FakeResp()

    monkeypatch.setenv("GPT_SEARCH_SIGN_KEY", "test-secret-key")
    monkeypatch.setattr(search_client.requests, "Session", FakeSession)
    cands = search_client.search("test query", lang="fil", region="PH", count=5)
    assert cands == [{"url": "https://a.com", "title": "A"}]


def test_cli_help():
    for mod in ("sea_search.data_gen.cli", "sea_search.query_plan.cli"):
        proc = subprocess.run(
            [sys.executable, "-m", mod, "--help"],
            capture_output=True,
            text=True,
            check=False,
            env={"PYTHONPATH": str(paths.ROOT / "src")},
        )
        assert proc.returncode == 0, proc.stderr
        assert "usage:" in proc.stdout.lower()
