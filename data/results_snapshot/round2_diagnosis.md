# Step 0: where the gold facts are after round 1

Built by `src/d0_diagnosis.py` from the previous campaign's fact-judge labels and 8B rerank configs; no API calls.

## Check against the previous campaign

| measure | n | this step | previous campaign |
|---|---|---|---|
| facts covered, top 5 % | 2,801 | 60.7 | 60.7 |
| facts covered, whole pool % | 2,801 | 74.0 | 74.0 |
| all facts covered, top 5 % | 1,371 | 38.4 | 38.4 |
| all facts covered, whole pool % | 1,371 | 54.3 | 54.3 |

Reproduced: yes.

Facts stated in the 8B top 10 (the planner's input documents): 1,961 of 2,801 (70.0%).

## Facts

### All facts

Unit: gold fact (2,801). Setup: round-1 pool (rewrites), Qwen3-Reranker-8B top 5 against the original question; a fact is in a document set if the previous campaign's fact judge found it stated there.

| set | n | in top 5 % | in pool, not top 5 % | not in pool % |
|---|---|---|---|---|
| all | 2,801 | 60.7 | 13.2 | 26.0 |

### By hops

Unit: gold fact (2,801). Setup: round-1 pool (rewrites), Qwen3-Reranker-8B top 5 against the original question; a fact is in a document set if the previous campaign's fact judge found it stated there.

| hops | n | in top 5 % | in pool, not top 5 % | not in pool % |
|---|---|---|---|---|
| 1 | 433 | 57.0 | 0.9 | 42.0 |
| 2 | 892 | 67.7 | 8.1 | 24.2 |
| 3 | 1,476 | 57.6 | 20.0 | 22.4 |

### By op

Unit: gold fact (2,801). Setup: round-1 pool (rewrites), Qwen3-Reranker-8B top 5 against the original question; a fact is in a document set if the previous campaign's fact judge found it stated there.

| op | n | in top 5 % | in pool, not top 5 % | not in pool % |
|---|---|---|---|---|
| single | 433 | 57.0 | 0.9 | 42.0 |
| bridge | 450 | 53.6 | 4.7 | 41.8 |
| comparison | 442 | 82.1 | 11.5 | 6.3 |
| chain | 171 | 43.9 | 7.6 | 48.5 |
| temporal | 630 | 68.3 | 21.4 | 10.3 |
| years_between | 675 | 51.1 | 21.8 | 27.1 |

### By fact index within the question

Unit: gold fact (2,801). Setup: round-1 pool (rewrites), Qwen3-Reranker-8B top 5 against the original question; a fact is in a document set if the previous campaign's fact judge found it stated there.

| fact index | n | in top 5 % | in pool, not top 5 % | not in pool % |
|---|---|---|---|---|
| 1 | 1,371 | 65.2 | 13.3 | 21.5 |
| 2 | 938 | 45.4 | 15.1 | 39.4 |
| 3 | 492 | 77.4 | 9.6 | 13.0 |

### Native vs cross-language

Unit: gold fact (2,801). Setup: round-1 pool (rewrites), Qwen3-Reranker-8B top 5 against the original question; a fact is in a document set if the previous campaign's fact judge found it stated there.

| set | n | in top 5 % | in pool, not top 5 % | not in pool % |
|---|---|---|---|---|
| native | 720 | 60.8 | 13.3 | 25.8 |
| cross-language | 2,081 | 60.7 | 13.2 | 26.1 |

### By question language

Unit: gold fact (2,801). Setup: round-1 pool (rewrites), Qwen3-Reranker-8B top 5 against the original question; a fact is in a document set if the previous campaign's fact judge found it stated there.

| language | n | in top 5 % | in pool, not top 5 % | not in pool % |
|---|---|---|---|---|
| th | 573 | 62.7 | 11.3 | 26.0 |
| id | 576 | 61.6 | 14.6 | 23.8 |
| ms | 559 | 59.0 | 13.6 | 27.4 |
| fil | 585 | 59.5 | 14.4 | 26.2 |
| en | 508 | 60.8 | 12.2 | 27.0 |

### By op and fact index

Unit: gold fact (2,801). Setup: round-1 pool (rewrites), Qwen3-Reranker-8B top 5 against the original question; a fact is in a document set if the previous campaign's fact judge found it stated there.

| op, fact | n | in top 5 % | in pool, not top 5 % | not in pool % |
|---|---|---|---|---|
| single fact 1 | 433 | 57.0 | 0.9 | 42.0 |
| bridge fact 1 | 225 | 80.9 | 4.0 | 15.1 |
| bridge fact 2 | 225 | 26.2 | 5.3 | 68.4 |
| comparison fact 1 | 221 | 76.9 | 14.9 | 8.1 |
| comparison fact 2 | 221 | 87.3 | 8.1 | 4.5 |
| chain fact 1 | 57 | 86.0 | 1.8 | 12.3 |
| chain fact 2 | 57 | 28.1 | 17.5 | 54.4 |
| chain fact 3 | 57 | 17.5 | 3.5 | 78.9 |
| temporal fact 1 | 210 | 66.2 | 18.6 | 15.2 |
| temporal fact 2 | 210 | 61.4 | 26.7 | 11.9 |
| temporal fact 3 | 210 | 77.1 | 19.0 | 3.8 |
| years_between fact 1 | 225 | 47.6 | 42.7 | 9.8 |
| years_between fact 2 | 225 | 12.9 | 20.4 | 66.7 |
| years_between fact 3 | 225 | 92.9 | 2.2 | 4.9 |

## Questions (all facts covered)

### All questions

Unit: question (1,371). Same setup; a question is counted by where its least-covered fact is.

| set | n | all facts in top 5 % | all facts in pool, not all in top 5 % | some fact not in pool % |
|---|---|---|---|---|
| all | 1,371 | 38.4 | 15.9 | 45.7 |

### By hops

Unit: question (1,371). Same setup; a question is counted by where its least-covered fact is.

| hops | n | all facts in top 5 % | all facts in pool, not all in top 5 % | some fact not in pool % |
|---|---|---|---|---|
| 1 | 433 | 57.0 | 0.9 | 42.0 |
| 2 | 446 | 44.8 | 13.9 | 41.3 |
| 3 | 492 | 16.3 | 30.9 | 52.8 |

### By op

Unit: question (1,371). Same setup; a question is counted by where its least-covered fact is.

| op | n | all facts in top 5 % | all facts in pool, not all in top 5 % | some fact not in pool % |
|---|---|---|---|---|
| single | 433 | 57.0 | 0.9 | 42.0 |
| bridge | 225 | 24.9 | 5.8 | 69.3 |
| comparison | 221 | 65.2 | 22.2 | 12.7 |
| chain | 57 | 10.5 | 5.3 | 84.2 |
| temporal | 210 | 24.3 | 47.6 | 28.1 |
| years_between | 225 | 10.2 | 21.8 | 68.0 |

### Native vs cross-language

Unit: question (1,371). Same setup; a question is counted by where its least-covered fact is.

| set | n | all facts in top 5 % | all facts in pool, not all in top 5 % | some fact not in pool % |
|---|---|---|---|---|
| native | 360 | 40.0 | 15.3 | 44.7 |
| cross-language | 1,011 | 37.9 | 16.1 | 46.0 |

### By question language

Unit: question (1,371). Same setup; a question is counted by where its least-covered fact is.

| language | n | all facts in top 5 % | all facts in pool, not all in top 5 % | some fact not in pool % |
|---|---|---|---|---|
| th | 286 | 42.7 | 13.6 | 43.7 |
| id | 280 | 39.6 | 17.9 | 42.5 |
| ms | 272 | 35.7 | 15.1 | 49.3 |
| fil | 286 | 35.3 | 17.1 | 47.6 |
| en | 247 | 38.9 | 15.8 | 45.3 |
