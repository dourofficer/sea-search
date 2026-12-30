# SEA Multilingual Search — Handover Package

This directory is a self-contained handover package containing the latest code, datasets, models, evaluation snapshots, and documentation for both pipelines:

1. **Data Generation (`sea_search.data_gen`)** — generates the **SEA Queries v2** multilingual multi-hop search benchmark (stages S1–S8).
2. **Two-Round Query Planning (`sea_search.query_plan`)** — Round-1 query rewriting, search collection, URL-deduplicated pooling, Qwen3-Reranker scoring, Round-2 gap-query planning, fact-by-fact document selection (**V3**), answering, and QA/fact evaluation.

---

## Key Results Summary (SEA Queries v2, 1,371 in-scope questions)

| System | QA Correct % | QA Wrong % | Not Answered % | Top-5 Facts Covered % | Top-5 All Facts Covered % |
|---|---:|---:|---:|---:|---:|
| Baseline (`original_only`, 5 docs) | 24.8 | 7.4 | 67.8 | 18.6 | 9.6 |
| Round 1 (`rewrites + Qwen3-Reranker-8B` top-5) | 49.6 | 11.0 | 39.4 | 60.7 | 38.4 |
| Round 2 V0 (`R1+R2 pool + Qwen3-Reranker-8B` top-5) | 52.7 | 10.9 | 36.4 | 63.1 | 42.5 |
| **Round 2 V3 (`fact-by-fact selection` top-5)** | **61.0** | **11.7** | **27.4** | **71.6** | **55.7** |

*(Reference upper bound: Gemini Web w/ Google Search achieves 87.2% QA accuracy on the same 1,371 questions. Full analysis in `docs/report_round2.md`.)*

---

## Directory Structure

```text
handover/
├── README.md                          # This guide
├── pyproject.toml                     # Installable package (provides `sea-datagen` & `sea-qplan` CLIs)
├── src/sea_search/
│   ├── paths.py                       # Centralized path config (env-overridable)
│   ├── io.py                          # Atomic JSON / JSONL I/O utilities
│   ├── llm.py                         # Unified OpenAI-compatible LLM client (cache, retries, budget guard, ledger)
│   ├── data_gen/                      # Pipeline 1: SEA Queries v2 generation (S1–S8 + bundled criteria/v2/)
│   │   └── cli.py                     # CLI: `sea-datagen` / `python -m sea_search.data_gen.cli`
│   └── query_plan/                    # Pipeline 2: Two-round query planning + search + rerank + V3 + eval
│       ├── prompts/deepseek_answer.txt
│       ├── rewrite.py                 # Round-1 query rewriter (translations + sub-queries)
│       ├── search_client.py           # Internal search-gpt HMAC API client
│       ├── search_collect.py          # Batch search runner & raw->normalized response converter
│       ├── extract_pool.py            # Response extractor & URL-deduplicated Round-1 / Round-2 pooler
│       ├── rerank.py                  # Qwen3-Reranker scorer (Round-1, Round-2 incremental, gap-query)
│       ├── gap_planner.py             # Round-2 gap-query planner (strictly gold-free)
│       ├── select_docs.py             # Document selection (Round-1 configs + Round-2 V0–V3)
│       ├── answer_prompt.py           # Answer prompt formatter
│       ├── evaluate.py                # Answer generation, QA judge, fact-coverage judge
│       ├── metrics.py                 # Fact coverage, McNemar exact test, cluster bootstrap CI
│       ├── report.py                  # Gap-planner eval & Round-1 vs Round-2 (V0/V3) reports
│       └── cli.py                     # CLI: `sea-qplan` / `python -m sea_search.query_plan.cli`
├── data/
│   ├── sea-queries-v2/
│   │   ├── queries/                   # Release dataset: test.jsonl, test.xlang.jsonl, pool, corpus, names, review/, rewrites/
│   │   ├── round2_queries/            # Round-2 gap planner outputs, test*.gap.jsonl, test*.gap.requests.jsonl
│   │   └── responses/                 # (gitignored due to GitHub 100 MB limit; place Round-1/2 search responses here)
│   └── results_snapshot/              # Compact markdown/JSON evaluation summaries from Round 1 & Round 2
├── models/
│   └── glotlid/model_v4.ftz           # GlotLID v4 language-ID model (bundled for data_gen)
├── docs/
│   ├── data_generation_schema.md      # Full SEA Queries v2 data contract & stage specs
│   ├── wp1.1_design.md                # Original benchmark design doc
│   ├── api.md                         # LLM proxy & billing endpoint notes
│   └── report_round2.md               # Latest full report (Round 1 + Round 2 V0/V3 + Gemini)
└── tests/                             # Offline unit & smoke tests (no API key, no GPU required)
```

---

## Setup

Python `>= 3.10` is required.

```bash
cd handover
python3 -m venv .venv
source .venv/bin/activate

# Core package + dev tests (enough for query rewriting, search collection, pooling, planning, LLM eval)
pip install -e ".[dev]"

# Optional: add GPU reranking support (Qwen3-Reranker-0.6B/4B/8B)
pip install -e ".[rerank]"

# Optional: add data-generation dependencies (FineWeb-2, GlotLID, Wikidata/Wikipedia extraction, BGE-M3 dedup)
pip install -e ".[data-gen]"
```

Run the offline test suite to verify the installation:

