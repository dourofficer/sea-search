# Step 3: gap detection against the fact-judge labels, and the new queries (full)

Built by `src/g2_eval.py`; no API calls.

## Question-level agreement: planner found / missing vs fact-judge labels

Unit: question (1,371 with a valid planner output). Compared: the planner says some fact is missing (it marked at least one of its facts missing) vs some gold fact is stated by none of the 10 documents the planner saw (previous campaign's fact-judge labels, judged on the document text cut at 3,000 characters). Setup: deepseek-v4.1-flash planner, thinking off, 8B top-10 round-1 documents, text cut at 1,500 characters.

| op | n | agree % | planner: none missing, gold: some missing (n) | % of n | planner: some missing, gold: none missing (n) | % of n | gold: some missing (n) | of these, planner: some missing % |
|---|---|---|---|---|---|---|---|---|
| all | 1371 | 89.2 | 29 | 2.1 | 119 | 8.7 | 701 | 95.9 |
| single | 433 | 87.3 | 13 | 3.0 | 42 | 9.7 | 183 | 92.9 |
| bridge | 225 | 91.1 | 0 | 0.0 | 20 | 8.9 | 159 | 100.0 |
| comparison | 221 | 93.7 | 3 | 1.4 | 11 | 5.0 | 40 | 92.5 |
| chain | 57 | 87.7 | 0 | 0.0 | 7 | 12.3 | 50 | 100.0 |
| temporal | 210 | 88.6 | 10 | 4.8 | 14 | 6.7 | 99 | 89.9 |
| years_between | 225 | 87.6 | 3 | 1.3 | 25 | 11.1 | 170 | 98.2 |

Same, but a gold fact counts as stated only when the judge's evidence quote lies within the first 1,500 characters the planner saw (276 quotes could not be located and count as stated).

| op | n | agree % | planner: none missing, gold: some missing (n) | % of n | planner: some missing, gold: none missing (n) | % of n | gold: some missing (n) | of these, planner: some missing % |
|---|---|---|---|---|---|---|---|---|
| all | 1371 | 91.6 | 42 | 3.1 | 73 | 5.3 | 760 | 94.5 |
| single | 433 | 88.7 | 19 | 4.4 | 30 | 6.9 | 201 | 90.5 |
| bridge | 225 | 93.8 | 2 | 0.9 | 12 | 5.3 | 169 | 98.8 |
| comparison | 221 | 94.6 | 4 | 1.8 | 8 | 3.6 | 44 | 90.9 |
| chain | 57 | 96.5 | 0 | 0.0 | 2 | 3.5 | 55 | 100.0 |
| temporal | 210 | 88.6 | 14 | 6.7 | 10 | 4.8 | 107 | 86.9 |
| years_between | 225 | 93.8 | 3 | 1.3 | 11 | 4.9 | 184 | 98.4 |

## Planner facts

Compared: number of facts the planner listed vs the question's gold hop count.

| op | n | planner fact count = hops (n) | % |
|---|---|---|---|
| single | 433 | 387 | 89.4 |
| bridge | 225 | 197 | 87.6 |
| comparison | 221 | 219 | 99.1 |
| chain | 57 | 53 | 93.0 |
| temporal | 210 | 204 | 97.1 |
| years_between | 225 | 146 | 64.9 |

Facts the planner marked found with a document id: 1,809; the cited document supports some gold fact of the question (fact-judge label) for 1,699 (93.9%).

## New queries

Unit: question. New queries kept after post-processing (at most 4 per question).

| op | n | new queries | mean per question | questions with 0 (n) | questions with 0 % |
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

Language of the new queries (country = the language of the question's country; other local = another Southeast Asian language the round-1 rewriter named):

| role | queries (n) | % |
|---|---|---|
| country | 819 | 49.2 |
| other_local | 13 | 0.8 |
| en | 834 | 50.1 |

| language | queries (n) | % |
|---|---|---|
| en | 834 | 50.1 |
| ms | 242 | 14.5 |
| fil | 207 | 12.4 |
| th | 197 | 11.8 |
| id | 186 | 11.2 |

Queries with a capitalised word or number that is not in the planner's input (rough check for names written from memory; Thai script not checked): 64.
