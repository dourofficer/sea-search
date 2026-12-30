# Query rewrites

Search-query variants for every question in `../test.jsonl` and `../test.xlang.jsonl`,
written by `src/rewrite.py` (one model call per question, 2026-11-26).
The variants are model-written and have not been reviewed.

| File | Rows | Source | Variants per question | Translations | Subqueries |
|---|---|---|---|---|---|
| `test.variants.jsonl` | 450 | `../test.jsonl` (in-language) | mean 5.3 (2–10) | 470 | 1,453 |
| `test.xlang.variants.jsonl` | 1,622 | `../test.xlang.jsonl` (cross-language) | mean 6.1 (2–10) | 2,891 | 5,357 |

Every source question has exactly one row, joined on `id`. No call failed.
`test.log` and `test.xlang.log` are the run logs.

## Format

One JSON object per line:

```json
{
  "id": "th-T1-single-0000380-en",       // id of the source question
  "query": "About how many rai ...",     // the source question, unchanged
  "question_language": "en",             // language of the question, as judged by the model
  "local_languages": ["th"],             // languages the model expects the answer pages to be in
  "variants": [
    {"query": "About how many rai ...", "lang": "en", "kind": "original"},
    {"query": "แหล่งโบราณคดีบ้านเชียง...", "lang": "th", "kind": "translation"}
  ],
  "model": "deepseek-v4.1-flash-1017",
  "usage": {"prompt_tokens": 729, "completion_tokens": 397, "total_tokens": 1126}
}
```

`variants` holds at most 10 entries and always starts with the original question. The kinds are:

- `original`: the question as asked.
- `translation`: the whole question in another language, at most one per language.
- `subquery`: a narrower query for one part of the question.

All variants of a question are meant to be searched together, with the results merged and
reranked by the caller.

## Notes

- Language codes come from the model and are not normalised: Filipino appears as both
  `tl` and `fil`, and a few translations are in languages outside the dataset (for example `ja`, `fr`).
- Model: `deepseek-v4.1-flash`, temperature 0. Total usage: about 0.9M tokens for the
  in-language file and 3.3M for the cross-language file.

## Reproduce

```bash
export DS_KEY=...
python3 -I src/rewrite.py --in data/sea-queries-v2/queries/test.jsonl \
    --out data/sea-queries-v2/queries/rewrites/test.variants.jsonl
python3 -I src/rewrite.py --in data/sea-queries-v2/queries/test.xlang.jsonl \
    --out data/sea-queries-v2/queries/rewrites/test.xlang.variants.jsonl
```
