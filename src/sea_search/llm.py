"""Unified OpenAI-compatible LLM client with disk caching, retries, concurrency slots,
JSON validation/resampling, usage ledger, and balance-based budget guard.

Environment variables:
- DS_KEY:            API key (required for live calls; never logged or written to disk)
- DS_BASE_URL:       OpenAI-compatible base URL (default: https://api.gptplus5.com/v1)
- SEA_USAGE_DIR:     override usage ledger root directory
- SEA_LLM_CACHE_ONLY: if non-empty, never make live calls (cache hits only)
"""
from __future__ import annotations

import fcntl
import hashlib
import json as _json
import os
import random
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .paths import DATA_GEN_CACHE, DATA_GEN_USAGE

CACHE_DIR: Path = DATA_GEN_CACHE / "llm"
SLOT_DIR: Path = DATA_GEN_CACHE / "llm_slots"
USAGE_ROOT_DEFAULT: Path = DATA_GEN_USAGE

DEFAULT_BASE_URL = "https://api.gptplus5.com/v1"
QUOTA_PER_USD = 500_000
CONCURRENCY = 6
MAX_ATTEMPTS = 6
MAX_TOKENS_CAP = 32768
TIMEOUT = 600
BUDGET_CHECK_S = 20
REASONING_DEFAULT = False
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")

FLASH = "deepseek-v4.1-flash"
PRO = "deepseek-v4-pro"

# Measured proxy prices (USD per 1M tokens) used for cost estimation; authoritative cost comes from balance deltas.
LLM_PRICES: dict[str, dict] = {
    "deepseek-v4.1-flash": {
        "input": 0.50,
        "cached_input": 0.0092,
        "output": 1.80,
        "source": "measured 2026-11-18, approximate",
    },
    "deepseek-v4-pro": {
        "input": 2.00,
        "cached_input": 0.0699,
        "output": 6.00,
        "source": "measured 2026-11-18 with reasoning off, approximate",
        "reasoning_on": {
            "input": 1.96,
            "cached_input": 0.0345,
            "output": 12.15,
            "source": "measured 2026-11-18 with reasoning on, approximate",
        },
    },
}

_local_sem = threading.BoundedSemaphore(CONCURRENCY)
_client = None
_client_base_url: str | None = None
_client_lock = threading.Lock()
_log_lock = threading.Lock()
_stats_lock = threading.Lock()
_budget_lock = threading.Lock()

STATS: dict = {}
HITS: Counter = Counter()
RUN_CONTEXT: dict = {}
BUDGET: dict = {}


