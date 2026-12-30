---
language: [th, id, vi, ms, fil, en]
task_categories: [question-answering, text-retrieval]
pretty_name: SEA Queries v2
configs:
- config_name: native
  default: true
  data_files: [{split: test, path: test.jsonl}]
- config_name: xlang
  data_files: [{split: test, path: test.xlang.jsonl}]
- config_name: pool
  data_files: [{split: train, path: pool.jsonl}]
- config_name: corpus
  data_files: [{split: corpus, path: corpus.jsonl}]
---

# SEA Queries v2

> **Not yet reviewed by humans.** The native-speaker spot-check (10% per language, Malay and Filipino first) has not happened; the sample sheet is in `review/`. `meta.review` is null on every row.
>
> **Locality (S5) is deferred.** No independent web search was available, so `locality` and every `facts[*].stated_in` are `null`, the 60%-local-only selection quota was not applied, and the uniqueness check in S4 compared facts only against the entity's Wikipedia pages in other languages (not web search results).

Search questions written natively in Thai, Indonesian, Vietnamese, Malay and Filipino. Each question has a short gold answer, the facts needed to reach it, and the pages (gold documents) that state each fact. Questions were generated backwards from pages chosen first (`notes/wp1.1.md`), filtered by programmatic checks, a closed-book test, a grounded and leave-one-out test, a uniqueness check and a criteria checklist (`src/criteria/v2/`).

## Files

| File | Rows | Content |
|---|---|---|
| `test.jsonl` | 450 | Native questions: the question is in the language of its gold pages. |
| `test.xlang.jsonl` | 1622 | Cross-language variants of test questions (en + the other SEA languages); gold pages unchanged. |
| `pool.jsonl` | 23 | Training pool (th, id, vi only); no entity shared with the test set. |
| `corpus.jsonl` | 801 | The gold pages (full text) of test and pool questions. |
| `names.jsonl` | 827 | Name table: every stored name of each entity, per language. |
| `review/spotcheck*.csv` | 210 | Sample for the native-speaker spot-check (not yet done). |


## Questions per language and tier

| lang | T1 | T2 | T3 | native total | variants (from this lang) |
|---|---|---|---|---|---|
| th | 30 | 30 | 30 | 90 | 289 |
| id | 30 | 30 | 30 | 90 | 323 |
| vi | 30 | 30 | 30 | 90 | 346 |
| ms | 30 | 30 | 30 | 90 | 348 |
| fil | 30 | 30 | 30 | 90 | 316 |


Operations in the test set: T1 single: 150, T2 bridge: 73, T2 comparison: 77, T3 chain: 21, T3 temporal: 65, T3 years_between: 64


Non-Wikipedia gold page: 383 of 450 native questions.


## Pass rates of every stage

### Funnel per language and tier

