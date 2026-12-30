# WP1.1: Query generation pipeline for SEA Queries v2

This document explains how the questions of SEA Queries v2 are generated. It describes the design; the code is not written yet.

## Goal

SEA Queries v2 is a test set of questions in five languages: Thai (`th`), Indonesian (`id`), Vietnamese (`vi`), Malay (`ms`) and Filipino (`fil`). Each question comes with its answer, the web pages that contain the answer (the gold documents), and the list of facts needed to reach the answer. The set is used to measure how well a search pipeline finds the right pages for questions in these languages.

The target is 750 native questions: 50 per language and tier. A native question is written in the same language as its gold documents. Each native question is also translated into the other languages, which gives about 3,750 cross-language variants. A separate training pool is built for Thai, Indonesian and Vietnamese only. Malay and Filipino are kept for evaluation, to test whether a planner trained on three languages also works on languages it has not seen.

## The idea: from documents to questions

The pipeline works backwards. It does not write a question and then look for pages that answer it. It first picks real pages and the facts they state, and then asks a language model to write a question that only those pages can answer. This guarantees that every question has an answer on the live web, and that we know exactly which pages hold it.

The documents come from two sources. The first is Wikipedia in the five languages. The second is the open web, found through the FineWeb-2 crawl and fetched again live. Wikidata is not a source of documents. It is used only for structure: it tells us which entities exist, how they relate to each other, and what they are called in each language.

## The three tiers

The tier of a question is the number of documents needed to answer it. It is fixed by the pages chosen before the question is written, not judged afterwards.

- **T1 (one document).** A single fact from one page. Example: "In which year was X founded?"
- **T2 (two documents).** Either a *bridge*, where the question names entity A, describes entity B through A without naming it, and asks about B ("Where was the director of film A born?"); or a *comparison*, where the question names two entities and compares one attribute ("Which was founded first, X or Y?").
- **T3 (three documents).** Either a *chain* of three pages linked by two hidden entities, or a comparison across three pages, such as a temporal question or "how many years between".

## What v2 changes from v1

The v1 reports showed eight problems, and each one is addressed by a stage of this pipeline.

1. Many facts were also stated in English, so the questions did not really test local-language search. v2 labels each fact with the languages it is stated in (S5).
2. Some answers were not unique. v2 checks each fact against other sources (S4).
3. Translations invented names that no page uses. v2 only allows names from a name table (S1, S7).
4. The country implied by the question's language was lost in translation. v2 states the country in translations (S7).
5. The closed-book flag missed most questions the model already knew. v2 runs the closed-book test with the evaluation reader itself, on every question (S4, S7).
6. There were few comparison questions. v2 sets minimum counts per question type (S6).
7. Web pages only appeared in T1. v2 lets the last hop of a T2 or T3 question land on a web page (S2).
8. There were fewer questions than planned. v2 generates more candidates, with the ratio set by a pilot run (S3).

## Models

All model calls go through the proxy described in `notes/api.md`. The key is read from the `DS_KEY` environment variable and is never written to a file.

Generation and translation use `deepseek-v4.1-flash`. Verification uses `deepseek-v4-pro`. Using a different model to check the generator's work follows the proposal's rule that generation and verification are done by different models. The one exception is the closed-book test, which also uses flash, because flash is the reader used at evaluation time and the test must show what that reader already knows.

Three practical points apply to every stage. The model name returned by the API is logged on every row, because the proxy silently remaps some names. Every call is cached by model and prompt, so a stage can stop and resume. The proxy handles about six parallel requests, so cheap checks always run before expensive ones.

## Stages

### S1: Seeds and name table

This stage chooses the entities the questions will be about. A seed is a Wikidata entity that has a Wikipedia page in one of the five languages and belongs to a country of the region: Thailand, Indonesia, Vietnam, Malaysia (with Brunei) or the Philippines. Seeds are spread evenly over entity types (person, place, work, organisation, event, culture) and over popularity, so the set is not made up only of famous people.

The stage also builds a name table. For each entity, it stores every name that already exists: labels, aliases and native names in the five languages, English and Chinese. This table is used throughout the pipeline. It tells the filters which names must stay hidden in a question, it supplies the search terms for S5, and it is the only source of names a translation may use in S7.

