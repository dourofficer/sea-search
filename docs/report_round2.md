# Query Planning - SEA Queries v2, with one round of gap queries

## 1. Introduction

This study measures how much query rewriting improves a search-and-answer pipeline on Thai, Indonesian, Malay, Filipino and English questions about Southeast Asia. A rewriter turns each question into several search queries (translations and sub-queries), every query is searched, and the 5 best documents from all results are given to the answer model. It repeats, on SEA Queries v2, the study first run on SEA Queries v1. It then adds one extra search round: a planner reads the round-1 results, finds the facts still missing and writes new queries for them, and the 5 documents are chosen fact by fact.

Rewriting raises QA accuracy from 24.8% to 49.6% on 1,371 questions, with the same number of documents per answer. The share of questions whose 5 documents state every needed fact rises from 9.6% to 38.4%. Translations give the larger part of the gain: for 1-hop questions, adding translations of the question raises fact coverage from 17.5% to 49.9%. Sub-queries add a further 12.2 points of full coverage on 2- and 3-hop questions.

One extra round raises QA accuracy from 49.6% to 61.0% (+11.4 points). Not answered falls from 39.4% to 27.4%; wrong answers rise from 11.0% to 11.7%. The share of questions whose 5 documents state every fact rises from 38.4% to 55.7%. The largest gains are on years-between (16.0% to 48.0% correct) and bridge questions (38.7% to 61.3%); chain questions rise from 19.3% to 26.3%.

The Gemini web app, with Google Search turned on, answers 87.2% of the same questions correctly. Its wrong rate (11.2%) is close to the pipeline's (11.7%), but it leaves only 1.5% of questions unanswered, against 27.4%. The gap is largest on chain, years-between and bridge questions, where the pipeline with round 2 reaches 26.3% to 61.3% and Gemini 91.2% to 97.3%. Gemini is weakest on 1-hop questions (66.5%).

## 2. Setup

### Datasets

**SEA Queries v2** (`original/test.jsonl` and `original/test.xlang.jsonl`, without the Vietnamese questions). 1,371 search questions about Thailand, Indonesia, Malaysia, Brunei and the Philippines.

- 360 questions are native: written in Thai, Indonesian, Malay or Filipino (90 each), the language of the web pages that hold their answers.
- 1,011 questions are translations of the native ones into another of these languages or English (English 247, Thai 196, Indonesian 190, Malay 182, Filipino 196). Their gold pages stay in the native language, so these questions test cross-language search.
- Each question has a short gold answer with aliases, and a list of facts a complete answer needs. A fact is a sub-question, its answer, and the gold page that states it.
- A question needs 1, 2 or 3 facts (hops): 433 are 1-hop, 446 are 2-hop and 492 are 3-hop. The 1,371 questions need 2,801 facts in total.
- Each question has one of six operations: single (433, 1-hop), bridge (225) and comparison (221) for 2-hop, chain (57), temporal (210) and years-between (225) for 3-hop.
- The dataset has not yet been reviewed by native speakers.

**Rewrites** (`rewrites/`). For each question, a list of search queries written by a language model that saw only the question.

- The first query is always the original question, unchanged.
- A translation is the whole question in another language: the language of the country the question is about, and English.
- A sub-query asks for one fact of the question. It is written for questions that name several entities or chain several facts.
- The 1,371 questions have 8,096 queries: 1,371 originals, 2,110 translations and 4,615 sub-queries, 5.9 queries per question on average.

**Round-2 queries** (`round-2/`). For each question, the new queries written by the gap planner after round 1.

- 1,666 queries for 791 questions; 580 questions get none, because the planner found every fact in the round-1 documents. Per question: 1 query for 13 questions, 2 for 727, 3 for 5, 4 for 46.
- By operation: single 437, bridge 357, comparison 97, chain 122, temporal 235, years-between 418.
- By language: English 834, Malay 242, Filipino 207, Thai 197, Indonesian 186.
- The planner marks a question as missing a fact for 95.9% of the 701 questions where some gold fact is stated by none of its 10 input documents (fact-judge labels), and agrees with those labels on 89.2% of all questions.

### Pipeline

