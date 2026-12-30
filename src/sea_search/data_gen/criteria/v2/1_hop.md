# Criteria: 1-hop query (T1)

One document answers the question (`op`: `single`). Grade it together with `in_lang.md` or `out_lang.md`, which list the inputs.

Mark each item PASS or FAIL, and quote the words of the question or the doc that decide it. The query passes only if no item fails.

## Items

- **H1-1 Grounded.** The doc's text states the answer to exactly what the question asks: the same subject, attribute, time and place. Fail if the fact is:
  - only implied, hedged, or one of several competing versions ('konon', 'สันนิษฐานว่า');
  - an opinion;
  - only in the title or the URL;
  - contradicted elsewhere in the doc.

- **H1-2 One hop.** The question names its subject directly. A subject described through another entity, such as 'the composer of song X', makes it a 2-hop question.

- **H1-3 Unambiguous.** The question can be understood without the doc and has exactly one answer.
  - It does not refer to 'the article', 'this event' or 'the above'.
  - The doc gives no second value that also fits.
  - 'First', 'largest', 'main', 'official' or 'only' appear only if the doc states that property in those terms.
  - An event or case that shares its name with others carries its year. Fail: 'bão Noru', since typhoons of that name struck in 2017 and 2022.

- **H1-4 Time-stable.** The answer will not change.
  - The question has no 'current', 'now', 'latest' or 'this year'.
  - A fact that holds for a time (an office, a record, a statistic) has its year.
  - A place that is no longer an administrative unit is called former or given a year. Vietnam, for example, abolished its districts and merged provinces in 2025.

- **H1-5 Answer not given away.** Neither `answer` nor an alias appears in the question, in any spelling or script, and the question's wording does not spell out the answer.

- **H1-6 Scorable answer.** `answer` is one complete, short value: a name, a date, a number with its unit, a place, or a short noun phrase. It is not a sentence, a list, yes or no, or a range. Every alias is the same value in another form. None is a different value, or a broader term that would match wrong answers ('Pasola' for 'Kampung Tangguh Pasola').
