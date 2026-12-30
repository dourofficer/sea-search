# sea_v2: layout and data contract

Implements `notes/wp1.1.md`. S5 (locality labels) is deferred: no web search is available.
Consequences: `locality` and `stated_in` are written as `null`; the S6 local-only quota is disabled;
S4 step 4 checks uniqueness against other-language Wikipedia pages only.

## Layout

- Code: `src/sea_v2/` (run from the repository root as
  `PYTHONPATH=src .venv/bin/python -m sea_v2.<module> --scale pilot|full`).
- Intermediate files: `outputs/sea-queries-v2/<scale>/` (`seeds.jsonl`, `names.jsonl`, `corpus.jsonl`, `paths.jsonl`,
  `candidates.jsonl`, `verified.jsonl`, `rejected.jsonl`, caches under `outputs/sea-queries-v2/cache/`).
- Release: `data/sea-queries-v2/queries/` (`test.jsonl`, `test.xlang.jsonl`, `pool.jsonl`, `corpus.jsonl`,
  `names.jsonl`, `README.md`).
- API usage ledger and summaries: `notes/api-usage/sea-queries-v2/<scale>/`. Grading criteria: `src/criteria/v2/`.
  GlotLID model: `outputs/models/glotlid/`. All base directories are defined once in `src/sea_v2/io.py`.

## Language codes

Pipeline code: `th id vi ms fil` (+ `en zh` for names and cross-checks).
Wikipedia / Wikidata code for `fil` is `tl`. GlotLID labels: `tha_Thai ind_Latn vie_Latn zsm_Latn`
(also `zlm_Latn`) and `fil_Latn`/`tgl_Latn`. Indonesian and Malay are different languages everywhere.
Countries: TH, ID, VN, MY (+BN), PH. Native language of a path = language of its gold pages.

## Shared modules (owner: stages S1-S2 agent)

- `src/sea_v2/io.py`: `read_jsonl(path) -> list[dict]`, `iter_jsonl(path)`, `write_jsonl(path, rows)`,
  `append_jsonl(path, row)`, `work_dir(scale) -> Path`; base directories `ROOT`, `WORK`, `CACHE`, `MODELS`,
  `RELEASE`, `USAGE`, `CRITERIA`.
- `src/sea_v2/config.py`: `LANGS`, `WIKI_CODE`, `COUNTRIES`, `TYPES`, model names, per-scale sizes.
- `src/sea_v2/langid.py`: `detect(text) -> (lang, score)` where lang is a pipeline code
  (`th id vi ms fil en zh`) or `other`; model at `outputs/models/glotlid/model_v4.ftz`.
- `src/sea_v2/names.py`: `NameTable.load(path)`; `.names(qid, lang=None) -> list[str]`;
  `.all_names(qid) -> set[str]`; `.find_in(text, qids) -> list[(qid, name)]` (script- and
  case-insensitive match, used to detect leaked hidden names); `.best(qid, lang) -> str | None`.
  Matching ignores names shorter than 3 normalised characters (Thai 4, CJK 2); Latin names match
  on word boundaries. Also `norm(s)`, `norm_map(s)`, `light_norm(s)` (diacritics kept).