| cell | paths | S3 jobs | S3 generator skip/error | S3 candidates | paths dropped (S2 recheck) | S4 input | S4.1 programmatic | S4.2 closed-book | S4.3 grounded+LOO | S4.4 unique+criteria | after dedup | S6 selected | S7 variants passed/attempted | candidates per usable item |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| th-T1 | 121 | 66 | 4 | 62 | 0 | 62 | 52 | 39 | 35 | 34 | 34 | 30 | 76/150 | 1.8 |
| th-T2 | 250 | 125 | 0 | 125 | 0 | 125 | 97 | 74 | 59 | 43 | 41 | 30 | 100/150 | 3.0 |
| th-T3 | 254 | 143 | 0 | 143 | 0 | 143 | 105 | 93 | 57 | 38 | 33 | 30 | 113/150 | 4.3 |
| id-T1 | 121 | 74 | 1 | 73 | 0 | 73 | 65 | 39 | 38 | 33 | 33 | 30 | 111/150 | 2.2 |
| id-T2 | 281 | 112 | 0 | 112 | 0 | 112 | 98 | 58 | 53 | 41 | 42 | 30 | 108/150 | 2.7 |
| id-T3 | 254 | 79 | 0 | 79 | 0 | 79 | 71 | 63 | 49 | 39 | 36 | 30 | 104/150 | 2.2 |
| vi-T1 | 231 | 86 | 14 | 72 | 0 | 72 | 70 | 45 | 39 | 31 | 31 | 30 | 107/150 | 2.3 |
| vi-T2 | 250 | 118 | 0 | 118 | 2 | 118 | 94 | 53 | 42 | 34 | 31 | 30 | 122/150 | 3.8 |
| vi-T3 | 254 | 76 | 0 | 76 | 2 | 76 | 61 | 54 | 44 | 36 | 35 | 30 | 117/150 | 2.2 |
| ms-T1 | 133 | 50 | 2 | 48 | 0 | 48 | 45 | 39 | 36 | 33 | 32 | 30 | 115/150 | 1.5 |
| ms-T2 | 250 | 76 | 0 | 76 | 0 | 76 | 67 | 53 | 42 | 34 | 35 | 30 | 103/150 | 2.2 |
| ms-T3 | 515 | 119 | 0 | 119 | 0 | 119 | 93 | 80 | 66 | 54 | 50 | 30 | 130/150 | 2.4 |
| fil-T1 | 141 | 74 | 2 | 72 | 0 | 72 | 67 | 49 | 44 | 39 | 38 | 30 | 101/150 | 1.9 |
| fil-T2 | 609 | 140 | 0 | 140 | 0 | 140 | 133 | 77 | 66 | 47 | 51 | 30 | 97/150 | 2.7 |
| fil-T3 | 305 | 114 | 0 | 114 | 0 | 114 | 109 | 80 | 55 | 42 | 36 | 30 | 118/150 | 3.2 |


`paths` = S2 paths of the cell; S3 generates one candidate per job (a job = one path; only part of the paths is used when a cell has more than it needs, preferring paths with a low S2 risk penalty and a non-Wikipedia page); paths flagged by the S2 recheck were dropped before any model call.


`candidates per usable item` = S4 input / verified items left after near-duplicate removal: the oversampling ratio this build implies (n/a where nothing survived).


S4 counts are by the candidate's original tier; T3 items demoted to T2 in step 3 are counted in their T3 row (11 demoted).

### S3 generation

- jobs 1452, candidates 1429, skipped 27 ({"s2_recheck": 4, "generator_skip": 23}); oversampling ratio: per-cell table in src/sea_v2/common.py

### S4 filters

| step | in | pass | pass rate |
|---|---|---|---|
| 1 programmatic | 1429 | 1227 | 0.859 |
| 2 closed-book (flash x3) | 1227 | 896 | 0.73 |
| 3 grounded + leave-one-out (pro) | 896 | 725 | 0.809 |
| 4 uniqueness + criteria (pro) | 725 | 578 | 0.797 |


Rejection reasons (count of candidates; a step-1 candidate can have several):

- step1: compound_question 79, hidden_name_in_question 35, question_lang 19, fact_answer_not_in_quote 18, comparison_answer_not_named_in_question 18, comparison_answer_wrong 12, answer_differs_from_path_value 10, refers_to_article 8, answer_in_question 7, quote_not_in_page 6, now_word 5, compared_value_in_question 4, answer_not_short 2
- step2: closed_book_flash 331
- step3: grounded_wrong 143, page_not_necessary 28
- step4: criteria_fail 80, uniqueness_conflict 67

Mean pro closed-book rate over verified items: 0.16 (stored per item in `meta.closed_book.pro`; a flag, not a filter).

### S6 selection

- 13 verified items were excluded by hand after the gate review before S7 (a reviewer read samples of every language; `outputs/sea-queries-v2/full/s6_exclude.json`):

