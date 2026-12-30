# Criteria: in-language query

The question is in the same language as all its gold documents, for example a Thai question answered from Thai pages. Grade it together with one hop checklist: `1_hop.md`, `2_hop.md` or `3_hop.md`.

## Inputs

- `question`: the query being graded, in language `lang` (`th`, `id`, `vi`, `ms` or `fil`).
- `tier`, `op`: the number of hops (`T1`, `T2`, `T3`) and the type of question.
- `answer`, `aliases`: the gold answer and its other accepted forms.
- `facts`: the facts the answer needs, in reasoning order. Each has a `sub_question`, its `answer`, and the `url` of the doc that states it.
- `hidden_names`: names of the entities the question describes without naming them (multi-hop only).
- `docs`: the gold documents, one per fact and in the same order. Each has `url`, `lang`, `title`, `text`, and `evidence` (the passage that states the fact).

## How to grade

Mark each item PASS, FAIL or N/A, and quote the words of the question or the doc that decide it. The query passes only if no item fails.

## Items

- **IN-1 Written in `lang`.** The whole question is in `lang`. Words from another language appear only in proper names, titles of works and everyday loanwords.
  - `ms`: no word used only in Indonesian (bisa, uang, rumah sakit, kantor, mobil).
  - `fil`: everyday English words are allowed, but the grammar is Filipino (*ang*, *ng*, *sa*, Filipino verb forms).

- **IN-2 Names as the docs write them.** Each entity named in the question is spelled as in the docs, or in a form in common use in `lang`. Search matches names literally. Fail: 'จอห์น วัญญู' where the page has 'จอห์น วิญญู'.

- **IN-3 The place is clear.** If the question does not name the country, a native reader of `lang` would assume the country the docs are about, and only one entity of that name exists there. Fail: 'Bilakah Majlis Agama Islam ditubuhkan?', since every Malaysian state has one.

- **IN-4 Natural.** The question reads as natural `lang`, as a native speaker would write it.