S1-S2 code (same owner): `s1_seeds.py`, `s2_paths.py` (orchestrator), `wm.py` (cached WDQS/QLever
SPARQL + live Wikipedia HTML), `wikitext.py` (article HTML -> prose text), `relations.py` (usable
Wikidata properties + per-language keyword cues), `factcheck.py` (does a page state a fact),
`fineweb.py` (FineWeb-2 scan + live re-fetch), `pathbuild.py` (path enumeration/selection),
`validate_s12.py` (checks + counts; writes `s2_validation.json`), `recheck_s2.py` (re-verifies an
existing `paths.jsonl` with the current fact-check rules; writes `s2_recheck.jsonl` =
`{path_id, ok, failed_hops}` without touching the paths). S2 also writes `s2_stats.json` (incl. `supply`:
candidates per cell, op, penalty level and has_web; `targets`; `selected_penalty`, `selected_cmp_score`,
`selected_web`). `python -m sea_v2.fineweb --scale full` prefetches the FineWeb-2 row groups S2 will scan.
`s2_paths --out NAME` writes to `outputs/sea-queries-v2/NAME/` (seeds still read from `outputs/sea-queries-v2/<scale>/`).
Wikipedia `text` is the article prose only (no infobox, tables, navboxes, references); facts that
appear only in an infobox are therefore not used.
Fact check (`factcheck.py`) has stricter rules since 2026-11-25 (A: a date/number is not part of or next
to a proper name, no one-digit numbers; B: a date/number in a sentence naming another entity first needs
the subject named too, web item hops need the subject in the same sentence and the object not inside a
longer name; C: no different year for the same relation keyword in a sentence about the subject).
`SEA_FACTCHECK_V1=1` restores the earlier rules (used to measure what the new rules remove). On web pages a
date in a short byline line ("Published June 29, 2014 ...") is not evidence. Web candidates never come from
`*.wikipedia.org` or Wikipedia mirrors (FineWeb-2 contains such rows; they are not non-Wikipedia gold pages).

## Shared module (owner: stages S3-S8 agent)

- `src/sea_v2/llm.py`: `chat(model, messages, *, max_tokens, temperature=None, sample=0, json=False) -> dict`
  with keys `content`, `model_returned`, `usage`, `cached`. Disk cache keyed by (model, messages,
  params, sample); retries with backoff; global concurrency limit of 6; key from `DS_KEY` env only.

## Files produced by S1-S2

`seeds.jsonl`
```json
{"qid": "Q..", "country": "TH", "type": "person", "popularity": "head|torso|tail",
 "sitelinks": {"th": "title", "en": "title"}, "sitelink_count": 12}
```

`names.jsonl` (seeds and every entity that appears in a path)
```json
{"qid": "Q..", "names": {"th": ["..."], "id": [], "vi": [], "ms": [], "fil": [], "en": [], "zh": []},
 "native": ["..."]}
```
First element of each list is the label; the rest are aliases.

`corpus.jsonl` (every fetched page: path pages, plus other-language Wikipedia pages of path
entities for the uniqueness check)
```json
{"doc_id": "wiki:th:12345 | web:<sha1(url)[:16]>", "url": "..", "title": "..", "lang": "th",
 "lang_score": 0.99, "source": "wikipedia|web", "qid": "Q.. or null", "text": "full plain text",
 "fetched_at": "ISO-8601", "revid": 123}
```

`paths.jsonl`
```json
{"path_id": "th-T2-bridge-000123", "lang": "th", "tier": "T1|T2|T3",
 "op": "single|bridge|comparison|chain|temporal|years_between",
 "country": "TH", "type": "person", "popularity": "torso", "has_web": false,
 "entities": ["Q1", "Q2"],
 "hops": [
   {"subject": "Q1", "pid": "P57", "relation": "director", "object": "Q2", "value": null,
    "doc_id": "wiki:th:..", "passage": "text of the page around where the fact is stated"},
   {"subject": "Q2", "pid": "P19", "relation": "place of birth", "object": "Q3", "value": null,
    "doc_id": "..", "passage": ".."}
 ],
 "xref_doc_ids": {"Q1": ["wiki:en:.."], "Q2": []}}
```
- One hop per gold document. `object` is a QID or null; `value` holds a literal (ISO date, number)
  when the object is not an entity.
- T1 `single`: one hop with `pid: null`; the generator picks a fact from `passage`.
- `comparison`/`temporal`: each hop is (entity, same attribute pid, value) on its own page.
- A passage is included only if the page text actually states the hop's object/value (checked with
  the name table for entities, with date/number formats for literals).
- The last hop of a T2/T3 path may use a `source: web` page (`has_web: true`).

