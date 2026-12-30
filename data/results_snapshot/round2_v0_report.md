# Round 2 (gap queries) vs round 1: report tables

Built by `src/g7_report.py`. Round 1 = rewrites, Qwen3-Reranker-8B top 5 (previous campaign). Rounds 1+2 = round-1 pool plus round-2 documents, same reranker, top 5; new answers only where the top 5 changed. Percentages with one decimal; differences in points.

## Overall

| system | n | correct % | wrong % | not answered % | facts top 5 % | all facts top 5 % | facts top 10 % | all facts top 10 % | facts pool % | all facts pool % | pool size |
|---|---|---|---|---|---|---|---|---|---|---|---|
| round 1 | 1371 | 49.6 | 11.0 | 39.4 | 60.7 | 38.4 | 70.0 | 48.9 | 74.0 | 54.3 | 28.4 |
| rounds 1+2 | 1371 | 52.7 | 10.9 | 36.4 | 63.1 | 42.5 | 75.1 | 57.8 | 81.6 | 68.1 | 34.0 |
| difference (points) |  | +3.1 | -0.1 | -3.0 | +2.4 | +4.1 | +5.1 | +8.9 | +7.6 | +13.8 | +5.6 |
| Gemini | 1371 | 87.2 | 11.2 | 1.5 | – | – | – | – | – | – | – |

## By operation

| op | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Single (1 hops) | 433 | 48.5 | 50.8 | +2.3 | 15.0 | 15.9 | 36.5 | 33.3 | 66.5 | 57.0 | 60.0 | 57.0 | 60.0 | +3.0 | 58.0 | 61.2 | 18.9 | 23.4 |
| Bridge (2 hops) | 225 | 38.7 | 48.0 | +9.3 | 8.4 | 7.6 | 52.9 | 44.4 | 97.3 | 53.6 | 61.1 | 24.9 | 37.3 | +12.4 | 30.7 | 66.2 | 23.5 | 31.1 |
| Comparison (2 hops) | 221 | 76.5 | 78.3 | +1.8 | 9.5 | 7.7 | 14.0 | 14.0 | 100.0 | 82.1 | 83.3 | 65.2 | 67.4 | +2.2 | 87.3 | 90.5 | 31.1 | 33.0 |
| Chain (3 hops) | 57 | 19.3 | 19.3 | +0.0 | 15.8 | 15.8 | 64.9 | 64.9 | 91.2 | 43.9 | 45.0 | 10.5 | 12.3 | +1.8 | 15.8 | 33.3 | 31 | 41.5 |
| Temporal (3 hops) | 210 | 79.5 | 79.5 | +0.0 | 12.4 | 12.9 | 8.1 | 7.6 | 97.6 | 68.3 | 68.9 | 24.3 | 26.2 | +1.9 | 71.9 | 75.2 | 40.0 | 44.8 |
| Years-between (3 hops) | 225 | 16.0 | 19.1 | +3.1 | 4.9 | 4.9 | 79.1 | 76.0 | 93.8 | 51.1 | 52.3 | 10.2 | 12.4 | +2.2 | 32.0 | 63.6 | 37.5 | 46.2 |

## By language and hops