### S2: Pages and paths

This stage collects the documents and decides which combinations of documents can carry a question.

For each seed and its linked entities, the current Wikipedia text is fetched live. Web pages are found by searching the FineWeb-2 subsets of the five languages for names from the name table. Each web page is fetched again live and kept only if its live text still matches the crawl. A page that has disappeared or changed is dropped, since the search pipeline could not return it.

Each page's language is detected with GlotLID or OpenLID. These tools can tell Malay from Indonesian, which the common fastText detector cannot.

A *path* is the skeleton of one question: the entities, the relations between them, and the page that states each fact. A T1 path is one entity and one page. A T2 or T3 path is a chain of entities joined by Wikidata relations. A relation is used only if the entity has exactly one value for it and the value has no end date. This is counted on the data and not assumed from the relation's name, since relations such as "educated at" often have several values. This rule is the first guard against questions with more than one answer. The last page of a T2 or T3 path may be a web page, so that multi-hop questions are not Wikipedia-only.

### S3: Question generation

This stage writes the questions. The generator (`deepseek-v4.1-flash`) receives one path, the passages that state its facts, the stored names of its entities and the target language. The instructions are in English; the question is written in the target language.

The generator returns one candidate in JSON: the question, the answer and its type, a normalised value (an ISO date or a number), the aliases of the answer, the facts in reasoning order (each with a sub-question, its answer and an exact quote from the page), the names of the entities the question hides, and a flag saying whether the question relies on the reader assuming the country.

The prompt carries rules learned from v1 failures. Words such as "first", "main", "official" or "current" are used only if the page states that property. A description of a hidden entity must point to exactly one entity. Malay must be Malaysian Malay, not Indonesian. Filipino may contain everyday English words but must have Filipino grammar. A Thai year answer is given in the Buddhist era with the Common Era year as an alias.

More candidates are generated than needed, because most are filtered out. The ratio is higher for T2 and T3, which pass less often. A pilot run of a few hundred candidates sets the ratio per language and tier.

### S4: Filters

This stage removes bad candidates. The four filters run in order of cost, so the expensive ones only see candidates that survived the cheap ones. Every rejected candidate is kept with its reason, so pass rates can be reported.

**Step 1, programmatic checks.** These are exact checks in code and cost nothing. Each evidence quote occurs in its page, and the fact's answer occurs in the quote. The final answer does not appear in the question (except in a comparison, where the answer is one of the two named entities). No hidden name appears in the question in any script, checked against the name table. The question is in the target language. The question contains no word meaning "now" or "current".

**Step 2, closed-book test.** The question is asked without any document, three times each to flash and to pro. If flash answers correctly two or three times, the candidate is dropped: a question the reader already knows does not test search. The rate for pro is stored as a flag. A comparison question has only two possible answers, so a guess is right half the time; there, an answer counts as correct only if it also states both compared values correctly.

**Step 3, grounded test and leave-one-out.** The verifier (pro) does not see the gold answer. Given all gold pages, it must answer correctly. With any one page removed, it must fail or decline to answer. This proves that the pages are sufficient and that each one is necessary. A T3 candidate that can be answered with two pages is moved to T2.

**Step 4, uniqueness and final checklist.** Each sub-question is answered again from other sources: the entity's Wikipedia pages in other languages and the search results of S5. If another source gives a different value, the candidate is dropped. Finally, the verifier grades the candidate against the written criteria in `src/criteria/v2/`: `in_lang.md` together with the hop file for its tier (`1_hop.md`, `2_hop.md` or `3_hop.md`). The candidate passes only if no item fails. These criteria are the last gate, and they cover what code cannot judge: plainly stated facts, a single unambiguous answer, stability over time, nothing given away, a scorable answer and natural wording.

### S5: Locality labels [deferred]

This stage records, for each fact, the languages in which the fact can be found on the web. It is the main new field of v2.

For each fact, a web search is run in English, Chinese and the other four SEA languages, using the entity names from the name table. A judge (pro) decides whether any result states the fact. The entity's Wikipedia pages in those languages are checked as well. The result is stored per fact as `stated_in`, and per question as `locality`, which is one of `local-only`, `en-available` or `multi`.