| cand_id | reason |
|---|---|
| fil-T1-single-000067-v0 | gate review 2026-11-25: future tense ('magaganap') and answer without year: not time-stable |
| fil-T2-bridge-000155-v0 | gate review 2026-11-25: ambiguous entity: several Philippine municipalities are named San Vicente |
| fil-T3-chain-000001-v0 | gate review 2026-11-25: page 2 already states the province (Maasin, capital of Southern Leyte), page 3 is not needed (S7 grader H3-2) |
| id-T2-bridge-000018-v0 | gate review 2026-11-25: two questions in one ('kota mana ... provinsi apa'); evidence quote for the birthplace is a figurative 'lahir' sentence (the page states 'kelahiran Medan' elsewhere) |
| ms-T1-single-000043-v0 | gate review 2026-11-25: under-specified: no occasion/date for the turtle hatchling release, many releases happen at Rantau Abang |
| th-T2-comparison-000048-v0 | gate review 2026-11-25: ambiguous entity: 'สถานีดอนเมือง' can be the 1898 Don Mueang railway station, not only the 2021 Red Line station |
| th-T3-years_between-000073-v0 | gate review 2026-11-25: asks for the year(s) AND the difference ('...ปีใด/ปีไหน ห่างกันกี่ปี'); the answer is only the difference, so a reply stating the years first is scored wrong |
| th-T3-years_between-000017-v0 | gate review 2026-11-25: asks for the year(s) AND the difference ('...ปีใด/ปีไหน ห่างกันกี่ปี'); the answer is only the difference, so a reply stating the years first is scored wrong |
| th-T3-years_between-000057-v0 | gate review 2026-11-25: several questions in one (which channel / same year as 7HD? / ...); the answer is only the year difference |
| th-T3-chain-000045-v0 | gate review 2026-11-25 (post-S7 check of variants): two questions in one (which institution / founded in which year); the answer is only the year |
| th-T3-years_between-000033-v0 | gate review 2026-11-25: asks for the year(s) AND the difference ('...ปีใด/ปีไหน ห่างกันกี่ปี'); the answer is only the difference, so a reply stating the years first is scored wrong |
| vi-T2-bridge-000057-v0 | gate review 2026-11-25: not time-stable: Hoi An has belonged to Da Nang, not Quang Nam province, since the 2025 province merger |
| vi-T3-chain-000005-v0 | gate review 2026-11-25: two questions in one (which river AND which sea); the answer covers only the sea |

- verified 565 (after those exclusions), after near-duplicate removal (bge-m3, cos >= 0.92; same path; same entities+answer) 558, selected 450, pool 23 ({"id": 10, "th": 11, "vi": 2}); target per cell 30.


The local-only quota is disabled (S5 deferred).

### S7 cross-language variants

- 450 test questions translated (cap per cell: None), 2250 variants attempted, 1622 passed.

- Outcomes: {"attempted": 2250, "passed": 1622, "dropped_script_check": 225, "dropped_back_translation": 76, "passed_after_regeneration": 238, "dropped_criteria": 172, "dropped_closed_book": 153, "llm_error": 2}

| target language | attempted | passed |
|---|---|---|
| en | 450 | 312 |
| fil | 360 | 270 |
| id | 360 | 254 |
| ms | 360 | 252 |
| th | 360 | 269 |
| vi | 360 | 265 |


Failed criteria items among variants dropped at grading: {"OUT-6": 44, "H1-4": 25, "H2-3": 13, "OUT-4": 40, "H2-7": 3, "OUT-2": 19, "OUT-3": 38, "H3-1": 9, "H3-3": 17, "H3-7": 11, "H1-2": 9, "H3-4": 4, "H1-1": 6, "H1-3": 12, "H1-6": 8, "OUT-1": 23, "OUT-5": 3, "H2-1": 7, "H2-2": 3, "H2-4": 2, "H2-5": 3, "H2-6": 2, "H3-5": 2, "H3-6": 1, "H3-2": 4, "H1-5": 2}


### Spot-check sample

| review language | native | translated |
|---|---|---|
| ms | 9 of 90 | 26 of 252 |
| fil | 9 of 90 | 27 of 270 |
| th | 9 of 90 | 27 of 269 |
| id | 9 of 90 | 26 of 254 |
| vi | 9 of 90 | 27 of 265 |
| en | 0 of 0 | 32 of 312 |


## Build notes