| language, hops | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Thai, 1 | 96 | 56.2 | 57.3 | +1.1 | 13.5 | 15.6 | 30.2 | 27.1 | 64.6 | 61.5 | 65.6 | 61.5 | 65.6 | +4.1 | 62.5 | 66.7 | 19.4 | 23.3 |
| Thai, 2 | 93 | 60.2 | 64.5 | +4.3 | 6.5 | 5.4 | 33.3 | 30.1 | 98.9 | 71.0 | 75.3 | 49.5 | 55.9 | +6.4 | 61.3 | 78.5 | 28.4 | 32.8 |
| Thai, 3 | 97 | 43.3 | 44.3 | +1.0 | 10.3 | 11.3 | 46.4 | 44.3 | 88.7 | 57.7 | 60.1 | 17.5 | 22.7 | +5.2 | 45.4 | 55.7 | 37.9 | 45.2 |
| Indonesian, 1 | 87 | 56.3 | 58.6 | +2.3 | 13.8 | 13.8 | 29.9 | 27.6 | 65.5 | 60.9 | 63.2 | 60.9 | 63.2 | +2.3 | 62.1 | 64.4 | 19.3 | 23.0 |
| Indonesian, 2 | 90 | 58.9 | 63.3 | +4.4 | 6.7 | 5.6 | 34.4 | 31.1 | 97.8 | 68.9 | 74.4 | 45.6 | 53.3 | +7.7 | 60.0 | 82.2 | 27.3 | 32.0 |
| Indonesian, 3 | 103 | 46.6 | 47.6 | +1.0 | 7.8 | 7.8 | 45.6 | 44.7 | 96.1 | 57.6 | 57.9 | 16.5 | 17.5 | +1.0 | 51.5 | 69.9 | 38.5 | 45.1 |
| Malay, 1 | 83 | 34.9 | 38.6 | +3.7 | 14.5 | 16.9 | 50.6 | 44.6 | 71.1 | 47.0 | 49.4 | 47.0 | 49.4 | +2.4 | 48.2 | 51.8 | 18.0 | 23.8 |
| Malay, 2 | 91 | 52.7 | 58.2 | +5.5 | 11.0 | 8.8 | 36.3 | 33.0 | 98.9 | 64.8 | 67.6 | 42.9 | 48.4 | +5.5 | 57.1 | 73.6 | 27.7 | 32.4 |
| Malay, 3 | 98 | 42.9 | 43.9 | +1.0 | 7.1 | 7.1 | 50.0 | 49.0 | 98.0 | 58.8 | 58.5 | 19.4 | 18.4 | -1.0 | 46.9 | 67.3 | 38.1 | 45.4 |
| Filipino, 1 | 89 | 49.4 | 50.6 | +1.2 | 13.5 | 12.4 | 37.1 | 37.1 | 67.4 | 57.3 | 59.6 | 57.3 | 59.6 | +2.3 | 57.3 | 59.6 | 19.9 | 24.8 |
| Filipino, 2 | 95 | 58.9 | 65.3 | +6.4 | 13.7 | 11.6 | 27.4 | 23.2 | 98.9 | 65.8 | 70.5 | 38.9 | 48.4 | +9.5 | 57.9 | 80.0 | 27.8 | 33.1 |
| Filipino, 3 | 102 | 41.2 | 42.2 | +1.0 | 15.7 | 16.7 | 43.1 | 41.2 | 94.1 | 56.2 | 58.2 | 12.7 | 15.7 | +3.0 | 43.1 | 62.7 | 38.7 | 46.2 |
| English, 1 | 78 | 43.6 | 47.4 | +3.8 | 20.5 | 21.8 | 35.9 | 30.8 | 64.1 | 57.7 | 61.5 | 57.7 | 61.5 | +3.8 | 59.0 | 62.8 | 17.7 | 22.0 |
| English, 2 | 77 | 55.8 | 63.6 | +7.8 | 6.5 | 6.5 | 37.7 | 29.9 | 98.7 | 68.2 | 72.7 | 48.1 | 55.8 | +7.7 | 57.1 | 76.6 | 24.5 | 29.5 |
| English, 3 | 92 | 43.5 | 46.7 | +3.2 | 5.4 | 4.3 | 51.1 | 48.9 | 98.9 | 57.6 | 58.0 | 15.2 | 17.4 | +2.2 | 48.9 | 69.6 | 35.7 | 43.1 |
| All, 1 | 433 | 48.5 | 50.8 | +2.3 | 15.0 | 15.9 | 36.5 | 33.3 | 66.5 | 57.0 | 60.0 | 57.0 | 60.0 | +3.0 | 58.0 | 61.2 | 18.9 | 23.4 |
| All, 2 | 446 | 57.4 | 63.0 | +5.6 | 9.0 | 7.6 | 33.6 | 29.4 | 98.7 | 67.7 | 72.1 | 44.8 | 52.2 | +7.4 | 58.7 | 78.3 | 27.3 | 32.1 |
| All, 3 | 492 | 43.5 | 44.9 | +1.4 | 9.3 | 9.6 | 47.2 | 45.5 | 95.1 | 57.6 | 58.5 | 16.3 | 18.3 | +2.0 | 47.2 | 65.0 | 37.8 | 45.0 |