With this label, results can be reported separately for questions that truly require local-language pages. In v1 this was not possible, and about half of the correctly answered questions could also be answered from English pages.

The search used here is an independent web search engine, not the production search API under test. If questions were selected by what the production API fails to find, the baseline would look bad by construction.

### S6: Dedup, balance and split

This stage selects the final test set from the verified candidates.

Near-duplicate questions are removed using bge-m3 embeddings. Then 50 questions per language and tier are sampled under quotas: at least 15 comparisons in T2, at least 10 temporal or numeric questions in T3, at least 60% local-only questions (fewer for Filipino, where most pages are in English), at least 40% of questions with a non-Wikipedia gold page, and a balance over entity types and popularity.

The remaining verified candidates in Thai, Indonesian and Vietnamese form the training pool. No entity appears in both the pool and the test set, so a planner cannot learn test answers from training.

### S7: Cross-language variants

This stage creates the cross-language questions: the same question asked in a language other than that of its gold documents. Each test question is translated into English and the other four SEA languages by flash. The question, answer, aliases and facts are translated; the gold documents stay as they are.

Two constraints address the v1 failures. First, every entity name in a translation must come from the name table. If the target language has no name for the entity, the source name or the English label is kept. A script enforces this, so no invented transliteration gets in. Second, when the native question relied on the reader assuming the country, the translation states the country, because a reader of another language would assume a different one.

Each translation is then checked. The verifier translates it back and compares it with the source; a translation that fails is regenerated once and then dropped. The closed-book test of S4 is run again on each variant. Last, the variant is graded against `out_lang.md` and the hop file for its tier.

### S8: Spot-check and release

Native speakers review 10% of the questions in each language, native and translated, starting with Malay and Filipino, where the model is weakest. If the reviewers reject many questions of one kind, the corresponding filter or prompt is fixed and the affected stages are run again.

The release folder `data/sea-queries-v2/queries/` contains `test.jsonl` (native questions), `test.xlang.jsonl` (cross-language variants), `pool.jsonl` (training pool), `corpus.jsonl` (the gold pages), `names.jsonl` (the name table) and a README with the pass rates of every stage.

## Risks specific to Malay and Filipino

**Filipino.** The Tagalog Wikipedia is small and has many stub pages, and most Philippine news is written in English. Few facts exist only in Filipino, so the pass rate will be low and the local-only quota is set lower.

**Malay.** The risk is the opposite. Malay and Indonesian are close, so Indonesian pages answer many Malay questions, and the generator tends to slip into Indonesian wording. Language detection, the generation prompt and the criteria all treat Indonesian as a different language from Malay, and the locality check does the same in both directions.

## Summary of inputs and outputs

| Stage                  | Input                                                 | Output                                                                                                                  | Model                                  |
| ---------------------- | ----------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| **S1 Seeds and names** | Wikidata                                              | `seeds.jsonl`: the entities to ask about<br>`names.jsonl`: every existing name of each entity                           | none                                   |
| **S2 Pages and paths** | seeds, names, live Wikipedia, FineWeb-2               | `corpus.jsonl`: the pages<br>`paths.jsonl`: one question skeleton per row (entities, relations, the page for each fact) | none                                   |
| **S3 Generate**        | paths, passages, names, target language               | `candidates.jsonl`: question, answer, aliases, facts with quotes, hidden names                                          | v4.1-flash                             |
| **S4 Filter**          | candidates, corpus, names, `src/criteria/v2/`         | `verified.jsonl`: items that passed<br>`rejected.jsonl`: items that failed, with the reason                             | flash (closed-book), v4-pro (the rest) |
| **S5 Locality**        | verified items, names, an independent web search      | the same items, each fact labelled with the languages it is stated in                                                   | v4-pro                                 |
| **S6 Select**          | labelled items, quotas                                | `test.jsonl`: 750 native questions<br>`pool.jsonl`: training pool for th/id/vi                                          | bge-m3 (dedup)                         |
| **S7 Translate**       | `test.jsonl`, names, `src/criteria/v2/`               | `test.xlang.jsonl`: about 3,750 cross-language variants                                                                 | flash (translate), v4-pro (check)      |
| **S8 Release**         | samples of the test set and variants, native speakers | `data/sea-queries-v2/queries/` with a README                                                                            | humans                                 |
