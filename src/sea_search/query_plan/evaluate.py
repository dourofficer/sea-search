"""Unified paid LLM evaluation steps: answer generation, QA answer judging, and fact-coverage judging.

Reused cleanly across Round-1 configs, Round-2 V0 (rerank_8B), and Round-2 selection variants (e.g. V3).
All calls use deepseek-v4.1-flash (thinking off, temperature 0) through sea_search.llm with disk caching
and budget guards.
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from urllib.parse import urlsplit

from ..io import append_jsonl, read_jsonl
from .answer_prompt import SYSTEM_LANGUAGE, answer_messages
from .config import LANG_NAME, load_gold, setup_llm, work_dir

ANSWER_MAX_TOKENS = 4096
JUDGE_ANSWER_MAX_TOKENS = 1024
JUDGE_FACTS_MAX_TOKENS = 2048
CHUNK_DOCS = 10
VERDICTS = ("correct", "wrong", "abstained")

ANSWER_SYS = """You grade the answers of a search assistant. The question may be in any language, and the assistant may answer in another language (often Chinese).

Return JSON: {"verdict": "correct" | "wrong" | "abstained", "reason": "<one short sentence>"}

- correct: the assistant's main answer is the gold answer or an equivalent (an alias, a translation, a transliteration, another spelling, the same number, date or entity). Extra correct detail is fine.
- wrong: the main answer is a different entity or value, or it lists several candidates without committing to the gold one, or for a comparison/yes-no question it picks the wrong side.
- abstained: the assistant says it cannot find or does not know the answer, and commits to no answer.
Judge only against the gold answer; do not use your own knowledge to overrule it."""

FACTS_SYS = """You check which documents retrieved by a search service state given facts. The documents and the facts may be in different languages; names may be translated or transliterated.

A document supports a fact if its text states the answer to the fact's sub-question explicitly enough that a reader could answer the sub-question from that document alone. Mentioning the entity without the fact, or a fact about a different entity with the same name, does not count. Do not use your own knowledge.