## By language

| language | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Thai | 286 | 53.1 | 55.2 | +2.1 | 10.1 | 10.8 | 36.7 | 33.9 | 83.9 | 62.7 | 66.0 | 42.7 | 47.9 | +5.2 | 56.3 | 66.8 | 28.6 | 33.8 |
| Indonesian | 280 | 53.6 | 56.1 | +2.5 | 9.3 | 8.9 | 37.1 | 35.0 | 87.1 | 61.6 | 63.9 | 39.6 | 43.2 | +3.6 | 57.5 | 72.1 | 28.9 | 34.0 |
| Malay | 272 | 43.8 | 47.1 | +3.3 | 10.7 | 10.7 | 45.6 | 42.3 | 90.1 | 59.0 | 60.1 | 35.7 | 37.9 | +2.2 | 50.7 | 64.7 | 28.5 | 34.5 |
| Filipino | 286 | 49.7 | 52.4 | +2.7 | 14.3 | 13.6 | 36.0 | 33.9 | 87.4 | 59.5 | 62.4 | 35.3 | 40.2 | +4.9 | 52.4 | 67.5 | 29.2 | 35.2 |
| English | 247 | 47.4 | 52.2 | +4.8 | 10.5 | 10.5 | 42.1 | 37.2 | 87.9 | 60.8 | 63.0 | 38.9 | 43.3 | +4.4 | 54.7 | 69.6 | 26.5 | 32.2 |

## Native vs cross-language

| set | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| native | 360 | 51.4 | 54.4 | +3.0 | 13.9 | 13.3 | 34.7 | 32.2 | 86.9 | 60.8 | 64.0 | 40.0 | 45.0 | +5.0 | 55.3 | 69.2 | 25.5 | 30.7 |
| xlang | 1011 | 49.0 | 52.0 | +3.0 | 10.0 | 10.1 | 41.0 | 37.9 | 87.3 | 60.7 | 62.8 | 37.9 | 41.6 | +3.7 | 54.0 | 67.8 | 29.4 | 35.2 |

## Questions with and without round-2 queries

| set | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| with_queries | 791 | 24.1 | 29.5 | +5.4 | 11.5 | 11.4 | 64.3 | 59.2 | 83.8 | 45.1 | 48.9 | 11.0 | 18.1 | +7.1 | 23.8 | 47.7 | 29.0 | 38.6 |
| without_queries | 580 | 84.3 | 84.3 | +0.0 | 10.3 | 10.3 | 5.3 | 5.3 | 91.9 | 85.7 | 85.7 | 75.9 | 75.9 | +0.0 | 96.0 | 96.0 | 27.7 | 27.7 |

## Questions whose top 5 changed

| set | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| changed | 312 | 17.0 | 30.4 | +13.4 | 12.8 | 12.5 | 70.2 | 57.1 | 73.4 | 37.6 | 50.5 | 13.5 | 31.4 | +17.9 | 18.6 | 38.1 | 23.2 | 33.2 |
| unchanged | 1059 | 59.2 | 59.2 | +0.0 | 10.5 | 10.5 | 30.3 | 30.3 | 91.3 | 65.9 | 65.9 | 45.8 | 45.8 | +0.0 | 64.9 | 77.0 | 29.9 | 34.2 |

