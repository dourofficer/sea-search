# Gap queries v2: summary

Planner: deepseek-v4.1-flash, thinking off, temperature 0, JSON output, one call per question. Input: the question, its round-1 queries and the 10 round-1 documents ranked highest by Qwen3-Reranker-8B (title, URL, text cut at 1,500 characters); no gold data. Output: facts found / missing and at most 4 new queries per question for the missing facts. No search was run here.

## 1. Planner run: API usage and cost

Compared: the smoke runs (20 questions each; run 1 = prompt v1, run 2 = prompt v2) and the full run (1,371 questions, prompt v2). Billed = change of the account's used quota around the run; estimated = tokens x the price table `sea_v2.config.LLM_PRICES`.

| run | questions (n) | API calls (n) | cache hits (n) | input tok | cached input tok | reasoning tok | output tok | output tok mean | output tok median | wall s | billed USD | estimated USD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| smoke 1 | 20 | 20 | 0 | 108,230 | 0 | 0 | 3,279 | 163.9 | 174.0 | 13.9 | 0.1092 | 0.0600 |
| smoke 2 | 20 | 20 | 0 | 109,370 | 2,304 | 0 | 3,151 | 157.6 | 173.5 | 14.4 | 0.1020 | 0.0592 |
| full 1 | None | 975 | 15 | 5,260,133 | 239,616 | 0 | 131,505 | 134.9 | 137 | 514.7 | 4.9962 | 2.7492 |
| full 2 | 1371 | 376 | 995 | 2,054,069 | 105,216 | 0 | 53,511 | 142.3 | 143.5 | 234.9 | 1.9104 | 1.0717 |
| total |  | 1391 |  |  |  | 0 |  |  |  | 777.9 | 7.1178 | 3.9401 |

Projection from smoke run 2: $4.12 estimated, $7.10 at the smoke's billed/estimated ratio (1.723); cap $5.00 over smoke + full.

## 2. Gap detection vs fact-judge labels (question level)

Unit: question with a valid planner output (n = 1,371). Compared: planner marked some fact missing vs some gold fact is stated by none of the planner's 10 documents (previous campaign's fact-judge labels, made on text cut at 3,000 characters).

| op | n | agree % | planner: none missing, gold: some missing (n) | % of n | planner: some missing, gold: none missing (n) | % of n | gold: some missing (n) | of these, planner: some missing % |
|---|---|---|---|---|---|---|---|---|
| all | 1371 | 89.2 | 29 | 2.1 | 119 | 8.7 | 701 | 95.9 |
| single | 433 | 87.3 | 13 | 3.0 | 42 | 9.7 | 183 | 92.9 |
| bridge | 225 | 91.1 | 0 | 0.0 | 20 | 8.9 | 159 | 100.0 |
| comparison | 221 | 93.7 | 3 | 1.4 | 11 | 5.0 | 40 | 92.5 |
| chain | 57 | 87.7 | 0 | 0.0 | 7 | 12.3 | 50 | 100.0 |
| temporal | 210 | 88.6 | 10 | 4.8 | 14 | 6.7 | 99 | 89.9 |
| years_between | 225 | 87.6 | 3 | 1.3 | 25 | 11.1 | 170 | 98.2 |

Same comparison, gold fact counted as stated only when the judge's evidence quote lies in the first 1,500 characters the planner saw (276 quotes not located, counted as stated):

| op | n | agree % | planner: none missing, gold: some missing (n) | % of n | planner: some missing, gold: none missing (n) | % of n | gold: some missing (n) | of these, planner: some missing % |
|---|---|---|---|---|---|---|---|---|
| all | 1371 | 91.6 | 42 | 3.1 | 73 | 5.3 | 760 | 94.5 |

Found facts with a document id: n = 1,809; cited document supports a gold fact of the question: 1,699 (93.9%).

## 3. New queries

Unit: question. Queries kept after post-processing (allowed language, not a round-1 repeat, for a missing fact, at most 4).

| op | questions (n) | new queries (n) | mean per question | questions with 0 (n) | questions with 0 % |
|---|---|---|---|---|---|
| all | 1371 | 1666 | 1.22 | 580 | 42.3 |
| single | 433 | 437 | 1.01 | 221 | 51.0 |
| bridge | 225 | 357 | 1.59 | 46 | 20.4 |
| comparison | 221 | 97 | 0.44 | 173 | 78.3 |
| chain | 57 | 122 | 2.14 | 0 | 0.0 |
| temporal | 210 | 235 | 1.12 | 107 | 51.0 |
| years_between | 225 | 418 | 1.86 | 33 | 14.7 |

| new queries per question | questions (n) |
|---|---|
| 0 | 580 |
| 1 | 13 |
| 2 | 727 |
| 3 | 5 |
| 4 | 46 |

| query language role | queries (n) | % |
|---|---|---|
| country | 819 | 49.2 |
| other_local | 13 | 0.8 |
| en | 834 | 50.1 |

| query language | queries (n) | % |
|---|---|---|
| en | 834 | 50.1 |
| ms | 242 | 14.5 |
| fil | 207 | 12.4 |
| th | 197 | 11.8 |
| id | 186 | 11.2 |

Dropped in post-processing: {"repeat": 10, "nothing_missing": 2}. Invalid planner outputs: 0. Queries with a capitalised word or number absent from the planner input: 64.

## 4. Files for the search API

| file | rows (n) | content |
|---|---|---|
| results/gap_queries/test.gap.requests.jsonl | 410 | one search request per row, round-1 request fields (native questions) |
| results/gap_queries/test.xlang.gap.requests.jsonl | 1256 | same, cross-language questions |
| results/gap_queries/test.gap.jsonl | 196 | round-1 variants schema, kind gap (native) |
| results/gap_queries/test.xlang.gap.jsonl | 595 | round-1 variants schema, kind gap (cross-language) |