- **Build of 2026-11-25, target 30 per language x tier** (450 native questions, x5 variants = 2,250), not the
  design's 50 (`config.FINAL_PER_CELL = 30`). Inputs: S1-S2 full run (`outputs/sea-queries-v2/full/`, 3,969 paths sized as
  30 x FULL_RATIO x 1.3 per cell). The 4 paths flagged by the S2 recheck (`s2_recheck.jsonl`, `ok: false`) were
  dropped before any model call (S3 skip reason `s2_recheck`).
- **S3/S4 in two waves.** On the day of the build the proxy billed about 1.8x the measured price table for a while
  (17:13-17:50; about 1.0x before and after), so S3/S4 ran in waves instead of all 30 x FULL_RATIO candidates at
  once: wave 1 = 30% of 30 x FULL_RATIO per cell (914 jobs), wave 2 = top-ups of the cells below ~34 usable items,
  sized from each cell's measured yield (538 jobs). 1,452 of the 3,965 usable paths were used; the rest are spare.
  Inside a cell, S3 takes ops round-robin and, inside an op, paths with a lower S2 risk penalty (`sel.penalty`)
  first, then paths with a non-Wikipedia page (`s3_generate.path_rank`). Per-wave reports:
  `outputs/sea-queries-v2/full/reports/s{3,4}.wave1.json`, `s4.wave2.json`.
- Reasoning ("thinking") was off on every call except the S4 step-3 grounded call (all gold pages) of `bridge`,
  `chain` and `years_between` candidates, which used `reasoning_effort: low` (decided 2026-11-25 after
  `outputs/sea-queries-v2/exp_reasoning/report.md`). Leave-one-out calls ran with reasoning off. Concurrency 6.
- S5 (locality) is deferred: `locality` and `facts[*].stated_in` are null and the local-only quota was not applied.
- **Gate review before S7.** A reviewer read 50 selected questions (8+ per language, every op) with their facts,
  evidence and check results. No systematic defect was found (language, evidence support, ops, years_between
  arithmetic and answer matching were right in every sampled item); 12 verified items with item-level defects
  (ambiguous names, a Vietnamese province merged in 2025, two questions in one, an unnecessary page) were excluded
  by hand, and one more two-in-one question was excluded after reading S7 variants (13 in all,
  `outputs/sea-queries-v2/full/s6_exclude.json`, listed under S6 below); each was replaced by another verified item of its cell.
  The reviewed sample suggests that unreviewed items still carry item-level issues at a rate of roughly 10-15%
  (ambiguity, missing year, awkward wording): the native-speaker spot-check matters.
- Known limitations seen in the review: some web gold pages are low-quality pages (auto-generated `*.web.app`
  pages for 9 of the 383 web gold pages of the test set, 5 Filipino and 4 Indonesian, often with an English evidence sentence); leave-one-out
  with reasoning off sometimes misses a page that is not needed (an earlier page already states the next entity);
  in comparison/temporal questions the closed-book test counts a guess as correct only with the right values, so
  in about 60% of them the closed-book reader names the right entity (see `meta.closed_book`); a few T1 questions
  from news pages lack a year or occasion. The S3 generator refused T1 web pages that are not about their entity.
- **S7** translated all 450 test questions into the 5 other languages (2,250 variants, budget allowed all
  targets). 1,622 passed. Two variants (en and fil of `id-T3-temporal-0000460`) were not graded: the provider's
  content filter blocks the grading call (`finish_reason: content_filter`, 6 attempts each); they are counted as
  `llm_error`. 99 of the 225 script-check drops come from one interaction: the first translation stated the
  country in a way that changed the meaning ("who was born first in Thailand"), the back-translation judge
  rejected it, and the regenerated translation dropped the country, which the script check requires.
- Money (account balance delta, authoritative): S3-S8 of this build $71.70 (S3 $5.72, S4 $28.95, S6/S8 $0,
  S7 $37.04 incl. the re-translation of one replacement item), plus $1.82 for the 31-path end-to-end smoke run
  before the build (scale `fullsmoke`, its own ledger); $73.57 in all by the account balance. The usage table below
  covers scale `full` only.
- The native-speaker spot-check has not happened.


## API usage and cost