## Transitions (round 1 -> rounds 1+2), all 1,371 questions

| round 1 \ rounds 1+2 | correct | wrong | not answered |
|---|---|---|---|
| correct | 675 | 3 | 2 |
| wrong | 6 | 140 | 5 |
| not_answered | 41 | 7 | 492 |

## Displacement and answers

```
{
 "questions_top5_changed": 312,
 "questions_top5_set_changed": 312,
 "questions_top5_order_only": 0,
 "r1_top5_docs_displaced": 550,
 "r1_top5_docs": 6855,
 "displaced_per_changed_question_mean": 1.76,
 "displaced_dist": {
  "1": 159,
  "2": 94,
  "3": 39,
  "4": 14,
  "5": 6
 },
 "new_docs_in_top5": 550,
 "facts_lost_from_top5": 10,
 "facts_gained_in_top5": 76,
 "questions_all_facts_lost": 2,
 "questions_all_facts_gained": 58,
 "new_answers": 312,
 "new_answers_identical_text": 0,
 "identical_text_verdict_changed": 0,
 "blocked_or_invalid_r12": 0
}
```

## Where round-1 facts were and where they are now

| round-1 location | n | share % | now top 5 | now pool, not top 5 | now not in pool |
|---|---|---|---|---|---|
| top5 | 1701 | 60.7 | 1691 | 10 | 0 |
| pool | 371 | 13.2 | 17 | 354 | 0 |
| none | 729 | 26.0 | 59 | 154 | 516 |

## Fact positions (op, fact index)

| cell | n | r1 top5 % | r1 pool-only % | r1 not in pool % | r12 top5 % | r12 pool-only % | r12 not in pool % | r1 not in pool (n) | newly in pool (n) | of those in top 5 (n) | r1 pool-only now top 5 (n) | r1 top 5 lost (n) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all|all | 2801 | 60.7 | 13.2 | 26.0 | 63.1 | 18.5 | 18.4 | 729 | 213 | 59 | 17 | 10 |
| hops1|all | 433 | 57.0 | 0.9 | 42.0 | 60.0 | 1.2 | 38.8 | 182 | 14 | 14 | 0 | 1 |
| hops2|all | 892 | 67.7 | 8.1 | 24.2 | 72.1 | 14.0 | 13.9 | 216 | 92 | 33 | 6 | 0 |
| hops3|all | 1476 | 57.6 | 20.0 | 22.4 | 58.5 | 26.3 | 15.2 | 331 | 107 | 12 | 11 | 9 |
| single|1 | 433 | 57.0 | 0.9 | 42.0 | 60.0 | 1.2 | 38.8 | 182 | 14 | 14 | 0 | 1 |
| bridge|1 | 225 | 80.9 | 4.0 | 15.1 | 84.0 | 3.1 | 12.9 | 34 | 5 | 4 | 3 | 0 |
| bridge|2 | 225 | 26.2 | 5.3 | 68.4 | 38.2 | 28.9 | 32.9 | 154 | 80 | 26 | 1 | 0 |
| comparison|1 | 221 | 76.9 | 14.9 | 8.1 | 77.8 | 15.4 | 6.8 | 18 | 3 | 1 | 1 | 0 |
| comparison|2 | 221 | 87.3 | 8.1 | 4.5 | 88.7 | 8.6 | 2.7 | 10 | 4 | 2 | 1 | 0 |
| chain|1 | 57 | 86.0 | 1.8 | 12.3 | 87.7 | 1.8 | 10.5 | 7 | 1 | 0 | 1 | 0 |
| chain|2 | 57 | 28.1 | 17.5 | 54.4 | 28.1 | 33.3 | 38.6 | 31 | 9 | 0 | 0 | 0 |
| chain|3 | 57 | 17.5 | 3.5 | 78.9 | 19.3 | 19.3 | 61.4 | 45 | 10 | 0 | 1 | 0 |
| temporal|1 | 210 | 66.2 | 18.6 | 15.2 | 67.6 | 17.1 | 15.2 | 32 | 0 | 0 | 5 | 2 |
| temporal|2 | 210 | 61.4 | 26.7 | 11.9 | 63.3 | 27.6 | 9.0 | 25 | 6 | 4 | 1 | 1 |
| temporal|3 | 210 | 77.1 | 19.0 | 3.8 | 75.7 | 21.0 | 3.3 | 8 | 1 | 1 | 1 | 5 |
| years_between|1 | 225 | 47.6 | 42.7 | 9.8 | 48.0 | 44.4 | 7.6 | 22 | 5 | 0 | 1 | 0 |
| years_between|2 | 225 | 12.9 | 20.4 | 66.7 | 15.1 | 50.7 | 34.2 | 150 | 73 | 5 | 1 | 1 |
| years_between|3 | 225 | 92.9 | 2.2 | 4.9 | 93.8 | 2.2 | 4.0 | 11 | 2 | 2 | 0 | 0 |

