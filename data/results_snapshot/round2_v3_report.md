# Round 2 (gap queries) vs round 1: report tables

Built by `src/g7_report.py`. Round 1 = rewrites, Qwen3-Reranker-8B top 5 (previous campaign). Rounds 1+2 = round-1 pool plus round-2 documents, same reranker, top 5; new answers only where the top 5 changed. Percentages with one decimal; differences in points.

## Overall

| system | n | correct % | wrong % | not answered % | facts top 5 % | all facts top 5 % | facts top 10 % | all facts top 10 % | facts pool % | all facts pool % | pool size |
|---|---|---|---|---|---|---|---|---|---|---|---|
| round 1 | 1371 | 49.6 | 11.0 | 39.4 | 60.7 | 38.4 | 70.0 | 48.9 | 74.0 | 54.3 | 28.4 |
| rounds 1+2 | 1371 | 61.0 | 11.7 | 27.4 | 73.3 | 55.7 | 75.1 | 57.8 | 81.6 | 68.1 | 34.0 |
| difference (points) |  | +11.4 | +0.7 | -12.0 | +12.6 | +17.3 | +5.1 | +8.9 | +7.6 | +13.8 | +5.6 |
| Gemini | 1371 | 87.2 | 11.2 | 1.5 | – | – | – | – | – | – | – |

## By operation

| op | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Single (1 hops) | 433 | 48.5 | 50.6 | +2.1 | 15.0 | 16.4 | 36.5 | 33.0 | 66.5 | 57.0 | 60.0 | 57.0 | 60.0 | +3.0 | 58.0 | 61.2 | 18.9 | 23.4 |
| Bridge (2 hops) | 225 | 38.7 | 61.3 | +22.6 | 8.4 | 6.7 | 52.9 | 32.0 | 97.3 | 53.6 | 74.2 | 24.9 | 61.3 | +36.4 | 30.7 | 66.2 | 23.5 | 31.1 |
| Comparison (2 hops) | 221 | 76.5 | 81.4 | +4.9 | 9.5 | 6.8 | 14.0 | 11.8 | 100.0 | 82.1 | 86.0 | 65.2 | 72.9 | +7.7 | 87.3 | 90.5 | 31.1 | 33.0 |
| Chain (3 hops) | 57 | 19.3 | 26.3 | +7.0 | 15.8 | 17.5 | 64.9 | 56.1 | 91.2 | 43.9 | 58.5 | 10.5 | 29.8 | +19.3 | 15.8 | 33.3 | 31 | 41.5 |
| Temporal (3 hops) | 210 | 79.5 | 83.8 | +4.3 | 12.4 | 14.8 | 8.1 | 1.4 | 97.6 | 68.3 | 77.1 | 24.3 | 41.4 | +17.1 | 71.9 | 75.2 | 40.0 | 44.8 |
| Years-between (3 hops) | 225 | 16.0 | 48.0 | +32.0 | 4.9 | 8.0 | 79.1 | 44.0 | 93.8 | 51.1 | 73.0 | 10.2 | 44.4 | +34.2 | 32.0 | 63.6 | 37.5 | 46.2 |

## By language and hops

