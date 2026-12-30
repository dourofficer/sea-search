# Criteria: out-of-language query

The question is in a language other than that of its gold documents, for example an Indonesian or English question answered from Thai pages. Most such questions are translations of a native question; some are written directly. Grade it together with one hop checklist: `1_hop.md`, `2_hop.md` or `3_hop.md`.

## Inputs

- `question`: the query being graded, in language `lang` (`en`, `th`, `id`, `vi`, `ms` or `fil`).
- `tier`, `op`: the number of hops (`T1`, `T2`, `T3`) and the type of question.
- `answer`, `aliases`: the gold answer and its other accepted forms.
- `facts`: the facts the answer needs, in reasoning order. Each has a `sub_question`, its `answer`, and the `url` of the doc that states it.
- `hidden_names`: names of the entities the question describes without naming them (multi-hop only).
- `docs`: the gold documents, one per fact and in the same order. Each has `url`, `lang`, `title`, `text`, and `evidence` (the passage that states the fact).
- `src_question`, `src_answer`, `src_lang`: the native question this one was translated from, with its answer and language. For a question written directly these are absent: OUT-4 is N/A, and OUT-5 compares with the docs only.
- `names`: known names of the entities in each language, from Wikidata. Optional.

## How to grade

Mark each item PASS, FAIL or N/A, and quote the words of the question or the doc that decide it. The query passes only if no item fails.

## Items

- **OUT-1 Written in `lang`.** The whole question is in `lang`. Words from another language appear only in proper names, titles of works and everyday loanwords.
  - `ms`: no word used only in Indonesian (bisa, uang, rumah sakit, kantor, mobil).
  - `fil`: everyday English words are allowed, but the grammar is Filipino (*ang*, *ng*, *sa*, Filipino verb forms).

- **OUT-2 Names in a form that exists.** Each entity named in the question is written in a form found in the docs, in `names`, or in common use in `lang`. Prefer the established form in `lang`; otherwise use the Latin-script or English form; otherwise use the form in the docs' own script. A transliteration made up for this question fails, because no page uses it. Fail: Thai-script 'บาราดาอี' for 'Bharada E'.

- **OUT-3 Country stated.** The question names the country of the entity, or a place that fixes it. The exception is a name in the question that already identifies one entity worldwide. Fail: 'Siapa pendiri Dewan Nasional Perempuan?' about Thailand's National Council of Women; an Indonesian reader, and a search, go to Indonesia.

- **OUT-4 Faithful to the source.** The question has the same entities, relations, asked attribute and constraints (dates, places, qualifiers) as `src_question`. Nothing is dropped, and nothing is added except the country of OUT-3. Entities hidden in the source stay hidden.

- **OUT-5 Same answer.** `answer` is the same value as `src_answer` and the docs, converted exactly. Thai Buddhist Era year = Common Era year + 543 (1896 ↔ 2439).

- **OUT-6 Natural.** The question reads as natural `lang`, as a native speaker would write it.