22545 API calls recorded for this build scale (cache hits not counted); 29,383,838 input tokens, 310,372 reasoning tokens, 4,905,878 visible output tokens. Money billed (account balance delta over the runs): $71.70; estimated from measured per-token prices: $71.51. Details: `notes/api-usage/sea-queries-v2/full/summary.md`.

| step | calls | input tokens | reasoning tokens | output tokens | median latency s | estimated USD |
|---|---|---|---|---|---|---|
| s3.generate | 1655 | 4,531,372 | 0 | 800,134 | 4.32 | $3.683 |
| s4.closed_book_flash | 2502 | 347,907 | 0 | 41,964 | 2.17 | $0.232 |
| s4.closed_book_flash_judge | 525 | 279,972 | 0 | 22,321 | 2.93 | $0.694 |
| s4.closed_book_pro | 1692 | 394,467 | 0 | 30,459 | 2.71 | $0.972 |
| s4.closed_book_pro_judge | 329 | 168,490 | 0 | 15,120 | 2.98 | $0.428 |
| s4.criteria | 720 | 2,951,412 | 0 | 613,946 | 11.67 | $9.391 |
| s4.grounded | 476 | 1,274,278 | 0 | 43,278 | 3.52 | $2.769 |
| s4.grounded [low] | 399 | 1,427,108 | 310,372 | 42,314 | 8.04 | $6.895 |
| s4.grounded_judge | 57 | 31,324 | 0 | 2,695 | 3.0 | $0.079 |
| s4.loo | 1336 | 3,086,904 | 0 | 119,066 | 3.55 | $5.561 |
| s4.loo_judge | 4 | 2,289 | 0 | 171 | 2.84 | $0.006 |
| s4.uniqueness | 687 | 1,485,817 | 0 | 135,263 | 4.21 | $3.764 |
| s7.back_translate | 2252 | 865,445 | 0 | 180,037 | 3.33 | $2.811 |
| s7.closed_book_flash | 4030 | 564,410 | 0 | 62,532 | 2.16 | $0.357 |
| s7.closed_book_flash_judge | 935 | 484,013 | 0 | 41,209 | 2.93 | $1.215 |
| s7.criteria | 2091 | 9,303,118 | 0 | 2,110,170 | 13.33 | $30.415 |
| s7.translate | 2855 | 2,185,512 | 0 | 645,199 | 2.98 | $2.237 |


## Question format

One JSON object per line (`test.jsonl`, `pool.jsonl`). Fields added in v2 are marked *v2*.

```json
{
  "id": "th-T2-bridge-0001230",       // <lang>-<tier>-<op>-<S2 path number><variant>; suffix d = demoted from T3
  "lang": "th",                       // language of the question: th | id | vi | ms | fil (+ en in xlang)
  "tier": "T2",                       // T1 | T2 | T3 (number of gold pages)
  "op": "bridge",                     // single | bridge | comparison | chain | temporal | years_between
  "question": "...",
  "answer": "...",                    // Thai year answers are Buddhist-era years; the CE year is an alias
  "answer_type": "place",             // v2: person|place|organisation|work|date|year|number|other
  "answer_value": null,               // v2: CE ISO date/year for dates, plain number for numbers, else null
  "aliases": ["..."],                 // other accepted forms of the same value
  "facts": [                          // one per hop, in reasoning order
    {"sub_question": "...", "answer": "...", "url": "...", "doc_id": "wiki:th:123",
     "evidence": "exact sentence(s) of the page that state the fact",
     "stated_in": null}               // v2: languages the fact is stated in (S5, deferred: null)
  ],
  "sub_questions": ["..."],
  "gold": [                           // the pages that state the facts, same order
    {"url": "...", "doc_id": "...", "title": "...", "lang": "th", "source": "wikipedia",  // wikipedia | web
     "qid": "Q...", "role": "A --[director]--> B", "evidence": "...",
     "text": "passage of the page around the evidence", "fetched_at": "...", "revid": 123}
  ],
  "entities": ["Q...", "Q..."],
  "country": "TH",                    // v2: TH | ID | VN | MY | BN | PH
  "assumes_country": false,           // v2: true if the question relies on the reader assuming the country
  "locality": null,                   // v2: local-only | en-available | multi (S5, deferred: null)
  "meta": {
    "type": "work", "popularity": "torso",
    "hidden_names": ["..."], "hidden_qids": ["Q..."],     // entities the question describes without naming
    "path_id": "...", "cand_id": "...", "has_web": false,
    "tier_original": "T3", "demoted_from": {"tier": "T3", "op": "chain"},   // v2: set when S4 demoted a T3
    "closed_book": {"flash": {"correct": 0, "n": 2, "rate": 0.0, "answers": []},
                    "pro":   {"correct": 1, "n": 3, "rate": 0.333, "answers": []}},   // v2
    "closed_book_correct": false,     // flash correct >= 2 of 3 (always false in test: those were dropped)
    "closed_book_pro_rate": 0.333,
    "model_returned": {"generate": "deepseek-v4.1-flash-1017", "...": "..."},          // v2
    "checks": {"step1_repairs": [], "grounded_answer": "...", "leave_one_out": [],
               "uniqueness": {"status": "ok|no_xref_pages", "conflicts": [], "sources": {}},
               "criteria": {"verdict": "PASS", "items": [{"id": "IN-1", "verdict": "PASS"}]}},
    "review": null                    // filled by the native-speaker spot-check (not yet done)
  }
}
```