```bash
pytest -q
```

---

## Environment Variables

Keys are **never** hardcoded or written to disk; set them in your shell environment:

| Variable | Required for | Default | Description |
|---|---|---|---|
| `DS_KEY` | Paid LLM stages | *(none)* | API key for the OpenAI-compatible DeepSeek proxy (`deepseek-v4.1-flash`, `deepseek-v4-pro`) |
| `DS_BASE_URL` | Optional | `https://api.gptplus5.com/v1` | Override the LLM API base URL |
| `GPT_SEARCH_SIGN_KEY` | `search-collect` | *(none)* | HMAC-SHA256 signing key for internal `search-gpt` API (requires iSecsp VPN) |
| `GPT_SEARCH_ENDPOINT` | Optional | `http://10.50.226.156:8443/search-gpt` | Override the search API endpoint |
| `QWEN_MODEL_DIR` | Optional (GPU rerank) | `models/Qwen` -> `~/hub/Qwen` -> HF Hub | Local directory containing `Qwen3-Reranker-{0.6B,4B,8B}`; auto-falls back to HuggingFace IDs |
| `SEA_LLM_CACHE_ONLY` | Optional | *(unset)* | Set to `1` to replay from disk cache without making any paid API calls |
| `SEA_OUTPUTS_DIR` | Optional | `handover/outputs` | Override where intermediate outputs, LLM caches, and usage ledgers are written |

---

## Running Pipeline 1: Data Generation (`sea-datagen`)

Generates SEA Queries v2 from Wikidata + Wikipedia + FineWeb-2 through stages S1 (seeds), S2 (paths & fact-checking), S3 (generation), S4 (verification/filtering), S6 (dedup & selection), S7 (cross-language translation), and S8 (release packaging). *(S5 locality is deferred.)*

```bash
# Run full pipeline at pilot scale with a $10 budget guard
export DS_KEY="..."
sea-datagen run --scale pilot --from s1 --to s8 --max-usd 10

# Or run S3–S8 only (resumable via LLM disk cache)
sea-datagen run --scale full --from s3 --to s8 --max-usd 30

# Run a single stage directly (e.g. S2 without FineWeb-2 download)
sea-datagen stage s2 --scale pilot --no-fineweb

# Validate S1/S2 outputs or inspect LLM API cost ledger
sea-datagen validate --scale pilot
sea-datagen usage --scale pilot
```

> **Note on caches:** The 21 GB FineWeb-2 / Wikipedia crawl cache from the original build is intentionally excluded from this handover folder. S1/S2 will automatically download and cache pages under `outputs/data_gen/cache/` on first run.

---

## Running Pipeline 2: Two-Round Query Planning (`sea-qplan`)

Every batch stage supports `--smoke` (20 stratified questions) for fast verification before running on all 1,371 questions.

### Quick Interactive / Library Usage

```bash
# Rewrite a single question into Round-1 translations + sub-queries
export DS_KEY="..."
sea-qplan rewrite --query "Who founded the Thai Rak Thai party?"
```

```python
from sea_search.query_plan import (
    rewrite_query,
    pool_question,
    QwenReranker,
    plan_gap_queries,
    select_v3,
    answer_messages,
)
```

### Full Two-Round Benchmark Pipeline

```bash
# 0. Verify Round-1 request header mapping against included data (free, offline)
sea-qplan check-mapping

# 1. Round-1: extract search responses & build URL-deduplicated pools
sea-qplan r1-pool --smoke                    # remove --smoke for all 1,371 questions

# 2. Round-1: rerank pooled docs against original question (GPU; supports --nshards 2 --shard 0/1)
sea-qplan r1-rerank --size 8B --device cuda:0 --smoke
sea-qplan r1-configs --sizes 8B --smoke

# 3. Round-1: paid evaluation (fact judge + answer generation + answer judge)
sea-qplan r1-eval --configs original_only rerank_8B --max-usd 40 --smoke

# 4. Round-2: generate gap queries from Round-1 top-10 docs (paid LLM; or reuse data/sea-queries-v2/round2_queries/planner.jsonl)
sea-qplan r2-plan --max-usd 7.5 --smoke
sea-qplan r2-gap-eval --smoke

# 5. (Optional) Execute new search requests on VPN machine and normalize raw responses
# sea-qplan search-collect --in outputs/query_plan/full/round2/gap_queries/test.gap.requests.jsonl --out raw/test.gap.raw.jsonl
# sea-qplan search-convert raw/ --out-dir data/sea-queries-v2/responses/round2/rewrites

# 6. Round-2: merge Round-2 search responses into Round-1 pools & score only new docs (GPU)
sea-qplan r2-pool --smoke                    # pass --planner data/sea-queries-v2/round2_queries/planner.jsonl to skip step 4
sea-qplan r2-rerank --size 8B --device cuda:0 --smoke

# 7. Round-2: fact-by-fact document selection (V0–V3; V3 is the winning strategy)
sea-qplan r2-select-pairs --smoke
sea-qplan r2-select-score --size 8B --device cuda:0 --smoke
sea-qplan r2-select --eval-coverage --smoke

# 8. Round-2: incremental evaluation & Round 1 vs Round 2 (V3) report
sea-qplan r2-eval --variant V3 --max-usd 15 --smoke
sea-qplan r2-report --variant V3 --smoke
```