class LLMError(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


def base_url() -> str:
    return os.environ.get("DS_BASE_URL", "").strip() or DEFAULT_BASE_URL


def configure(*, cache_dir: Path | None = None, usage_dir: Path | None = None, slot_dir: Path | None = None) -> None:
    """Point the shared LLM client at a pipeline's cache/usage directories."""
    global CACHE_DIR, SLOT_DIR
    if cache_dir is not None:
        CACHE_DIR = Path(cache_dir)
    if slot_dir is not None:
        SLOT_DIR = Path(slot_dir)
    if usage_dir is not None:
        os.environ["SEA_USAGE_DIR"] = str(Path(usage_dir))


def _get_client():
    global _client, _client_base_url
    url = base_url()
    with _client_lock:
        if _client is None or _client_base_url != url:
            from openai import OpenAI
            key = os.environ.get("DS_KEY")
            if not key:
                raise LLMError("DS_KEY is not set")
            _client = OpenAI(base_url=url, api_key=key, max_retries=0, timeout=TIMEOUT)
            _client_base_url = url
        return _client


# ------------------------------------------------------------------ billing / budget
def balance() -> dict | None:
    """Account quota from the proxy billing endpoint (None if unavailable)."""
    import requests
    key = os.environ.get("DS_KEY")
    if not key:
        return None
    billing_url = base_url().rstrip("/") + "/dashboard/billing/subscription"
    for attempt in range(3):
        try:
            r = requests.get(billing_url, headers={"Authorization": f"Bearer {key}"}, timeout=30)
            r.raise_for_status()
            d = r.json()
            used, remain = int(d["used_quota"]), int(d["remain_quota"])
            return {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "used_quota": used,
                "remain_quota": remain,
                "used_usd": round(used / QUOTA_PER_USD, 4),
                "remain_usd": round(remain / QUOTA_PER_USD, 4),
                "hard_limit_usd": d.get("hard_limit_usd"),
            }
        except Exception:
            time.sleep(2 + attempt * 3)
    return None


def set_budget(max_usd: float | None, start: dict | None = None) -> None:
    with _budget_lock:
        BUDGET.clear()
        if max_usd is None:
            return
        start = start or balance()
        if start is None:
            raise LLMError("budget guard requested but the billing endpoint is unavailable")
        BUDGET.update({
            "max_usd": float(max_usd),
            "start_used_quota": start["used_quota"],
            "last_check": 0.0,
            "exceeded": False,
            "spent_usd": 0.0,
        })


def _budget_check(force: bool = False) -> None:
    if not BUDGET:
        return
    with _budget_lock:
        if BUDGET.get("exceeded"):
            raise BudgetExceeded(f"budget of ${BUDGET['max_usd']:.2f} exceeded (spent ${BUDGET['spent_usd']:.2f})")
        if not force and time.time() - BUDGET["last_check"] < BUDGET_CHECK_S:
            return
        BUDGET["last_check"] = time.time()
    b = balance()
    if b is None:
        return
    with _budget_lock:
        spent = (b["used_quota"] - BUDGET["start_used_quota"]) / QUOTA_PER_USD
        BUDGET["spent_usd"] = spent
        if spent > BUDGET["max_usd"]:
            BUDGET["exceeded"] = True
            raise BudgetExceeded(f"budget of ${BUDGET['max_usd']:.2f} exceeded (spent ${spent:.2f})")


# ------------------------------------------------------------------ prices & reasoning
def prices() -> dict:
    return LLM_PRICES


def est_cost(model: str, usage: dict, reasoning_on: bool | None = None) -> float | None:
    p = prices().get(model)
    if reasoning_on is None:
        reasoning_on = usage.get("reasoning_on")
    if p and reasoning_on and isinstance(p.get("reasoning_on"), dict):
        p = p["reasoning_on"]
    if not p or any(p.get(k) is None for k in ("input", "output")):
        return None
    pt = usage.get("prompt_tokens") or 0
    cached = usage.get("cached_prompt_tokens") or 0
    ct = usage.get("completion_tokens") or 0
    cin = p.get("cached_input") if p.get("cached_input") is not None else p["input"]
    return ((pt - cached) * p["input"] + cached * cin + ct * p["output"]) / 1e6


def reasoning_mode(x) -> str:
    if x is None:
        return "off" if not REASONING_DEFAULT else "default"
    if isinstance(x, bool):
        return "default" if x else "off"
    s = str(x).strip().lower()
    if s in ("off", "false", "disabled"):
        return "off"
    if s in ("on", "true", "default", "enabled"):
        return "default"
    if s in REASONING_EFFORTS:
        return s
    raise ValueError(f"unknown reasoning setting {x!r} (off | default | {' | '.join(REASONING_EFFORTS)})")


def reasoning_for(tag: str | None) -> str:
    try:
        from .data_gen import config as dg_config
        table = getattr(dg_config, "LLM_REASONING", {}) or {}
    except Exception:
        table = {}
    if not tag:
        return reasoning_mode(REASONING_DEFAULT)
    best = None
    for k in table:
        if tag == k or tag.startswith(k + ".") or tag.startswith(k + "_"):
            if best is None or len(k) > len(best):
                best = k
    return reasoning_mode(table[best] if best is not None else REASONING_DEFAULT)


# ------------------------------------------------------------------ cache & concurrency
def _key(model, messages, max_tokens, temperature, sample, json, reasoning=True, json_mode=True) -> str:
    d = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "sample": sample,
        "json": bool(json),
    }
    mode = reasoning_mode(reasoning)
    if mode == "off":
        d["reasoning"] = False
    elif mode != "default":
        d["reasoning_effort"] = mode
    if json and not json_mode:
        d["json_mode"] = False
    blob = _json.dumps(d, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _cache_path(key: str) -> Path:
    return CACHE_DIR / key[:2] / f"{key}.json"


class _Slot:
    """Cross-process slot using flock lock files to enforce global concurrency limit."""

    def __enter__(self):
        _local_sem.acquire()
        SLOT_DIR.mkdir(parents=True, exist_ok=True)
        while True:
            for i in random.sample(range(CONCURRENCY), CONCURRENCY):
                f = open(SLOT_DIR / f"slot{i}.lock", "a")
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.f = f
                    return self
                except BlockingIOError:
                    f.close()
            time.sleep(0.2 + random.random() * 0.3)

    def __exit__(self, *exc):
        try:
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()
        finally:
            _local_sem.release()


def _clean_keys(o):
    if isinstance(o, dict):
        return {
            (re.sub(r"^[^\w]+|[^\w]+$", "", k) if isinstance(k, str) else k): _clean_keys(v)
            for k, v in o.items()
        }
    if isinstance(o, list):
        return [_clean_keys(v) for v in o]
    return o


def parse_json(text: str | None):
    """Parse a JSON object from model output, tolerating fences, surrounding prose, and stray key punctuation."""
    if text is None:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return _clean_keys(_json.loads(t))
    except Exception:
        pass
    start, end = t.find("{"), t.rfind("}")
    if start >= 0 and end > start:
        try:
            return _clean_keys(_json.loads(t[start:end + 1]))
        except Exception:
            return None
    return None


# ------------------------------------------------------------------ ledger
def _bump(model, usage, cached, tag):
    with _stats_lock:
        s = STATS.setdefault(model, {
            "calls": 0, "cached": 0, "prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0,
        })
        if cached:
            s["cached"] += 1
            HITS[(RUN_CONTEXT.get("run_id"), tag, model)] += 1
            return
        s["calls"] += 1
        s["prompt_tokens"] += usage.get("prompt_tokens", 0) or 0
        s["completion_tokens"] += usage.get("completion_tokens", 0) or 0
        s["reasoning_tokens"] += usage.get("reasoning_tokens", 0) or 0


def _usage_dict(u) -> dict:
    if u is None:
        return {}
    d = {
        "prompt_tokens": getattr(u, "prompt_tokens", None),
        "completion_tokens": getattr(u, "completion_tokens", None),
        "total_tokens": getattr(u, "total_tokens", None),
    }
    det = getattr(u, "completion_tokens_details", None)
    d["reasoning_tokens"] = (getattr(det, "reasoning_tokens", None) if det else None) or 0
    pdet = getattr(u, "prompt_tokens_details", None)
    d["cached_prompt_tokens"] = (getattr(pdet, "cached_tokens", None) if pdet else None) or 0
    return d


def usage_root() -> Path:
    d = os.environ.get("SEA_USAGE_DIR")
    return Path(d) if d else USAGE_ROOT_DEFAULT


def ledger_path() -> Path:
    scale = RUN_CONTEXT.get("scale") or "noscale"
    return usage_root() / scale / "calls.jsonl"


def _ledger(row: dict) -> None:
    p = ledger_path()
    with _log_lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(_json.dumps(row, ensure_ascii=False) + "\n")


def _ledger_row(
    model, tag, t0, latency, attempt, max_tokens, *,
    resp_model=None, usage=None, content="", reasoning="", finish=None, error=None, thinking=True,
) -> dict:
    usage = usage or {}
    ct = usage.get("completion_tokens") or 0
    rt = usage.get("reasoning_tokens") or 0
    mode = reasoning_mode(thinking)
    on = mode != "off"
    return {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
        "scale": RUN_CONTEXT.get("scale"),
        "stage": RUN_CONTEXT.get("stage"),
        "run_id": RUN_CONTEXT.get("run_id"),
        "parent_run_id": RUN_CONTEXT.get("parent_run_id"),
        "tag": tag,
        "model": model,
        "model_returned": resp_model,
        "reasoning_on": on,
        "reasoning": mode,
        "prompt_tokens": usage.get("prompt_tokens") or 0,
        "cached_prompt_tokens": usage.get("cached_prompt_tokens") or 0,
        "completion_tokens": ct,
        "reasoning_tokens": rt,
        "output_tokens": max(0, ct - rt),
        "output_chars": len(content or ""),
        "reasoning_chars": len(reasoning or ""),
        "latency_s": round(latency, 2),
        "attempt": attempt,
        "max_tokens": max_tokens,
        "finish_reason": finish,
        "error": error,
        "est_cost_usd": est_cost(model, usage, on) if usage else None,
    }


# ------------------------------------------------------------------ chat & pmap
def chat(
    model: str,
    messages: list[dict],
    *,
    max_tokens: int,
    temperature: float | None = None,
    sample: int = 0,
    json: bool = False,
    tag: str | None = None,
    use_cache: bool = True,
    reasoning: bool | str | None = None,
    validate=None,
    resample: int = 2,
) -> dict:
    r = None
    for k in range(resample + 1 if validate else 1):
        r = _chat_once(
            model, messages, max_tokens=max_tokens, temperature=temperature,
            sample=sample + 1000 * k, json=json, tag=tag, use_cache=use_cache,
            reasoning=reasoning, json_mode=(k == 0),
        )
        ok = True
        if validate is not None:
            try:
                ok = bool(validate(r.get("parsed") if json else r["content"]))
            except Exception:
                ok = False
        r["valid"], r["resamples"] = ok, k
        if ok:
            break
    return r


def _chat_once(
    model: str,
    messages: list[dict],
    *,
    max_tokens: int,
    temperature: float | None = None,
    sample: int = 0,
    json: bool = False,
    tag: str | None = None,
    use_cache: bool = True,
    reasoning: bool | str | None = None,
    json_mode: bool = True,
) -> dict:
    reasoning = reasoning_for(tag) if reasoning is None else reasoning_mode(reasoning)
    key = _key(model, messages, max_tokens, temperature, sample, json, reasoning, json_mode)
    path = _cache_path(key)
    if use_cache and path.exists():
        try:
            rec = _json.loads(path.read_text("utf-8"))
            out = {
                "content": rec["content"],
                "model_returned": rec["model_returned"],
                "usage": rec.get("usage", {}),
                "cached": True,
                "finish_reason": rec.get("finish_reason"),
                "max_tokens_used": rec.get("max_tokens_used", max_tokens),
                "reasoning_mode": reasoning,
                "latency_s": rec.get("latency_s"),
                "attempts": rec.get("attempts"),
            }
            if json:
                out["parsed"] = parse_json(rec["content"])
            _bump(model, out["usage"], True, tag)
            return out
        except Exception:
            pass

    if os.environ.get("SEA_LLM_CACHE_ONLY"):
        raise LLMError("not cached (SEA_LLM_CACHE_ONLY set)")

    client = _get_client()
    mt = max_tokens
    last_err = None
    for attempt in range(MAX_ATTEMPTS):
        _budget_check()
        kwargs: dict = {"model": model, "messages": messages, "max_tokens": mt}
        if temperature is not None:
            kwargs["temperature"] = temperature
        if json and json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if reasoning == "off":
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        elif reasoning != "default":
            kwargs["extra_body"] = {"reasoning_effort": reasoning}

        with _Slot():
            t0 = time.time()
            try:
                resp = client.chat.completions.create(**kwargs)
                err = None
                status = None
            except Exception as e:
                resp = None
                status = getattr(e, "status_code", None)
                err = f"{type(e).__name__} status={status}: {str(e)[:200]}"
            latency = time.time() - t0

        if resp is None:
            last_err = err
            _ledger(_ledger_row(model, tag, t0, latency, attempt, mt, error=err, thinking=reasoning))
            if status in (400, 401, 403, 404) and attempt >= 1:
                break
            base = 10 if status == 429 else 3
            time.sleep(min(120, 2 ** attempt * base) + random.random() * 3)
            continue

        choice = resp.choices[0] if resp.choices else None
        content = (choice.message.content if choice else None) or ""
        reasoning_text = getattr(choice.message, "reasoning_content", None) if choice else None
        finish = choice.finish_reason if choice else None
        usage = _usage_dict(resp.usage)
        _bump(model, usage, False, tag)

        problem = None
        parsed = None
        if not content.strip() or finish == "length":
            problem = f"empty/truncated output (finish={finish}, max_tokens={mt})"
        elif json:
            parsed = parse_json(content)
            if parsed is None:
                problem = "unparsable JSON"

        _ledger(_ledger_row(
            model, tag, t0, latency, attempt, mt,
            resp_model=resp.model, usage=usage, content=content, reasoning=reasoning_text,
            finish=finish, error=problem, thinking=reasoning,
        ))
        if problem:
            last_err = problem
            if problem.startswith("empty"):
                mt = min(MAX_TOKENS_CAP, mt * 2)
            else:
                time.sleep(1)
            continue

        rec = {
            "model": model,
            "model_returned": resp.model,
            "content": content,
            "reasoning": reasoning_text,
            "reasoning_on": reasoning != "off",
            "reasoning_mode": reasoning,
            "usage": usage,
            "finish_reason": finish,
            "max_tokens_used": mt,
            "latency_s": round(latency, 2),
            "attempts": attempt + 1,
            "sample": sample,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        if use_cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".tmp{os.getpid()}.{threading.get_ident()}")
            tmp.write_text(_json.dumps(rec, ensure_ascii=False), "utf-8")
            os.replace(tmp, path)

        out = {
            "content": content,
            "model_returned": resp.model,
            "usage": usage,
            "cached": False,
            "finish_reason": finish,
            "max_tokens_used": mt,
            "reasoning_mode": reasoning,
            "latency_s": round(latency, 2),
            "attempts": attempt + 1,
        }
        if json:
            out["parsed"] = parsed
        return out

    raise LLMError(f"{model}: failed after {MAX_ATTEMPTS} attempts: {last_err}")


def pmap(fn, items, workers: int = CONCURRENCY, desc: str | None = None, progress: bool = True):
    """Apply fn over items using a thread pool; preserves order and propagates BudgetExceeded."""
    items = list(items)
    results: list = [None] * len(items)
    bar = None
    if progress and len(items) > 1:
        try:
            from tqdm import tqdm
            bar = tqdm(total=len(items), desc=desc, mininterval=10, ncols=90)
        except Exception:
            bar = None
    budget_err = None
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fn, it): i for i, it in enumerate(items)}
        for fut in as_completed(futs):
            i = futs[fut]
            try:
                results[i] = fut.result()
            except BudgetExceeded as e:
                budget_err = e
                for f in futs:
                    f.cancel()
            except Exception as e:
                if isinstance(e.__cause__, BudgetExceeded) or "budget of $" in str(e):
                    budget_err = e
                    for f in futs:
                        f.cancel()
                results[i] = e if isinstance(e, LLMError) else LLMError(f"{type(e).__name__}: {e}")
            if bar:
                bar.update(1)
    if bar:
        bar.close()
    if budget_err is not None:
        raise BudgetExceeded(str(budget_err))
    return results


def stats_summary() -> dict:
    with _stats_lock:
        return {m: dict(s) for m, s in STATS.items()}