Check every document against every fact. Return JSON with one entry per fact, in the given order:
{"facts": [{"fact": <fact number>, "supporting": [{"doc": "<document label, e.g. D3>", "evidence": "<short quote from that document>"}, ...]}, ...]}
List every supporting document of a fact; use an empty list when no document supports it."""


# ------------------------------------------------------------------ prompt builders & parsers
def build_answer_messages(pool_row: dict, doc_keys: list[str]) -> list[dict]:
    """Build answerer messages using Round-1 queries and the selected documents."""
    by_key = {d["key"]: d for d in pool_row["docs"]}
    return answer_messages(
        pool_row["country"],
        pool_row["lang"],
        pool_row["query"],
        [v["query"] for v in pool_row["variants"]],
        [by_key[k] for k in doc_keys],
    )


def _native_block(q: dict, gold: dict[str, dict]) -> str:
    src = gold.get(q.get("src_id")) if q.get("src_id") else None
    if not src:
        return ""
    lines = [
        f'Original question ({LANG_NAME.get(src["lang"], src["lang"])}): {src["question"]}',
        f'Original answer: {src["answer"]}',
    ]
    if src.get("aliases"):
        lines.append("Original aliases: " + "; ".join(src["aliases"]))
    return "\n".join(lines)


def judge_answer_messages(q: dict, gold: dict[str, dict], answer: str) -> list[dict]:
    user = "\n".join([
        f'Question: {q["question"]}',
        f'Gold answer: {q["answer"]}',
        "Aliases: " + ("; ".join(q.get("aliases") or []) or "(none)"),
        _native_block(q, gold),
        "",
        "Assistant's answer:",
        (answer or "")[:8000],
    ])
    return [{"role": "system", "content": ANSWER_SYS}, {"role": "user", "content": user}]


def facts_block(q: dict, gold: dict[str, dict]) -> str:
    src = gold.get(q.get("src_id")) if q.get("src_id") else None
    lines = []
    for i, f in enumerate(q["facts"], 1):
        lines.append(f"Fact {i}:")
        lines.append(f'Sub-question: {f["sub_question"]}')
        if src and len(src["facts"]) >= i:
            lines.append(f'Sub-question in the original language: {src["facts"][i - 1]["sub_question"]}')
        lines.append(f'Answer: {f["answer"]}')
        if src and f.get("answer_src"):
            lines.append(f'Answer in the original language: {f["answer_src"]}')
        lines.append("")
    return "\n".join(lines).rstrip()


def docs_block(docs: list[dict], start: int) -> str:
    parts = []
    for i, d in enumerate(docs, start):
        host = urlsplit(d.get("url") or "").netloc.lower() or "unknown site"
        parts.append(f'[D{i}] {d["title"]} ({host})\n{d["text"]}\n')
    return "\n".join(parts)


def doc_chunks(docs: list[dict], size: int = CHUNK_DOCS) -> list[tuple[int, list[dict]]]:
    return [(i + 1, docs[i:i + size]) for i in range(0, len(docs), size)]


def parse_fact_support(parsed, n_facts: int, labels: dict[str, str]) -> tuple[dict, dict, bool]:
    support = {str(i): [] for i in range(1, n_facts + 1)}
    evidence = {str(i): {} for i in range(1, n_facts + 1)}
    if not isinstance(parsed, dict) or not isinstance(parsed.get("facts"), list):
        return support, evidence, False
    ok = len(parsed["facts"]) == n_facts
    for pos, e in enumerate(parsed["facts"], 1):
        if not isinstance(e, dict):
            ok = False
            continue
        try:
            n = int(e.get("fact", pos))
        except (TypeError, ValueError):
            n = pos
        if str(n) not in support:
            ok = False
            continue
        for s in e.get("supporting") or []:
            lab = (s.get("doc") if isinstance(s, dict) else s) or ""
            lab = str(lab).strip().strip("[]").upper()
            key = labels.get(lab)
            if key is None:
                ok = False
                continue
            if key not in support[str(n)]:
                support[str(n)].append(key)
                evidence[str(n)][key] = (s.get("evidence") if isinstance(s, dict) else "") or ""
    return support, evidence, ok


# ------------------------------------------------------------------ reusable runners
def run_answers(
    work_items: list[tuple[dict, list[str]]],
    out_path: Path,
    *,
    config_name: str,
    max_usd: float | None = None,
) -> tuple[int, int]:
    """Generate answers for (pool_row, doc_keys) pairs into out_path (resumable)."""
    llm = setup_llm()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = {r["id"] for r in read_jsonl(out_path)}
    todo = sorted(
        [(p, keys) for p, keys in work_items if p["id"] not in done],
        key=lambda t: (t[0]["country"], t[0]["lang"], t[0]["id"]),
    )
    if not todo:
        return 0, 0

    lock = threading.Lock()
    if max_usd is not None:
        llm.set_budget(max_usd)

    def _one(t: tuple[dict, list[str]]):
        p, keys = t
        msgs = build_answer_messages(p, keys)
        try:
            r = llm.chat(llm.FLASH, msgs, max_tokens=ANSWER_MAX_TOKENS, temperature=0.0, reasoning="off",
                         tag=f"answer.{config_name}")
        except llm.BudgetExceeded:
            raise
        except llm.LLMError as e:
            if "finish=content_filter" not in str(e):
                append_jsonl(out_path.with_suffix(".errors.jsonl"), {"id": p["id"], "error": str(e)}, lock)
                raise
            r = {"content": "", "finish_reason": "content_filter", "error": str(e)[:300]}
        append_jsonl(out_path, {
            "id": p["id"], "config": config_name, "doc_keys": keys, "n_docs": len(keys),
            "country": p["country"], "question_language": p["lang"],
            "system_language": SYSTEM_LANGUAGE[p["lang"]],
            "system_sha1": hashlib.sha1(msgs[0]["content"].encode()).hexdigest(),
            "search_queries": [v["query"] for v in p["variants"]],
            "content": r["content"], "finish_reason": r.get("finish_reason"),
            "model_returned": r.get("model_returned"), "usage": r.get("usage"),
            "cached": r.get("cached"), "latency_s": r.get("latency_s"),
            "attempts": r.get("attempts"), "max_tokens_used": r.get("max_tokens_used"),
            "error": r.get("error"),
        }, lock)
        return True

    try:
        res = llm.pmap(_one, todo, desc=f"answer:{config_name}")
    finally:
        if max_usd is not None:
            llm.set_budget(None)
    return len(todo), sum(isinstance(x, Exception) for x in res)


def run_judge_answers(
    answers_path: Path,
    out_path: Path,
    *,
    config_name: str,
    max_usd: float | None = None,
) -> tuple[int, int]:
    """Grade answers in answers_path as correct / wrong / abstained / blocked (resumable)."""
    llm = setup_llm()
    gold = load_gold()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = {r["id"] for r in read_jsonl(out_path)}
    todo = [a for a in read_jsonl(answers_path) if a["id"] not in done]
    if not todo:
        return 0, 0

    lock = threading.Lock()
    if max_usd is not None:
        llm.set_budget(max_usd)

    def _one(a: dict):
        if a.get("finish_reason") == "content_filter":
            append_jsonl(out_path, {
                "id": a["id"], "config": config_name, "verdict": "blocked",
                "reason": "content_filter on answer", "valid": True,
                "model_returned": None, "usage": None, "cached": None,
            }, lock)
            return True
        msgs = judge_answer_messages(gold[a["id"]], gold, a["content"])
        r = llm.chat(
            llm.FLASH, msgs, max_tokens=JUDGE_ANSWER_MAX_TOKENS, temperature=0.0, json=True,
            reasoning="off", tag="judge_answer",
            validate=lambda j: isinstance(j, dict) and j.get("verdict") in VERDICTS,
        )
        j = r.get("parsed") or {}
        append_jsonl(out_path, {
            "id": a["id"], "config": config_name,
            "verdict": j.get("verdict") if r.get("valid") else None,
            "reason": j.get("reason"), "valid": r.get("valid"),
            "model_returned": r.get("model_returned"), "usage": r.get("usage"), "cached": r.get("cached"),
        }, lock)
        return True

    try:
        res = llm.pmap(_one, todo, desc=f"judge_answer:{config_name}")
    finally:
        if max_usd is not None:
            llm.set_budget(None)
    return len(todo), sum(isinstance(x, Exception) for x in res)


def judge_facts_for_docs(llm, q: dict, gold: dict[str, dict], docs: list[dict]) -> dict:
    """Judge which documents in `docs` support each gold fact of question `q` (with 1-doc content-filter fallback)."""
    n_facts = len(q["facts"])
    fb = facts_block(q, gold)

    def _judge(start: int, ds: list[dict]):
        labels = {f"D{start + i}": doc["key"] for i, doc in enumerate(ds)}
        user = f'Question: {q["question"]}\n\nDocuments:\n\n{docs_block(ds, start)}\nFacts to check:\n\n{fb}'
        try:
            r = llm.chat(
                llm.FLASH, [{"role": "system", "content": FACTS_SYS}, {"role": "user", "content": user}],
                max_tokens=JUDGE_FACTS_MAX_TOKENS, temperature=0.0, json=True, reasoning="off",
                tag="judge_facts", validate=lambda j: parse_fact_support(j, n_facts, labels)[2],
            )
        except llm.BudgetExceeded:
            raise
        except llm.LLMError as e:
            if len(ds) == 1:
                return [(None, False, None, None, {ds[0]["key"]: str(e)[:200]})]
            return [x for i, doc in enumerate(ds) for x in _judge(start + i, [doc])]
        s, e, ok = parse_fact_support(r.get("parsed"), n_facts, labels)
        return [((s, e), ok, r.get("usage"), r.get("cached"), {})]

    support = {str(i): [] for i in range(1, n_facts + 1)}
    evidence = {str(i): {} for i in range(1, n_facts + 1)}
    valid, usages, cached, unjudged = True, [], [], {}
    for start, ds in doc_chunks(docs):
        for res, ok, usage, hit, unj in _judge(start, ds):
            unjudged.update(unj)
            if res is None:
                continue
            s, e = res
            valid &= ok
            for k in support:
                support[k] += [x for x in s[k] if x not in support[k]]
                evidence[k].update(e[k])
            usages.append(usage)
            cached.append(hit)
    return {
        "id": q["id"], "n_docs": len(docs), "n_facts": n_facts, "n_calls": len(usages),
        "support": support, "evidence": evidence, "valid": valid,
        "unjudged": unjudged, "usage": usages, "cached": cached,
    }


def run_judge_facts(
    pools_with_docs: list[tuple[str, list[dict]]],
    out_path: Path,
    *,
    max_usd: float | None = None,
) -> tuple[int, int]:
    """Run fact-coverage judging for (question_id, docs) pairs into out_path (resumable)."""
    llm = setup_llm()
    gold = load_gold()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = {r["id"] for r in read_jsonl(out_path)}
    todo = [(qid, docs) for qid, docs in pools_with_docs if qid not in done and docs]
    if not todo:
        return 0, 0

    lock = threading.Lock()
    if max_usd is not None:
        llm.set_budget(max_usd)

    def _one(item: tuple[str, list[dict]]):
        qid, docs = item
        row = judge_facts_for_docs(llm, gold[qid], gold, docs)
        append_jsonl(out_path, row, lock)
        return True

    try:
        res = llm.pmap(_one, todo, desc="judge_facts")
    finally:
        if max_usd is not None:
            llm.set_budget(None)
    return len(todo), sum(isinstance(x, Exception) for x in res)


# ------------------------------------------------------------------ high-level stage entrypoints
def evaluate_round1(
    *,
    configs: tuple[str, ...] = ("original_only", "rerank_8B"),
    smoke: bool | None = None,
    out_root: Path | None = None,
    max_usd: float | None = 40.0,
) -> dict:
    """Run fact judge, answering, and answer judge for Round 1."""
    out = work_dir(smoke, out_root)
    pools = read_jsonl(out / "round1" / "pool" / "pools.jsonl")
    cfgs = {r["id"]: r["configs"] for r in read_jsonl(out / "round1" / "configs" / "configs.jsonl")}
    summary = {}
    summary["judge_facts"] = run_judge_facts(
        [(p["id"], p["docs"]) for p in pools], out / "round1" / "judge_facts" / "facts.jsonl", max_usd=max_usd,
    )
    for cfg_name in configs:
        ans_path = out / "round1" / "answers" / f"{cfg_name}.jsonl"
        jud_path = out / "round1" / "judge_answer" / f"{cfg_name}.jsonl"
        summary[f"answer.{cfg_name}"] = run_answers(
            [(p, cfgs[p["id"]][cfg_name]) for p in pools], ans_path, config_name=cfg_name, max_usd=max_usd,
        )
        summary[f"judge_answer.{cfg_name}"] = run_judge_answers(
            ans_path, jud_path, config_name=cfg_name, max_usd=max_usd,
        )
    return summary


def evaluate_round2(
    *,
    variant: str = "V3",
    size: str = "8B",
    smoke: bool | None = None,
    out_root: Path | None = None,
    max_usd: float | None = 15.0,
) -> dict:
    """Run incremental Round-2 fact judge (new docs only), V0 answers/judges, and selection-variant answers/judges."""
    out = work_dir(smoke, out_root)
    pools = read_jsonl(out / "round2" / "pool" / "pools.jsonl")
    by_id = {p["id"]: p for p in pools}
    cfgs = {r["id"]: r for r in read_jsonl(out / "round2" / "configs" / "configs.jsonl")}
    cfg_key = f"rerank_{size}"
    summary = {}

    # 1. Fact judge on NEW documents only
    new_pairs = [(p["id"], [d for d in p["docs"] if d["new_in_round2"]]) for p in pools]
    summary["judge_facts_new"] = run_judge_facts(
        new_pairs, out / "round2" / "judge_facts" / "new_facts.jsonl", max_usd=max_usd,
    )

    # 2. V0 answers & judgements (only where top-5 changed vs Round 1)
    v0_items = [(p, cfgs[p["id"]]["configs"][cfg_key]) for p in pools if cfgs[p["id"]]["top5_changed"]]
    v0_ans = out / "round2" / "answers" / f"{cfg_key}.jsonl"
    v0_jud = out / "round2" / "judge_answer" / f"{cfg_key}.jsonl"
    summary["answer.V0"] = run_answers(v0_items, v0_ans, config_name=cfg_key, max_usd=max_usd)
    summary["judge_answer.V0"] = run_judge_answers(v0_ans, v0_jud, config_name=cfg_key, max_usd=max_usd)

    # 3. Selection variant (e.g. V3) answers & judgements (only where top-5 differs from both r1 and V0)
    if variant and variant != "V0":
        sel = out / "round2" / "selection"
        vrows = read_jsonl(sel / "variants.jsonl")
        sel_items = [(by_id[v["id"]], v[variant]) for v in vrows if v[variant] != v["r1"] and v[variant] != v["V0"]]
        sel_ans = sel / "answers" / f"{variant}.jsonl"
        sel_jud = sel / "judge_answer" / f"{variant}.jsonl"
        summary[f"answer.{variant}"] = run_answers(sel_items, sel_ans, config_name=variant, max_usd=max_usd)
        summary[f"judge_answer.{variant}"] = run_judge_answers(sel_ans, sel_jud, config_name=variant, max_usd=max_usd)

    return summary