| language, hops | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Thai, 1 | 96 | 56.2 | 58.3 | +2.1 | 13.5 | 14.6 | 30.2 | 27.1 | 64.6 | 61.5 | 65.6 | 61.5 | 65.6 | +4.1 | 62.5 | 66.7 | 19.4 | 23.3 |
| Thai, 2 | 93 | 60.2 | 72.0 | +11.8 | 6.5 | 5.4 | 33.3 | 22.6 | 98.9 | 71.0 | 81.7 | 49.5 | 67.7 | +18.2 | 61.3 | 78.5 | 28.4 | 32.8 |
| Thai, 3 | 97 | 43.3 | 51.5 | +8.2 | 10.3 | 14.4 | 46.4 | 34.0 | 88.7 | 57.7 | 69.8 | 17.5 | 37.1 | +19.6 | 45.4 | 55.7 | 37.9 | 45.2 |
| Indonesian, 1 | 87 | 56.3 | 58.6 | +2.3 | 13.8 | 13.8 | 29.9 | 27.6 | 65.5 | 60.9 | 63.2 | 60.9 | 63.2 | +2.3 | 62.1 | 64.4 | 19.3 | 23.0 |
| Indonesian, 2 | 90 | 58.9 | 75.6 | +16.7 | 6.7 | 3.3 | 34.4 | 21.1 | 97.8 | 68.9 | 83.3 | 45.6 | 70.0 | +24.4 | 60.0 | 82.2 | 27.3 | 32.0 |
| Indonesian, 3 | 103 | 46.6 | 63.1 | +16.5 | 7.8 | 8.7 | 45.6 | 28.2 | 96.1 | 57.6 | 72.8 | 16.5 | 41.7 | +25.2 | 51.5 | 69.9 | 38.5 | 45.1 |
| Malay, 1 | 83 | 34.9 | 37.3 | +2.4 | 14.5 | 18.1 | 50.6 | 44.6 | 71.1 | 47.0 | 49.4 | 47.0 | 49.4 | +2.4 | 48.2 | 51.8 | 18.0 | 23.8 |
| Malay, 2 | 91 | 52.7 | 67.0 | +14.3 | 11.0 | 8.8 | 36.3 | 24.2 | 98.9 | 64.8 | 75.8 | 42.9 | 62.6 | +19.7 | 57.1 | 73.6 | 27.7 | 32.4 |
| Malay, 3 | 98 | 42.9 | 63.3 | +20.4 | 7.1 | 10.2 | 50.0 | 26.5 | 98.0 | 58.8 | 74.5 | 19.4 | 42.9 | +23.5 | 46.9 | 67.3 | 38.1 | 45.4 |
| Filipino, 1 | 89 | 49.4 | 50.6 | +1.2 | 13.5 | 14.6 | 37.1 | 34.8 | 67.4 | 57.3 | 59.6 | 57.3 | 59.6 | +2.3 | 57.3 | 59.6 | 19.9 | 24.8 |
| Filipino, 2 | 95 | 58.9 | 72.6 | +13.7 | 13.7 | 9.5 | 27.4 | 17.9 | 98.9 | 65.8 | 80.0 | 38.9 | 67.4 | +28.5 | 57.9 | 80.0 | 27.8 | 33.1 |
| Filipino, 3 | 102 | 41.2 | 59.8 | +18.6 | 15.7 | 15.7 | 43.1 | 24.5 | 94.1 | 56.2 | 74.5 | 12.7 | 42.2 | +29.5 | 43.1 | 62.7 | 38.7 | 46.2 |
| English, 1 | 78 | 43.6 | 46.2 | +2.6 | 20.5 | 21.8 | 35.9 | 32.1 | 64.1 | 57.7 | 61.5 | 57.7 | 61.5 | +3.8 | 59.0 | 62.8 | 17.7 | 22.0 |
| English, 2 | 77 | 55.8 | 68.8 | +13.0 | 6.5 | 6.5 | 37.7 | 24.7 | 98.7 | 68.2 | 79.2 | 48.1 | 67.5 | +19.4 | 57.1 | 76.6 | 24.5 | 29.5 |
| English, 3 | 92 | 43.5 | 66.3 | +22.8 | 5.4 | 10.9 | 51.1 | 22.8 | 98.9 | 57.6 | 73.9 | 15.2 | 43.5 | +28.3 | 48.9 | 69.6 | 35.7 | 43.1 |
| All, 1 | 433 | 48.5 | 50.6 | +2.1 | 15.0 | 16.4 | 36.5 | 33.0 | 66.5 | 57.0 | 60.0 | 57.0 | 60.0 | +3.0 | 58.0 | 61.2 | 18.9 | 23.4 |
| All, 2 | 446 | 57.4 | 71.3 | +13.9 | 9.0 | 6.7 | 33.6 | 22.0 | 98.7 | 67.7 | 80.0 | 44.8 | 67.0 | +22.2 | 58.7 | 78.3 | 27.3 | 32.1 |
| All, 3 | 492 | 43.5 | 60.8 | +17.3 | 9.3 | 12.0 | 47.2 | 27.2 | 95.1 | 57.6 | 73.1 | 16.3 | 41.5 | +25.2 | 47.2 | 65.0 | 37.8 | 45.0 |

## By language