### Ops, precisely (added by the S1-S2 agent)

| op | hops | answer |
|---|---|---|
| `single` (T1) | `[(E, null, null)]` | any fact the generator picks from the passage |
| `bridge` (T2) | `[(A, p1, B), (B, p2, C or value)]` | `hops[1].object` / `.value`; B is hidden |
| `comparison` (T2) | `[(A, p, vA), (B, p, vB)]`, same pid, literal dates or numbers, vA != vB (dates differ in year) | A or B (earlier/later, larger/smaller) |
| `chain` (T3) | `[(A, p1, B), (B, p2, C), (C, p3, D or value)]` | `hops[2].object` / `.value`; B and C are hidden |
| `temporal` (T3) | `[(A, p, dA), (B, p, dB), (C, p, dC)]`, same date pid, three distinct years | which of A/B/C is earliest/latest |
| `years_between` (T3) | `[(A, p1, B), (B, pd, dB), (C, pd, dC)]` | `abs(year(dB) - year(dC))`; B is hidden |

**Deviation from the line above for `years_between`:** it is *not* three same-attribute hops (that
would need only two pages). It is a bridge plus one more dated entity: hop 0 is an entity relation
(A -> B) on A's page, hops 1-2 carry the same date pid for B and for C on their own pages. Question
shape: "How many years after C was founded was the <B described through A> founded?". A and C are
named, B is hidden.

Literal values: dates are ISO strings truncated to their Wikidata precision (`"1896"`, `"1896-05"`,
`"1896-05-12"`; negative years are not used); quantities are numbers (int or float).

Optional extra fields (additive):
- seed: `lang` (the path language of the seed: the country's language, whose Wikipedia page the
  seed is guaranteed to have). Popularity buckets are absolute sitelink counts: head >= 30,
  torso 8-29, tail <= 7.
- path: `seed` (QID of the seed the path was built from), `hidden` (QIDs that must not be named:
  bridge B, chain B and C, years_between B), `answer` (the QID or literal of the final hop for
  bridge/chain; the integer year difference for years_between; null for single/comparison/temporal).
- path: `sel` = `{penalty, loo_risk, cmp_score, near}`, the selection preferences of S2 (2026-11-25):
  `loo_risk` (bridge/chain/years_between) = number of hop pairs i < j where page j names a name-table name
  of hop i's subject (years_between: pair 0-1 only), plus, for bridge/chain with an entity answer, each
  earlier page that already names the answer; `cmp_score` (comparison/temporal/years_between, 0-2) = same
  subtype (persons: a shared P106 occupation) + similar magnitude (dates <= 50 years apart, quantities
  within 5x); `near` (years_between) = C is in B's comparison class; `penalty` = bridge/chain: loo_risk;
  comparison/temporal: 0 if cmp_score >= 1 else 1; years_between: (loo_risk > 0) + (not near).
  Selection takes lower penalties first (a higher penalty only when a cell would otherwise be short;
  inside a level, seed/hidden-entity reuse limits 2/2 per cell, then 3/4), aims at 60% has_web paths
  inside each penalty level, then higher cmp_score. Compared entities (comparison, temporal,
  years_between B/C) share country (of the cell), entity type and first P31 class; a date comparison is
  dropped when a named compared entity carries the compared year in its name ("2015 ... Cup").
- hop: `source` (`wikipedia|web`).
- hop: `value_type` (`item|date|quantity|null`), `precision` (`year|month|day` for dates), `unit`
  (English unit label for quantities, or null), `evidence` (the sentence in `passage` where the
  object/value was matched), `matched` (the name or date/number string that matched), `url`, `title`.
- corpus row: `wiki_lang` (pipeline code of the Wikipedia edition, wikipedia rows only), `crawl`
  (web rows: `{"fineweb_id", "dump", "date", "match": live-vs-crawl containment score}`), `role`
  (`path` for gold pages, `xref` for other-language Wikipedia pages fetched for the uniqueness
  check). `doc_id` uses the pipeline code (`wiki:fil:<pageid>` for tl.wikipedia.org).
