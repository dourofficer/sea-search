# Criteria: 3-hop query (T3)

Three documents are needed, one per fact. `op` is one of:
- `chain`: the question names A, B is related to A, C to B, and the answer is an attribute of C.
- `temporal` or `years_between`: the question names A, describes two entities B1 and B2 through A, and compares a date of each.

Grade it together with `in_lang.md` or `out_lang.md`, which list the inputs.

Mark each item PASS, FAIL or N/A, and quote the words of the question or the doc that decide it. The query passes only if no item fails.

## Items

- **H3-1 Grounded facts.** Each fact is one step of the question, and its own doc's text states it plainly.
  - In a chain, fact 2 names the entity that fact 1 found, and fact 3 the entity that fact 2 found.
  - In `temporal` and `years_between`, fact 1 gives B1 and B2, and facts 2 and 3 give their dates.

  Fail if a fact is only implied, hedged, or one of several competing versions; an opinion; only in the title or the URL; or contradicted elsewhere in its doc.

- **H3-2 All three docs needed.** With any one doc removed, the answer cannot be found. Fail:
  - doc 1 already states the second hidden entity ('ตั้งอยู่ที่เขตหลักสี่ กรุงเทพมหานคร' gives both the district and the city);
  - one doc gives two of the facts;
  - a chain loops back to A, as in 'the child of A's father'.

- **H3-3 Unambiguous.** The question can be understood without the docs and has exactly one answer.
  - Each relation gives exactly one entity by its doc; in `temporal` and `years_between`, exactly two.
  - No doc gives a second value that also fits its fact.
  - 'First', 'largest', 'main', 'official' or 'only' appear only if the doc states that property in those terms.
  - An event or case that shares its name with others carries its year.
  - Each time phrase sits next to the event it dates. Fail: 'pada tahun 1982' placed where it can date the 1999 takeover rather than the acquisition.

- **H3-4 Time-stable.** The answer will not change.
  - The question has no 'current', 'now', 'latest' or 'this year'.
  - A fact that holds for a time (an office, a party membership, a record) has its year.
  - A place that is no longer an administrative unit is called former or given a year. Vietnam, for example, abolished its districts and merged provinces in 2025.

- **H3-5 Nothing given away.** Neither `answer` nor an alias appears in the question, in any spelling or script. No hidden entity (B and C, or B1 and B2) is named in any form: full or short name, nickname, or another script.

- **H3-6 Scorable answer.** `answer` is one complete, short value: a name, a date, a number with its unit, a place, or a short noun phrase. It is not a sentence, a list, yes or no, or a range. Every alias is the same value in another form; none is a different value or a broader term.

- **H3-7 Comparable dates (`temporal` and `years_between` only; N/A for chain).** Both dates are the same kind (both birth dates, or both founding dates) and differ at the precision compared. For `temporal`, the answer is the earlier or the later of B1 and B2, as asked. For `years_between`, it is the difference in years.