| language | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Thai | 286 | 53.1 | 60.5 | +7.4 | 10.1 | 11.5 | 36.7 | 28.0 | 83.9 | 62.7 | 72.9 | 42.7 | 56.6 | +13.9 | 56.3 | 66.8 | 28.6 | 33.8 |
| Indonesian | 280 | 53.6 | 65.7 | +12.1 | 9.3 | 8.6 | 37.1 | 25.7 | 87.1 | 61.6 | 74.7 | 39.6 | 57.5 | +17.9 | 57.5 | 72.1 | 28.9 | 34.0 |
| Malay | 272 | 43.8 | 56.6 | +12.8 | 10.7 | 12.1 | 45.6 | 31.2 | 90.1 | 59.0 | 71.2 | 35.7 | 51.5 | +15.8 | 50.7 | 64.7 | 28.5 | 34.5 |
| Filipino | 286 | 49.7 | 61.2 | +11.5 | 14.3 | 13.3 | 36.0 | 25.5 | 87.4 | 59.5 | 74.0 | 35.3 | 55.9 | +20.6 | 52.4 | 67.5 | 29.2 | 35.2 |
| English | 247 | 47.4 | 60.7 | +13.3 | 10.5 | 13.0 | 42.1 | 26.3 | 87.9 | 60.8 | 73.6 | 38.9 | 56.7 | +17.8 | 54.7 | 69.6 | 26.5 | 32.2 |

## Native vs cross-language

| set | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| native | 360 | 51.4 | 61.9 | +10.5 | 13.9 | 12.8 | 34.7 | 25.3 | 86.9 | 60.8 | 73.6 | 40.0 | 56.7 | +16.7 | 55.3 | 69.2 | 25.5 | 30.7 |
| xlang | 1011 | 49.0 | 60.6 | +11.6 | 10.0 | 11.3 | 41.0 | 28.1 | 87.3 | 60.7 | 73.2 | 37.9 | 55.3 | +17.4 | 54.0 | 67.8 | 29.4 | 35.2 |

## Questions with and without round-2 queries

| set | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| with_queries | 791 | 24.1 | 43.9 | +19.8 | 11.5 | 12.6 | 64.3 | 43.5 | 83.8 | 45.1 | 65.5 | 11.0 | 40.8 | +29.8 | 23.8 | 47.7 | 29.0 | 38.6 |
| without_queries | 580 | 84.3 | 84.3 | +0.0 | 10.3 | 10.3 | 5.3 | 5.3 | 91.9 | 85.7 | 85.7 | 75.9 | 75.9 | +0.0 | 96.0 | 96.0 | 27.7 | 27.7 |

## Questions whose top 5 changed

| set | n | correct r1 % | correct r12 % | diff | wrong r1 % | wrong r12 % | not ans. r1 % | not ans. r12 % | correct Gemini % | facts top5 r1 % | facts top5 r12 % | all facts top5 r1 % | all facts top5 r12 % | diff | all facts pool r1 % | all facts pool r12 % | pool r1 | pool r12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| changed | 778 | 24.2 | 44.2 | +20.0 | 11.1 | 12.2 | 64.8 | 43.6 | 84.3 | 45.2 | 65.8 | 10.7 | 41.0 | +30.3 | 23.7 | 47.9 | 29.1 | 38.8 |
| unchanged | 593 | 83.0 | 83.0 | +0.0 | 11.0 | 11.0 | 6.1 | 6.1 | 91.1 | 84.9 | 84.9 | 74.9 | 74.9 | +0.0 | 94.6 | 94.6 | 27.6 | 27.7 |

## Transitions (round 1 -> rounds 1+2), all 1,371 questions

| round 1 \ rounds 1+2 | correct | wrong | not answered |
|---|---|---|---|
| correct | 658 | 12 | 10 |
| wrong | 29 | 112 | 10 |
| not_answered | 149 | 36 | 355 |

## Displacement and answers

```
{
 "questions_top5_changed": 778,
 "questions_top5_set_changed": 778,
 "questions_top5_order_only": 0,
 "r1_top5_docs_displaced": 1210,
 "r1_top5_docs": 6855,
 "displaced_per_changed_question_mean": 1.56,
 "displaced_dist": {
  "1": 458,
  "2": 236,
  "3": 63,
  "4": 14,
  "5": 7
 },
 "new_docs_in_top5": 1025,
 "facts_lost_from_top5": 13,
 "facts_gained_in_top5": 365,
 "questions_all_facts_lost": 7,
 "questions_all_facts_gained": 243,
 "new_answers": 778,
 "new_answers_identical_text": 0,
 "identical_text_verdict_changed": 0,
 "blocked_or_invalid_r12": 0
}
```