- `lang` in a corpus row is the GlotLID-detected language of the page text (not the Wikipedia
  edition); every gold page of a path has `lang == path.lang`.

## Files produced by S3-S8

Owned by the S3-S8 agent; modelled on `data/sea-queries-v1/queries/README.md` with the v2 additions
(`locality: null`, per-fact `stated_in: null`, `meta.model_returned`, closed-book rates per model,
`assumes_country`, `hidden_names`, normalised answer value and type).

Code: `s3_generate.py`, `s4_filter.py`, `s6_select.py`, `s7_translate.py`, `s8_release.py`, runner
`run.py` (`--scale pilot|full|fixture`, `--from/--to`, `--force`); helpers `llm.py`, `answers.py`
(date/number/BE-year matching + LLM judge), `prompts.py`, `common.py` (stage settings incl. the
oversampling ratio table `FULL_RATIO`, now-words, country names). `fixture.py` builds the development
fixture `outputs/sea-queries-v2/fixture/` (scale `fixture`; its release goes to `outputs/sea-queries-v2/fixture/release/`).
Reports per stage: `outputs/sea-queries-v2/<scale>/reports/s{3,4,6,7,8}.json`.

Usage and money (`src/sea_v2/usage.py`; rebuild with `python -m sea_v2.usage --scale <scale>`):
- `notes/api-usage/sea-queries-v2/<scale>/calls.jsonl`: one row per real API call (cache hits are not rows; failed attempts
  and retries are): `ts, scale, stage, run_id, parent_run_id, tag (stage.step), model, model_returned,
  reasoning_on, prompt_tokens, cached_prompt_tokens, completion_tokens, reasoning_tokens, output_tokens
  (= completion - reasoning), output_chars, reasoning_chars, latency_s, attempt, max_tokens,
  finish_reason, error, est_cost_usd`. Never the prompt, never the key.
- `notes/api-usage/sea-queries-v2/<scale>/runs.jsonl`: one row per stage run and per runner run: `run_id, stage, status,
  start, end, wall_s, items, survivors, cache_hits {tag|model: n}, balance_before/after (used_quota),
  billed_usd` (balance delta, 500,000 quota = $1; authoritative but account-wide), `max_usd`.
- `notes/api-usage/sea-queries-v2/<scale>/summary.md`: human-readable breakdown by model and step.
- `config.LLM_PRICES` (measured, not official) apportions cost per call; `config.LLM_REASONING` switches
  reasoning per step (all off since 2026-11-18; off = `thinking: {type: disabled}`, part of the cache key).
- Runners and stages take `--max-usd`: the run stops cleanly (exit 3, outputs of the interrupted stage not
  written, rerun resumes from the cache) once the balance delta exceeds it.
