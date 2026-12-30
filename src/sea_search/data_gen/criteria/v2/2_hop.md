# Criteria: 2-hop query (T2)

Two documents are needed, one per fact. `op` is `bridge` (the question names A, describes B through A, and asks about B) or `comparison` (the question names two entities and compares one attribute). Grade it together with `in_lang.md` or `out_lang.md`, which list the inputs.

Mark each item PASS, FAIL or N/A, and quote the words of the question or the doc that decide it. The query passes only if no item fails.

## Items

- **H2-1 Grounded facts.** Each fact is one step of the question, and its own doc's text states it plainly. In a bridge, fact 2 names the entity that fact 1 found. Fail if a fact is:
  - only implied, hedged, or one of several competing versions;
  - an opinion;
  - only in the title or the URL;
  - contradicted elsewhere in its doc.

- **H2-2 Both docs needed.** With either doc alone, the answer cannot be found. Fail:
  - in a bridge, doc 2 also states the link from A;
  - in a comparison, one doc gives both values.

- **H2-3 Unambiguous.** The question can be understood without the docs and has exactly one answer.
  - In a bridge, by doc 1, A has exactly one entity in the relation. Fail: 'the film directed by A' when A directed several.
  - No doc gives a second value that also fits its fact.
  - 'First', 'largest', 'main', 'official' or 'only' appear only if the doc states that property in those terms.
  - An event or case that shares its name with others carries its year.

- **H2-4 Time-stable.** The answer will not change.
  - The question has no 'current', 'now', 'latest' or 'this year'.
  - A fact that holds for a time (an office, a party membership, a record) has its year.
  - A place that is no longer an administrative unit is called former or given a year. Vietnam, for example, abolished its districts and merged provinces in 2025.

- **H2-5 Nothing given away.** The question does not state what the docs are needed to find, in any spelling or script.
  - In a bridge: neither `answer` nor an alias, and no form of B's name (full or short name, nickname).
  - In a comparison: neither of the values compared. Both entities are named, and the answer is one of them.

- **H2-6 Scorable answer.** `answer` is one complete, short value: a name, a date, a number with its unit, a place, or a short noun phrase. It is not a sentence, a list, yes or no ('Is X older than Y?'), or a range. Every alias is the same value in another form; none is a different value or a broader term.

- **H2-7 Comparable (comparison only; N/A for bridge).** The two entities are of the same kind. Both docs give the same attribute in the same sense, at a precision the question can compare (both founding years, the same unit), and the values differ. The answer is one of the two entities, named as in the question. For a 'how many years between' question, the answer is the difference between the two values.