```
                 question
                    │
                    ▼
     ┌─────────────────────────────┐
     │ 1. Rewriter (LLM)           │   original + translations + sub-queries
     └─────────────────────────────┘   (5.9 queries per question)
                    │
                    ▼
     ┌─────────────────────────────┐
     │ 2. Web search API           │   one search per query,
     └─────────────────────────────┘   up to 5 documents each
                    │
                    ▼
     ┌─────────────────────────────┐
     │ 3. Pool and rerank          │   merge, remove duplicates (28.4 documents
     └─────────────────────────────┘   per question), rank
                    │
                    ▼
     ┌─────────────────────────────┐   round 2 only: reads the question, its
     │ 4. Gap planner (LLM)        │   queries and the top 10 documents; marks
     └─────────────────────────────┘   facts found or missing; writes queries
                    │                  (1.2 per question; none for 580)
                    ▼
     ┌─────────────────────────────┐
     │ 5. Web search API           │   one search per new query,
     └─────────────────────────────┘   up to 5 documents each
                    │
                    ▼
     ┌─────────────────────────────┐   round 2 only: add the new documents
     │ 6. Pool and choose by fact  │   (34.0 per question); one document per
     └─────────────────────────────┘   found fact and per missing fact, then
                    │                  fill to 5
                    ▼
     ┌─────────────────────────────┐
     │ 7. Answer model (LLM)       │   reads the question and the 5 documents
     └─────────────────────────────┘
                    │
                    ▼
                  answer
```