- Pre-ledger calls (fixture development before 19:00 on 2026-11-18) are in `notes/api-usage/sea-queries-v2/pre-ledger.jsonl`.
- `python -m sea_v2.usage --scale pilot --project` writes `notes/api-usage/sea-queries-v2/<scale>/projection.md` (full-run calls, money and
  wall-clock from the scale's measured per-item rates and funnel); `--calibrate` re-measures prices.
- Env switches: `SEA_LLM_CACHE_ONLY=1` (finish a stage from the cache only; uncached work is reported as
  `not_run_budget`, never paid), `SEA_EXCERPT_V1=1` (the pilot's document-excerpt behaviour, for replays),
  `SEA_PROMPTS_V1=1` (the pilot's closed-book / grounded / grading prompts for `years_between`, before the
  calendar-year rule of 2026-11-25, for replays).
- S4 grounded calls (all-pages and leave-one-out) use `max_tokens` 3,072 with reasoning off and 6,144 with
  reasoning on (`s4_filter.GROUNDED_MAX_TOKENS*`).

`years_between` convention (2026-11-25): the question asks for the difference between the two CALENDAR years of
the two dates (months and days do not count; Thai BE years give the same difference). The gold is computed in
code, `common.years_between_gold(hops)` = |year(hop 1) - year(hop 2)|; paths with both dates in the same year or a
date without year/month/day precision are skipped by S3 (`s3_skipped.jsonl`, reason `years_between_dates`). S3
overwrites `answer_type: number` and `answer_value` with the computed value (the generator's own values are kept in
`gen.generated {answer_type, answer_value}`) and drops aliases that state another number; S4 step 1 rejects
`years_between_wrong(...)` unless the answer text states exactly that number and `answer_value` equals it. The
grounded, closed-book and grading prompts of this op state the rule.

Answer matching (`answers.py`, 2026-11-25): typed answers are decided on the first value the prediction states,
compared exactly (no 1% tolerance; dates at the gold precision; BE years marked พ.ศ. or unmarked >= 2100); hedges,
ranges and inexact qualifiers go to the judge; an alias counts only as the whole prediction or, for entity answers,
on token boundaries (Thai: character-cluster boundaries) with only fillers left over. `match_all(..., names,
gold_qids)` accepts a prediction that is a stored name of the gold QID (`answers.answer_qids`) without a judge call
and gives the judge the gold's other known names. `compare_values_ok` (closed-book values of comparison questions)
keeps the pilot's lenient rule. Tests: `tests/test_answers.py`.

S2 recheck filter: if `outputs/sea-queries-v2/<scale>/s2_recheck.jsonl` exists (`{path_id, ok, failed_hops}`), paths with `ok: false`
are skipped by S3 before any call (`s3_skipped.jsonl`, reason `s2_recheck`; since 2026-11-25). S4 keeps its own
filter for candidates generated earlier: they are rejected before step 1 with `rejected_at: {step: 0, name: "s2"}`,
reason `s2_recheck`, and are not counted as S4 input.

Full build of 2026-11-25: `config.FINAL_PER_CELL` = 30 (S3 jobs = ratio x 30, S6 selects 30 per cell, S7 translates
every test item). S3 job choice per cell: ops round-robin; inside an op, paths with lower `sel.penalty` first, then
`has_web` paths, then the seeded shuffle (`s3_generate.path_rank`); the choice is prefix-stable. Optional
`outputs/sea-queries-v2/<scale>/s3_targets.json` (`{"th-T2": n, ...}`) sets the job count of a cell instead of the ratio: used to
run S3/S4 in waves and top up short cells (earlier jobs come from the LLM cache). S7 runs its jobs target-major in
the order `common.S7_TARGET_ORDER` (en, th, id, vi, ms, fil) so that a budget stop leaves earlier targets complete;
`s7_translate --targets en,th` restricts the targets. Scale `fullsmoke` = a 31-path slice of the full paths
(`outputs/sea-queries-v2/fullsmoke/`, corpus/names/s2_recheck symlinked to `full`), used to run S3-S8 end to end before the build. Scales `fixture` (hand-made, `outputs/sea-queries-v2/fixture/`) and `smoke`
(a copy of S2's `pilot-smoke` output) are development-only; their releases go to `outputs/sea-queries-v2/<scale>/release/`.
`outputs/sea-queries-v2/<scale>/build_notes.md`, if present, is copied into the release README. Manual review helper:
`python -m sea_v2.review_sample --scale pilot`.

`candidates.jsonl` (S3; one row per generated candidate)
```json
{"cand_id": "<path_id>-v0", "path_id": "..", "lang": "th", "tier": "T2", "op": "bridge",
 "country": "TH", "type": "work", "popularity": "torso", "has_web": false,
 "entities": ["Q1", "Q2", "Q3"], "hidden_qids": ["Q2", "Q3"],
 "question": "..", "answer": "..",
 "answer_type": "person|place|organisation|work|date|year|number|other",
 "answer_value": "CE ISO date/year for dates, plain number for numbers, else null",
 "aliases": [".."],
 "facts": [{"sub_question": "..", "answer": "..", "quote": "exact sentence(s) of the page",
            "doc_id": "..", "url": "..", "subject": "Q1", "pid": "P57", "relation": "director",
            "object": "Q2", "value": null}],
 "hidden_names": [".."], "assumes_country": false,
 "compared": [{"entity": "..", "value": ".."}], "direction": "earliest|latest|largest|smallest|null",
 "n_facts_returned": 2,
 "gen": {"model": "deepseek-v4.1-flash", "model_returned": "..", "variant": 0, "usage": {}}}
```
Generator skips/errors go to `s3_skipped.jsonl` (`skip_reason`). Thai year answers are Buddhist-era with
the CE year as an alias; `answer_value` is always CE.

`verified.jsonl` / `rejected.jsonl` (S4): candidate rows plus
- `tier_original`; `demoted_from: {tier, op, dropped_fact}` when a T3 was answerable without one page
  (then `tier: T2`, `op: bridge|comparison`, `facts` without the dropped fact);
- `checks`: `step1` (`repairs` = quote snapping, `langid`, `leaks`, `now_words`),
  `closed_book_flash` and `closed_book_pro` (`{model_returned, n, correct, rate, answers, values,
  per_sample}`; flash stops early once 2 samples agree), `step3` (`grounded {answer, correct,
  model_returned}`, `loo [{removed, answer, answerable}]`), `step4` (`uniqueness {status:
  ok|conflict|no_xref_pages, sources, result, conflicts}`, `criteria {verdict, fails, items,
  missing_items, model_returned}`);
- rejected rows only: `rejected_at: {step: 1-4, name}`, `reasons: [..]`.
Pro closed-book is computed only for items that pass all four steps (it is a stored flag, not a filter).

`test.jsonl` / `pool.jsonl` (S6, internal): verified rows plus `id`
(`<lang>-<tier>-<op>-<path number><variant>`, plus a `d` suffix for items demoted from T3 to T2, whose path number
could otherwise collide with a T2 path's; since 2026-11-25) and `split`. `s6_duplicates.jsonl`: rows removed as
near-duplicates with `duplicate_of`, `duplicate_reason` (same path | same entities+answer | bge-m3 cos).

`test.xlang.jsonl` (S7, internal): the source row's fields with `id: <src id>-<lang>`, `src_id`,
`src_lang`, `lang`, translated `question`/`answer`/`aliases` (aliases include the source answer and
aliases), `facts[*].answer_src` / `sub_question_src`, `src_question`, `src_answer`,
`translation {model, model_returned, attempts, names_used, country_stated, back_translation,
bt_judge, bt_model_returned, history}`, `checks {closed_book_flash, criteria}`.
`xlang_rejected.jsonl`: `{src_id, lang, step: script_check|back_translation|closed_book|criteria|
llm_error, detail}`.

Release (S8, `data/sea-queries-v2/queries/`): v1's question format plus `answer_type`, `answer_value`,
`facts[*].doc_id`, `facts[*].evidence`, `facts[*].stated_in: null`, `gold[*].doc_id`, `gold[*].revid`,
`country`, `assumes_country`, `locality: null`, and `meta` = `{type, popularity, hidden_names,
hidden_qids, path_id, cand_id, has_web, tier_original, demoted_from, closed_book {flash, pro},
closed_book_correct, closed_book_pro_rate, model_returned {generate, closed_book_flash,
closed_book_pro, grounded, uniqueness, criteria, (translate, back_translation)}, checks {...},
review: null, (translation)}`. `corpus.jsonl` holds the gold pages only (full text), `names.jsonl`
the name-table rows of test and pool entities; the full format is documented in the release README.
Spot-check sheets: `data/sea-queries-v2/queries/review/spotcheck*.csv`.