A cross-language variant (`test.xlang.jsonl`) has the same fields, with these differences:

- `id` is the source id plus a language suffix; `src_id` and `src_lang` point back to the source.
- `lang`, `question`, `answer`, `aliases` and the sub-questions and answers in `facts` are in the variant's
  language; `facts[*].answer_src` / `sub_question_src` keep the source-language forms.
- `aliases` also contains the source answer and aliases, so an answer in either language scores as correct.
- `gold`, `entities` and `country` are those of the source question. Every entity name in a variant comes from
  the name table (checked by code); when the source relied on the reader assuming the country, the variant
  states it.
- `meta.translation` holds the back-translation, its judgement, the names used and the number of attempts;
  `meta.closed_book.flash` is the closed-book test of the variant itself; `meta.checks.criteria` is the
  `out_lang.md` grading.

## Corpus format

```json
{"doc_id": "wiki:th:12345", "url": "...", "title": "...", "lang": "th", "lang_score": 0.99,
 "source": "wikipedia", "qid": "Q...", "fetched_at": "...", "revid": 123, "text": "full page text"}
```
Every `gold[*].doc_id` / `facts[*].doc_id` is the `doc_id` of exactly one corpus row.

## Notes for use

- Score a predicted answer against `answer` and `aliases`. Dates: compare at the precision of the gold value
  (`answer_value`). Thai Buddhist-era year = CE + 543.
- Another page may state the same fact; `facts` lets retrieval be scored per fact rather than per URL.
- Filter on `meta.closed_book_pro_rate` to measure retrieval without the stronger model's own knowledge.


## Models

Generation and translation: `deepseek-v4.1-flash`; verification: `deepseek-v4-pro`; closed-book reader: `deepseek-v4.1-flash`. The model name returned by the API is stored on every row in `meta.model_returned`. Models returned in this build: deepseek-v4-pro-0813, deepseek-v4.1-flash-1017.

Reasoning ("thinking") was disabled (`thinking: {type: disabled}`) on every call except the S4 step-3 grounded call (all gold pages) of the multi-hop ops, which used `reasoning_effort: low` (config `LLM_REASONING`: `s4.grounded.bridge`, `s4.grounded.chain`, `s4.grounded.years_between`; decided 2026-11-25 after `outputs/sea-queries-v2/exp_reasoning/report.md`). Leave-one-out, closed-book, judges, uniqueness, grading, generation and translation ran with reasoning off. Recorded calls: 22146 of 22545 with reasoning off (0 of them still reported reasoning tokens); with reasoning on: `s4.grounded` (low) 399.


Built 2026-11-25 22:47 by `src/sea_v2/s8_release.py --scale full`.