## Planner level

```
{
 "flagged": {
  "questions": 791,
  "facts": 1722,
  "questions_with_fact_missing_from_top10": 672,
  "facts_missing_from_top10": 811,
  "planner_facts": 1718,
  "planner_facts_missing": 991,
  "missing10_stated_by_round2_doc": 281,
  "missing10_stated_by_new_doc": 276,
  "missing10_now_in_pool": 318,
  "missing10_now_in_top5": 68,
  "facts_not_in_r1_pool": 706,
  "notpool_stated_by_new_doc": 213,
  "notpool_now_in_top5": 59,
  "facts_in_top10_stated_by_round2_doc": 222
 },
 "not_flagged": {
  "questions": 580,
  "facts": 1079,
  "questions_with_fact_missing_from_top10": 29,
  "facts_missing_from_top10": 29,
  "planner_facts": 1082,
  "planner_facts_missing": 0,
  "missing10_stated_by_round2_doc": 0,
  "missing10_stated_by_new_doc": 0,
  "missing10_now_in_pool": 6,
  "missing10_now_in_top5": 0,
  "facts_not_in_r1_pool": 23,
  "notpool_stated_by_new_doc": 0,
  "notpool_now_in_top5": 0,
  "facts_in_top10_stated_by_round2_doc": 0
 }
}
```

## Gemini pairs

```
{
 "r12": {
  "both": 687,
  "only_gemini": 509,
  "only_other": 35,
  "neither": 140
 },
 "r1": {
  "both": 646,
  "only_gemini": 550,
  "only_other": 34,
  "neither": 141
 }
}
```

## Search counts

```
{
 "questions": 1371,
 "round1_pools_reproduced": true,
 "round2_queries": 1666,
 "round2_queries_status": {
  "ok": 1666
 },
 "questions_with_round2_queries": 791,
 "round2_documents_returned": 8329,
 "round2_distinct_documents_per_question": 8268,
 "round2_new_documents": 7654,
 "questions_with_new_documents": 791,
 "new_docs_truncated_by_cap": 1989,
 "new_docs_text_chars_mean_after_cap": 2112.6,
 "r1_docs_returned_again_in_round2": 614,
 "r1_docs_text_would_change": 9,
 "pool_size_r1_mean": 28.41,
 "pool_size_r12_mean": 33.99,
 "pool_size_r1_mean_with_queries": 28.96,
 "pool_size_r12_mean_with_queries": 38.64,
 "queries_by_op": {
  "single": 437,
  "comparison": 97,
  "bridge": 357,
  "temporal": 235,
  "years_between": 418,
  "chain": 122
 },
 "queries_by_lang": {
  "en": 834,
  "ms": 242,
  "fil": 207,
  "th": 197,
  "id": 186
 }
}
```