## Where round-1 facts were and where they are now

| round-1 location | n | share % | now top 5 | now pool, not top 5 | now not in pool |
|---|---|---|---|---|---|
| top5 | 1701 | 60.7 | 1688 | 13 | 0 |
| pool | 371 | 13.2 | 170 | 201 | 0 |
| none | 729 | 26.0 | 195 | 18 | 516 |

## Fact positions (op, fact index)

| cell | n | r1 top5 % | r1 pool-only % | r1 not in pool % | r12 top5 % | r12 pool-only % | r12 not in pool % | r1 not in pool (n) | newly in pool (n) | of those in top 5 (n) | r1 pool-only now top 5 (n) | r1 top 5 lost (n) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all|all | 2801 | 60.7 | 13.2 | 26.0 | 73.3 | 8.3 | 18.4 | 729 | 213 | 195 | 170 | 13 |
| hops1|all | 433 | 57.0 | 0.9 | 42.0 | 60.0 | 1.2 | 38.8 | 182 | 14 | 14 | 0 | 1 |
| hops2|all | 892 | 67.7 | 8.1 | 24.2 | 80.0 | 6.1 | 13.9 | 216 | 92 | 85 | 25 | 0 |
| hops3|all | 1476 | 57.6 | 20.0 | 22.4 | 73.1 | 11.7 | 15.2 | 331 | 107 | 96 | 145 | 12 |
| single|1 | 433 | 57.0 | 0.9 | 42.0 | 60.0 | 1.2 | 38.8 | 182 | 14 | 14 | 0 | 1 |
| bridge|1 | 225 | 80.9 | 4.0 | 15.1 | 86.2 | 0.9 | 12.9 | 34 | 5 | 5 | 7 | 0 |
| bridge|2 | 225 | 26.2 | 5.3 | 68.4 | 62.2 | 4.9 | 32.9 | 154 | 80 | 74 | 7 | 0 |
| comparison|1 | 221 | 76.9 | 14.9 | 8.1 | 80.5 | 12.7 | 6.8 | 18 | 3 | 3 | 5 | 0 |
| comparison|2 | 221 | 87.3 | 8.1 | 4.5 | 91.4 | 5.9 | 2.7 | 10 | 4 | 3 | 6 | 0 |
| chain|1 | 57 | 86.0 | 1.8 | 12.3 | 87.7 | 1.8 | 10.5 | 7 | 1 | 0 | 1 | 0 |
| chain|2 | 57 | 28.1 | 17.5 | 54.4 | 52.6 | 8.8 | 38.6 | 31 | 9 | 7 | 7 | 0 |
| chain|3 | 57 | 17.5 | 3.5 | 78.9 | 35.1 | 3.5 | 61.4 | 45 | 10 | 9 | 1 | 0 |
| temporal|1 | 210 | 66.2 | 18.6 | 15.2 | 74.3 | 10.5 | 15.2 | 32 | 0 | 0 | 18 | 1 |
| temporal|2 | 210 | 61.4 | 26.7 | 11.9 | 71.9 | 19.0 | 9.0 | 25 | 6 | 6 | 18 | 2 |
| temporal|3 | 210 | 77.1 | 19.0 | 3.8 | 85.2 | 11.4 | 3.3 | 8 | 1 | 1 | 17 | 1 |
| years_between|1 | 225 | 47.6 | 42.7 | 9.8 | 74.7 | 17.8 | 7.6 | 22 | 5 | 2 | 62 | 3 |
| years_between|2 | 225 | 12.9 | 20.4 | 66.7 | 49.8 | 16.0 | 34.2 | 150 | 73 | 69 | 18 | 4 |
| years_between|3 | 225 | 92.9 | 2.2 | 4.9 | 94.7 | 1.3 | 4.0 | 11 | 2 | 2 | 3 | 1 |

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
  "missing10_now_in_top5": 258,
  "facts_not_in_r1_pool": 706,
  "notpool_stated_by_new_doc": 213,
  "notpool_now_in_top5": 195,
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
  "both": 797,
  "only_gemini": 399,
  "only_other": 39,
  "neither": 136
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