1. **Rewriter.** One LLM call per question produces the queries described above.
2. **Web search API.** A web search service that takes one query with a language and a region (following the question's country) and returns up to 5 web pages. Each page comes with its URL, title and an extract of its text. Each query is searched once and separately. 6 of the 8,096 searches returned no documents, one of them an original query.
3. **Pool and rerank.** The documents returned for all queries of a question are merged and duplicates (same URL) removed. A reranker scores each document against the original question. Without round 2, the 5 highest-scoring documents are kept. Document text is capped at 3,000 characters, which cuts 23.9% of the pooled documents.
4. **Gap planner.** One LLM call per question (deepseek-v4.1-flash, thinking off, temperature 0). It sees the question, its round-1 queries and the 10 round-1 documents ranked highest by the reranker, each cut to 1,500 characters. It lists the facts needed, marks each found (with the document and value) or missing, and writes at most 4 new queries. A chain gets queries only for its earliest missing fact, with the values of earlier found facts written into the query (for example the name of the entity a document gave for hop 1). Each missing fact gets one query in the language of the question's country and one in English. It sees no gold data. Prompt: `prompts/gap_planner_prompt.md`.
5. **Web search API, round 2.** The same service and the same language and region mapping. All 1,666 searches returned documents: 8,329 documents, of which 7,654 are new to their question's pool after removing duplicates (9.7 per question with new queries) and 614 were already in it.
6. **Pool and choose by fact.** The round-2 documents join the round-1 pool under the same rules (URL duplicates removed, 3,000-character cap), returning 5 documents after two rounds.
7. **Answer model.** An LLM receives the question, the search queries and the 5 documents (title and text), under a production-style assistant prompt. The prompt tells it to answer from the documents and to say so when they do not contain the answer.

### Baselines

- **Original queries.** Steps 1, 3 and 4 to 6 are skipped: the question is searched as it is, and its documents (at most 5, in the search engine's order) go to the answer model.
- **Rewrites.** Steps 1 to 3 and 7 (round 1 only).
- **Rewrites + round 2.** The full pipeline above. Other ways of choosing the 5 documents in step 6 are compared in Table 2b; the round-1 way (rank the whole pool against the original question) is reported in the appendix "Round 2 with the round-1 reranking".
- **Gemini.** Gemini web app (gemini.google.com), "Everyday help" mode, Google Search tool turned on, collected 2026-12-02 to 2026-12-03 from a signed-in account. Gemini uses its own search and model, so this is a comparison of whole systems. It is measured on QA accuracy only.
- **Held fixed between Original queries, Rewrites and Rewrites + round 2.** The search API, at most 5 documents per answer, the reranker model and its instruction, the answer model and its prompt, the judges, and the 3,000-character cap. Rewrites and Rewrites + round 2 give the answer model the same list of queries (the round-1 queries); only the documents differ.

### Models

| Role | Model |
|---|---|
| Rewriter | deepseek-v4.1-flash, thinking on, temperature 0 (`rewrite.py`) |
| Reranker | Qwen3-Reranker-8B, fp16, with the model card's prompt and default instruction |
| Gap planner (round 2) | deepseek-v4.1-flash, thinking off, temperature 0, JSON output (`prompts/gap_planner_prompt.md`) |
| Answer model | deepseek-v4.1-flash, thinking off, temperature 0 |
| Answer judge | deepseek-v4.1-flash, thinking off |
| Fact judge | deepseek-v4.1-flash, thinking off |
| Gemini baseline | Gemini web app, "Everyday help" mode, Google Search on |

### Metrics

- **QA accuracy.** The answer judge compares each answer with the gold answer and its aliases and labels it correct, wrong, or not answered (the model said it could not find the answer).
- **Fact coverage.** The fact judge reads every pooled document of a question and lists, for each gold fact, the documents that state it. A fact is covered when at least one of the 5 documents given to the answer model states it. "Facts covered" is the share of all facts; "all facts covered" is the share of questions with every fact covered.
- **Gemini.** Gemini's answers are judged by the same answer judge, as returned (with their inline source labels). Gemini shows only short excerpts (about 220 characters, 2.6 per answer) of the pages it cites, so its fact coverage is not measured.

## 3. Experiments

### Table 1. QA accuracy

Compared: answers produced from the original query's documents, from the rewrites' 5 documents, and from the 5 documents after round 2, and Gemini's answers, on all 1,371 questions. Each answer is labelled correct, wrong or not answered.

| System | n | Correct % | Wrong % | Not answered % |
|---|---|---|---|---|
| Original queries | 1,371 | 24.8 | 7.4 | 67.8 |
| Rewrites | 1,371 | 49.6 | 11.0 | 39.4 |
| Rewrites + round 2 | 1,371 | 61.0 | 11.7 | 27.4 |
| Gain, rewrites over original (points) | | +24.8 | +3.6 | −28.4 |
| Gain, round 2 over rewrites (points) | | +11.4 | +0.7 | −12.0 |
| Gemini | 1,371 | 87.2 | 11.2 | 1.5 |

- Rewrites double QA accuracy, from 24.8% to 49.6%. The answer model sees the same number of documents in both systems, so the gain comes from better documents.
- Round 2 adds 11.4 points (680 to 836 questions correct). Wrong answers rise by 0.7 points, not answered falls by 12.0 points.
- Gemini answers 26.2 points more questions correctly than the pipeline with round 2 (37.6 points without it). The difference lies in the questions the pipeline leaves unanswered (27.4%).

### Table 2. Fact coverage

Compared: the 5 documents of each system, on all 1,371 questions (2,801 facts). A ceiling is a whole pool before choosing: the coverage a perfect choice with no limit of 5 would reach. The round-1 pool has 28.4 documents per question, the pool after round 2 34.0.

| Documents | n | Facts covered % | All facts covered % |
|---|---|---|---|
| Original queries | 1,371 | 18.6 | 9.6 |
| Rewrites | 1,371 | 60.7 | 38.4 |
| Rewrites + round 2 | 1,371 | 73.3 | 55.7 |
| Ceiling: whole pool, rewrites | 1,371 | 74.0 | 54.3 |
| Ceiling: whole pool, rewrites + round 2 | 1,371 | 81.6 | 68.1 |
| Gain, rewrites over original (points) | | +42.1 | +28.8 |
| Gain, round 2 over rewrites (points) | | +12.6 | +17.3 |
| Gain in the ceiling from round 2 (points) | | +7.6 | +13.8 |
| Gap, rewrites + round 2 to its ceiling (points) | | 8.3 | 12.4 |

- Rewrites raise the share of questions with every fact covered from 9.6% to 38.4%; round 2 raises it to 55.7%.
- With round 2, the 5 documents cover every fact for more questions (55.7%) than the whole round-1 pool did (54.3%).
- The gap between the 5 documents and the pool shrinks from 15.9 points (round 1) to 12.4 points.

### Table 3. QA accuracy by language and number of hops

Compared: the systems of Table 1, with the 1,371 questions split by the language the question is written in and by its number of hops. Values are the share of questions answered correctly; the round-2 gain is Rewrites + round 2 over Rewrites.

| Language | Hops | n | Original % | Rewrites % | Rewrites + round 2 % | Gain from round 2 (points) | Gemini % |
|---|---|---|---|---|---|---|---|
| Thai | 1 | 96 | 17.7 | 56.2 | 58.3 | +2.1 | 64.6 |
| Thai | 2 | 93 | 29.0 | 60.2 | 72.0 | +11.8 | 98.9 |
| Thai | 3 | 97 | 19.6 | 43.3 | 51.5 | +8.2 | 88.7 |
| Indonesian | 1 | 87 | 24.1 | 56.3 | 58.6 | +2.3 | 65.5 |
| Indonesian | 2 | 90 | 26.7 | 58.9 | 75.6 | +16.7 | 97.8 |
| Indonesian | 3 | 103 | 33.0 | 46.6 | 63.1 | +16.5 | 96.1 |
| Malay | 1 | 83 | 21.7 | 34.9 | 37.3 | +2.4 | 71.1 |
| Malay | 2 | 91 | 24.2 | 52.7 | 67.0 | +14.3 | 98.9 |
| Malay | 3 | 98 | 20.4 | 42.9 | 63.3 | +20.4 | 98.0 |
| Filipino | 1 | 89 | 10.1 | 49.4 | 50.6 | +1.2 | 67.4 |
| Filipino | 2 | 95 | 28.4 | 58.9 | 72.6 | +13.7 | 98.9 |
| Filipino | 3 | 102 | 20.6 | 41.2 | 59.8 | +18.6 | 94.1 |
| English | 1 | 78 | 24.4 | 43.6 | 46.2 | +2.6 | 64.1 |
| English | 2 | 77 | 42.9 | 55.8 | 68.8 | +13.0 | 98.7 |
| English | 3 | 92 | 31.5 | 43.5 | 66.3 | +22.8 | 98.9 |
| All | 1 | 433 | 19.4 | 48.5 | 50.6 | +2.1 | 66.5 |
| All | 2 | 446 | 29.8 | 57.4 | 71.3 | +13.9 | 98.7 |
| All | 3 | 492 | 25.0 | 43.5 | 60.8 | +17.3 | 95.1 |

- Rewrites improve accuracy in all 15 language-and-hop groups, by 12.0 to 39.3 points.
- Round 2 improves all 15 groups: by 1.2 to 2.6 points for 1-hop questions, 11.8 to 16.7 points for 2-hop and 8.2 to 22.8 points for 3-hop questions.
- With round 2, 3-hop questions (60.8%) are answered almost as well as 2-hop questions (71.3%) and better than 1-hop questions (50.6%).
- Gemini varies little by language (83.9% for Thai to 90.1% for Malay over all hops). It is weakest on 1-hop questions (66.5%) and near perfect on 2-hop (98.7%) and 3-hop (95.1%) (Table 7).

### Table 4. Fact coverage by language and number of hops

Compared: the systems of Table 2 and the same split as Table 3. Values are the share of questions whose 5 documents cover every fact; the last two columns are the whole-pool ceilings.

| Language | Hops | n | Original % | Rewrites % | Rewrites + round 2 % | Gain from round 2 (points) | Ceiling, rewrites % | Ceiling, rewrites + round 2 % |
|---|---|---|---|---|---|---|---|---|
| Thai | 1 | 96 | 14.6 | 61.5 | 65.6 | +4.1 | 62.5 | 66.7 |
| Thai | 2 | 93 | 11.8 | 49.5 | 67.7 | +18.2 | 61.3 | 78.5 |
| Thai | 3 | 97 | 1.0 | 17.5 | 37.1 | +19.6 | 45.4 | 55.7 |
| Indonesian | 1 | 87 | 25.3 | 60.9 | 63.2 | +2.3 | 62.1 | 64.4 |
| Indonesian | 2 | 90 | 10.0 | 45.6 | 70.0 | +24.4 | 60.0 | 82.2 |
| Indonesian | 3 | 103 | 1.9 | 16.5 | 41.7 | +25.2 | 51.5 | 69.9 |
| Malay | 1 | 83 | 20.5 | 47.0 | 49.4 | +2.4 | 48.2 | 51.8 |
| Malay | 2 | 91 | 4.4 | 42.9 | 62.6 | +19.7 | 57.1 | 73.6 |
| Malay | 3 | 98 | 2.0 | 19.4 | 42.9 | +23.5 | 46.9 | 67.3 |
| Filipino | 1 | 89 | 10.1 | 57.3 | 59.6 | +2.3 | 57.3 | 59.6 |
| Filipino | 2 | 95 | 2.1 | 38.9 | 67.4 | +28.5 | 57.9 | 80.0 |
| Filipino | 3 | 102 | 0.0 | 12.7 | 42.2 | +29.5 | 43.1 | 62.7 |
| English | 1 | 78 | 24.4 | 57.7 | 61.5 | +3.8 | 59.0 | 62.8 |
| English | 2 | 77 | 20.8 | 48.1 | 67.5 | +19.4 | 57.1 | 76.6 |
| English | 3 | 92 | 4.3 | 15.2 | 43.5 | +28.3 | 48.9 | 69.6 |
| All | 1 | 433 | 18.7 | 57.0 | 60.0 | +3.0 | 58.0 | 61.2 |
| All | 2 | 446 | 9.4 | 44.8 | 67.0 | +22.2 | 58.7 | 78.3 |
| All | 3 | 492 | 1.8 | 16.3 | 41.5 | +25.2 | 47.2 | 65.0 |

- After round 2, 60.0% of 1-hop questions have every fact covered, against 67.0% of 2-hop and 41.5% of 3-hop questions.
- Round 2 raises full coverage of 2- and 3-hop questions by 22.2 and 25.2 points, in every language (18.2 to 29.5 points).
- 1-hop questions gain 3.0 points: the round-2 queries find the missing fact for few of them (14 of 182 missing facts, Table 10).

### Table 5. QA accuracy and fact coverage by operation

Compared: the systems of Tables 1 and 2, with the 1,371 questions split by operation. "Correct" is the share of questions answered correctly, including Gemini's; "all facts" is the share of questions whose documents cover every fact, with the whole-pool ceilings (not measured for Gemini).

| Operation | Hops | n | Correct, original % | Correct, rewrites % | Correct, rewrites + round 2 % | Correct, Gemini % | All facts, original % | All facts, rewrites % | All facts, rewrites + round 2 % | All facts, ceiling, rewrites % | All facts, ceiling, rewrites + round 2 % |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Single | 1 | 433 | 19.4 | 48.5 | 50.6 | 66.5 | 18.7 | 57.0 | 60.0 | 58.0 | 61.2 |
| Bridge | 2 | 225 | 20.0 | 38.7 | 61.3 | 97.3 | 6.2 | 24.9 | 61.3 | 30.7 | 66.2 |
| Comparison | 2 | 221 | 39.8 | 76.5 | 81.4 | 100.0 | 12.7 | 65.2 | 72.9 | 87.3 | 90.5 |
| Chain | 3 | 57 | 5.3 | 19.3 | 26.3 | 91.2 | 0.0 | 10.5 | 29.8 | 15.8 | 33.3 |
| Temporal | 3 | 210 | 44.3 | 79.5 | 83.8 | 97.6 | 2.4 | 24.3 | 41.4 | 71.9 | 75.2 |
| Years-between | 3 | 225 | 12.0 | 16.0 | 48.0 | 93.8 | 1.8 | 10.2 | 44.4 | 32.0 | 63.6 |

- Years-between questions gain most: +32.0 points correct (16.0% to 48.0%) and +34.2 points all facts (10.2% to 44.4%).
- Bridge questions: +22.6 points correct (38.7% to 61.3%), +36.4 points all facts (24.9% to 61.3%), 4.9 points below their ceiling.
- Chain questions: +7.0 points correct (19.3% to 26.3%); all facts covered rises from 10.5% to 29.8%, against a ceiling of 33.3%. The planner writes queries only for the earliest missing fact of a chain, so the last facts of most chains are still not searched.
- Comparison (+4.9 points), temporal (+4.3) and single (+2.1) questions gain least.
- Gemini's largest leads remain on chain (91.2% against 26.3%), years-between (93.8% against 48.0%) and bridge (97.3% against 61.3%).

### Table 6. QA accuracy, native and cross-language questions

Compared: the systems of Table 1 on native questions (written in the language of their gold pages) and cross-language questions (translated into another language).

| Questions | n | Original % | Rewrites % | Rewrites + round 2 % | Gain from round 2 (points) | Gemini % |
|---|---|---|---|---|---|---|
| Native | 360 | 34.7 | 51.4 | 61.9 | +10.5 | 86.9 |
| Cross-language | 1,011 | 21.3 | 49.0 | 60.6 | +11.6 | 87.3 |

- The original queries lose 13.4 points on cross-language questions; rewriting recovers almost all of that loss (51.4% against 49.0%).
- Round 2 adds 10.5 points to native and 11.6 points to cross-language questions.
- Gemini is as accurate on cross-language questions as on native ones.

### Table 7. Gemini's answers by number of hops

Compared: Gemini's three labels for each number of hops.

| Hops | n | Correct % | Wrong % | Not answered % |
|---|---|---|---|---|
| 1 | 433 | 66.5 | 28.6 | 4.8 |
| 2 | 446 | 98.7 | 1.3 | 0.0 |
| 3 | 492 | 95.1 | 4.9 | 0.0 |

All 21 questions Gemini leaves unanswered are 1-hop, and so are 124 of its 154 wrong answers. 1-hop questions ask for one fact from one specific page, often a small or local one, while multi-hop questions chain facts about better-known entities. In one checked case (`ms-T1-single-0000570`), Gemini gave a current 2026 date where the gold answer is a 2024 one, so gold answers from older pages may count some up-to-date answers as wrong. Neither explanation has been measured.

### Table 8. Questions answered correctly by each pair of systems

Compared: for each question, whether Gemini and one other system answered it correctly. n = 1,371.

| | Gemini vs Rewrites + round 2 | Gemini vs Rewrites | Gemini vs Original |
|---|---|---|---|
| Both correct | 797 (58.1%) | 646 (47.1%) | 327 (23.9%) |
| Only Gemini correct | 399 (29.1%) | 550 (40.1%) | 869 (63.4%) |
| Only the other system correct | 39 (2.8%) | 34 (2.5%) | 13 (0.9%) |
| Neither correct | 136 (9.9%) | 141 (10.3%) | 162 (11.8%) |

- Round 2 moves a net 151 questions from "only Gemini correct" to "both correct".
- The pipeline with round 2 answers correctly 39 questions that Gemini gets wrong. 136 questions (9.9%) are answered correctly by neither.


### Ablation 1. Which translations help 1-hop questions

Round 1 only. Compared: four sets of queries for the same 355 questions, which are all 1-hop questions written in Thai, Indonesian, Malay or Filipino (native and translated). For each set, the documents returned for those queries are pooled and reranked to 5, and fact coverage is measured. Row 1 uses the original query only. Sub-queries are left out of every row, so the rows differ only in which translations are added. A 1-hop question has one fact, so there is one coverage column.

| Queries used | n | Facts covered % | Gain over row 1 (points) |
|---|---|---|---|
| (1) Original query | 355 | 17.5 | |
| (2) Original + English translation | 355 | 32.1 | +14.6 |
| (3) Original + translation into the gold page's language | 355 | 39.4 | +21.9 |
| (4) Original + all translations | 355 | 49.9 | +32.4 |

Translations raise 1-hop fact coverage by 32.4 points. The gold-language translation alone gives 21.9 points and the English translation alone 14.6, and using all translations gives more than either.

The rewriter produced a translation into the gold page's language for 209 of the 355 questions; the other questions are either already in that language (120) or received no such translation, and for them row 3 equals row 1. On those 209 questions, coverage is 5.3% with the original query, 22.5% with the English translation added and 42.6% with the gold-language translation added. Searching in the language of the answer's pages is therefore the most valuable single rewrite.

### Ablation 2. Translations and sub-queries for 2- and 3-hop questions

Round 1 only. Compared: three sets of queries for the same 769 questions, which are all 2- and 3-hop questions written in Thai, Indonesian, Malay or Filipino (native and translated; 1,938 facts). Documents are pooled and reranked to 5 as in Ablation 1. Row 2 adds every translation of the question, and row 3 adds the sub-queries as well, which is the full set of rewrites.

| Queries used | n | All facts covered % | Facts covered % |
|---|---|---|---|
| (1) Original query | 769 | 4.0 | 14.6 |
| (2) Original + all translations | 769 | 17.6 | 46.3 |
| (3) Original + all translations + sub-queries | 769 | 29.8 | 61.4 |

Translations add 31.7 points of facts covered and sub-queries a further 15.1 points (46.3% to 61.4%). Sub-queries also raise the share of questions with every fact covered by 12.2 points (17.6% to 29.8%). Both kinds of rewrite are needed for multi-hop questions.

The sub-queries are written in several languages (of 3,285, 1,600 are English, 452 Thai, 423 Malay, 411 Indonesian and 381 Filipino), so row 3 measures decomposition as the rewriter performs it, not decomposition in a single language.

## 4. Cost

| Step | LLM calls | Input tokens | Output tokens | Cost |
|---|---|---|---|---|
| Rewriting | 1,371 | 1,019,266 | 1,804,239 | $3.35 (estimated) |
| Answers | 5,375 | 58,740,115 | 907,539 | $13.34 |
| Fact judge | 4,428 | 26,948,059 | 465,418 | $14.31 |
| Answer judge | 5,374 | 2,665,407 | 176,505 | $1.60 |
| Ablation rejudging | 26 | 30,952 | 1,859 | $0.02 |
| Answer judge, Gemini answers | 1,371 | 654,339 | 44,031 | $0.74 |
| Round 2: gap planner | 1,391 | 7,531,802 | 191,446 | $7.12 |
| Round 2: fact judge, new documents | 866 | 5,319,520 | 64,962 | $5.01 |
| Round 2: answers | 577 | 6,300,898 | 92,196 | $1.45 |
| Round 2: answer judge | 577 | 281,893 | 19,034 | $0.18 |
| Round 2, appendix system (V0): answers | 312 | 3,384,847 | 59,243 | $1.57 |
| Round 2, appendix system (V0): answer judge | 312 | 161,728 | 10,245 | $0.19 |

- **Total billed for answers and judges, round 1:** $30.00 for 16,574 calls, with no reasoning tokens.
- **Pipeline answers and judges, round 1:** $29.26 for 15,203 calls. 40.8% of the 88.4 million input tokens were served from the provider's prompt cache. A 20-question trial run before the full run cost a further $0.86.
- **Rewriting:** 1,563,997 of its output tokens are reasoning tokens, because the rewriter runs with thinking on. Its cost is estimated from token counts.
- **Round 2, gap planner:** $7.12 billed in all ($0.21 for two 20-question trial runs, 40 calls; $6.91 for the full run, 1,351 calls). The full run used 7,314,202 input tokens (344,832 from the prompt cache), 185,016 output tokens (mean 136.9, median 139 per call) and no reasoning tokens, in 12.5 minutes. The bill was 1.81 times the price-table estimate ($3.82), the daytime rate of this provider.
- **Round 2, fact judge on the new documents:** $5.01 billed, including a 20-question trial run ($0.13); 1.81 times the estimate (daytime). Output per call: mean 76.2, median 42 tokens. No reasoning tokens.
- **Round 2, answers and answer judge of the main system:** $1.64 billed for 1,154 calls, including a 20-question trial run ($0.06); 1.00 times the estimate (evening). Output per call: answers mean 159.8 (median 147) tokens, answer judge 33.0 (32). No reasoning tokens. Full run 9.7 minutes. Only the 577 questions whose 5 documents differ from both round 1 and the appendix system were answered.
- **Round 2, appendix system:** answers and answer judge $1.76 billed (daytime rate), including a 20-question trial run.
- **Round 2 in total:** $15.54 billed (planner $7.12, fact judge $5.01, main system $1.64, appendix system $1.76). The searches are not included.
- **Reranking:** Qwen3-Reranker-8B scored 38,948 question-document pairs in 82.9 minutes on two RTX 3090 cards in round 1. Round 2 added 7,654 pairs against the original question in 16.5 minutes (31.6 GPU-minutes) and 16,628 (document, round-2 query) pairs for choosing by fact in 33.6 minutes (65.4 GPU-minutes).
- **Answers:** in round 1, four answers were generated per question (the original-query system and three rerankers, see the appendix).
- **Judging Gemini's answers:** 32.1 output tokens per call on average (median 31), 8.1 minutes. The bill was 1.84 times the price-table estimate ($0.41). The cost of collecting Gemini's answers is not included.

## 5. Discussion

### Limits

1. **Chain questions remain mostly unsolved.** After round 2, 26.3% of chain questions are answered correctly and every fact is in the pool for 33.3%. The planner writes queries only for the earliest missing fact of a chain, so the last fact of most chains is never searched.
2. **The 5 documents still miss facts that are in the pool.** Every fact is in the pool for 68.1% of questions, in the 5 documents for 55.7%. The gap is largest for temporal questions (41.4% against 75.2%), which need three facts about three named entities in 5 documents.
3. **The models are too large for production.** Rewrites come from deepseek-v4.1-flash with thinking on, and the planner is the same model with thinking off. Round 2 adds one LLM call, a second search round and 30.7 more reranker scorings per question with round-2 queries (24,282 pairs for 791 questions).
4. **Gemini may know answers without searching.** Many multi-hop questions are built from well-known pages such as Wikipedia, which Gemini's model may have seen in training. Its high multi-hop accuracy may not come from search.
5. **The questions may be too easy.** Gemini answers 98.7% of 2-hop and 95.1% of 3-hop questions correctly, and 100.0% of comparison questions. At this level the benchmark separates Gemini from the pipeline but cannot show where a stronger system still fails.

### Next steps

1. **More rounds for chains.** The round-1 report proposed an iterative search loop. One loop round, with documents chosen by fact, raises accuracy by 11.4 points, and by 22.6 to 32.0 points on bridge and years-between questions. Chain questions gain 7.0 points and their pool still lacks a fact for 66.7% of them; a second round, searching for the fact the first round's documents now name, is the next test.

## Appendix: reranker size

Compared: the full pipeline with three sizes of reranker in step 3, and two reference rows without a reranker, on all 1,371 questions, plus the pipeline with round 2 (8B reranker, chosen by fact and with the round-1 reranking). Everything else is as in Tables 1 and 2: each configuration keeps 5 documents, except the whole pools. "Pool ranked by search rank" keeps the 5 pooled documents with the best rank in any query's search results (the search responses carry no score). The reference rows have fact coverage only, because no answers were generated for them. The main text uses Qwen3-Reranker-8B.

| Configuration | n | Correct % | Wrong % | Not answered % | Facts covered % | All facts covered % |
|---|---|---|---|---|---|---|
| Original queries | 1,371 | 24.8 | 7.4 | 67.8 | 18.6 | 9.6 |
| Rewrites, Qwen3-Reranker-0.6B | 1,371 | 47.0 | 12.0 | 41.0 | 58.9 | 35.3 |
| Rewrites, Qwen3-Reranker-4B | 1,371 | 50.5 | 11.3 | 38.2 | 61.5 | 39.6 |
| Rewrites, Qwen3-Reranker-8B | 1,371 | 49.6 | 11.0 | 39.4 | 60.7 | 38.4 |
| Rewrites + round 2, Qwen3-Reranker-8B, round-1 reranking (V0) | 1,371 | 52.7 | 10.9 | 36.4 | 63.1 | 42.5 |
| Rewrites + round 2, Qwen3-Reranker-8B, chosen by fact | 1,371 | 61.0 | 11.7 | 27.4 | 73.3 | 55.7 |
| Rewrites, pool ranked by search rank | 1,371 | – | – | – | 48.8 | 27.3 |
| Rewrites, whole pool (28.4 documents) | 1,371 | – | – | – | 74.0 | 54.3 |
| Rewrites + round 2, whole pool (34.0 documents) | 1,371 | – | – | – | 81.6 | 68.1 |

The choice of reranker changes accuracy by 3.5 points (47.0% to 50.5%), against 22.2 points or more between any reranker and the original queries. The 4B reranker is as good as the 8B one (50.5% against 49.6% correct) at 61% of its time. A reranker is needed: ranking the pool by search rank covers every fact for 27.3% of questions, against 35.3% to 39.6% with a reranker. Round 2 chosen by fact (61.0%) is 10.5 points above the best reranker without round 2.

Reranking time on two RTX 3090 cards: 38,948 pairs in 11.1 minutes for 0.6B, 50.7 minutes for 4B and 82.9 minutes for 8B; round 2 added 7,654 pairs (16.5 minutes) and 16,628 pairs (33.6 minutes) for 8B.
