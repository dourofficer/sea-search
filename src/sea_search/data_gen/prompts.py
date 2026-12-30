"""Prompt templates for S3-S7. Instructions are in English; questions are in the target language."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from .io import CRITERIA

CRITERIA_DIR = CRITERIA / "v2"

LANG_NAME = {"th": "Thai", "id": "Indonesian", "vi": "Vietnamese",
             "ms": "Malay (Malaysian Malay, Bahasa Melayu)", "fil": "Filipino", "en": "English", "zh": "Chinese"}

LANG_RULES = {
    "th": ("Write standard Thai with Arabic digits. Years are written in the Buddhist Era (พ.ศ.) as Thai "
           "pages do: a year answer is the Buddhist-era year (e.g. answer \"2477\"), its aliases include the "
           "Common-Era year (\"1934\") and \"พ.ศ. 2477\", and answer_value is the Common-Era value (\"1934\"). "
           "A date answer is written the Thai way (\"27 มิถุนายน 2477\") with the CE form as an alias."),
    "id": "Write standard Indonesian (Bahasa Indonesia).",
    "vi": "Write Vietnamese with full and correct diacritics.",
    "ms": ("Write Malaysian Malay (Bahasa Melayu as used in Malaysia), NOT Indonesian. Use Malaysian words "
           "and spelling: 'boleh' not 'bisa', 'wang' not 'uang', 'hospital' not 'rumah sakit', 'pejabat' not "
           "'kantor', 'kereta' not 'mobil', 'universiti' not 'universitas', 'negeri' for a state, 'filem' not "
           "'film', 'dilahirkan' or 'lahir', months 'Mac, Jun, Julai, Ogos, Disember'. Question words such as "
           "'Bilakah', 'Di manakah', 'Siapakah', 'Pada tahun berapakah' are natural."),
    "fil": ("Write Filipino (Tagalog-based). Everyday English loanwords are allowed, but the grammar must be "
            "Filipino: case markers ang/ng/sa/si/ni/kay, Filipino verb forms and question words (e.g. "
            "'Saan ipinanganak si ...?', 'Kailan itinatag ang ...?', 'Sino ang ...?', 'Ilang taon ...?'). "
            "Never an English sentence with a few Tagalog words."),
    "en": "Write natural, plain English.",
}

OP_RULES = {
    "single": ("T1 `single`: the question asks for ONE fact about the entity of the page, and names that entity. "
               "Choose a fact the passage states plainly and that has one short answer: a date, a number with "
               "its unit, a person, a place or an organisation. Prefer a specific detail over the most famous "
               "fact about the entity (the test is about finding pages, so a fact the reader is unlikely to "
               "know by heart is better). Do not ask for the defining category from the first sentence."),
    "bridge": ("T2 `bridge`: the question names entity A (the subject of fact 1), describes entity B (the object "
               "of fact 1) only through its relation to A, WITHOUT naming B, and asks for fact 2 about B. "
               "Example: 'Where was the director of film A born?'. The answer is the object/value of fact 2."),
    "comparison": ("T2 `comparison`: the question names both entities and compares the one attribute the facts "
                   "give (e.g. 'Which was founded first, X or Y?', 'Who was born earlier, X or Y?', 'Which is "
                   "larger, X or Y?'). The answer is the name of one of the two entities, written exactly as in "
                   "the question. The compared values must NOT appear in the question. If the two values are "
                   "equal at the precision you would compare, skip."),
    "chain": ("T3 `chain`: the question names entity A (subject of fact 1), describes B (object of fact 1) "
              "through A and C (object of fact 2) through B, never naming B or C, and asks for fact 3 about C. "
              "Example: 'In what year was the birthplace of the founder of A established?'. The answer is the "
              "object/value of fact 3."),
    "temporal": ("T3 `temporal`: the question compares a date of the same kind across the entities of the facts "
                 "and asks which is earlier (or later); the answer is the name of that entity, written as in the "
                 "question. Name every compared entity exactly as its page names it (do not describe it instead), "
                 "unless fact 1 links a named entity A to the compared entities. The dates must NOT appear in the "
                 "question."),
    "years_between": ("T3 `years_between`: fact 1 links the named entity A to a hidden entity B; facts 2 and 3 "
                      "give the same kind of date for B and for a second named entity C. The question names A and "
                      "C, describes B only through A (never naming B), and asks explicitly for the difference "
                      "between the two CALENDAR YEARS: how many years separate the year in which B's event happened "
                      "and the year in which C's event happened. Months and days do not count, so never ask 'how "
                      "many years after X did Y happen', 'how old' or 'how long', which invite counting completed "
                      "years between the full dates. The answer is that difference of the two years (the expected "
                      "answer is given below), answer_type number, answer_value the number. Neither the dates nor "
                      "their years may appear in the question."),
}

# years_between: natural phrasing of "how many years separate the year X happened and the year Y happened"
# (<B> = the description of B through A, <C> = the name of C; adapt the event word to the kind of date)
YB_PHRASING = {
    "th": ["ปีที่ <B> ก่อตั้ง กับปีที่ <C> ก่อตั้ง ห่างกันกี่ปี", "ปีเกิดของ <B> กับปีเกิดของ <C> ห่างกันกี่ปี"],
    "id": ["Berapa tahun selisih antara tahun berdirinya <B> dan tahun berdirinya <C>?",
           "Berapa tahun selisih antara tahun kelahiran <B> dan tahun kelahiran <C>?"],
    "ms": ["Berapakah beza tahun antara tahun <B> ditubuhkan dengan tahun <C> ditubuhkan?",
           "Berapakah beza tahun antara tahun kelahiran <B> dengan tahun kelahiran <C>?"],
    "vi": ["Năm thành lập của <B> và năm thành lập của <C> cách nhau bao nhiêu năm?",
           "Năm sinh của <B> và năm sinh của <C> cách nhau bao nhiêu năm?"],
    "fil": ["Ilang taon ang pagitan ng taon ng pagkakatatag ng <B> at ng taon ng pagkakatatag ng <C>?",
            "Ilang taon ang pagitan ng taon ng kapanganakan ng <B> at ng taon ng kapanganakan ni <C>?"],
    "en": ["How many years separate the year <B> was founded and the year <C> was founded?",
           "How many years separate the birth year of <B> and the birth year of <C>?"],
}
YB_UNIT = {"th": "ปี", "id": "tahun", "ms": "tahun", "vi": "năm", "fil": "taon", "en": "years"}

# grounded / closed-book rule for years_between questions (not sent when SEA_PROMPTS_V1=1, see common.legacy_prompts)
YB_GROUNDED_RULE = ("The question asks how many years separate two calendar years: take the year of each of the "
                    "two dates and subtract the earlier year from the later one; months and days do not count (e.g. "
                    "20 November 1950 and 3 February 1962 are 12 years apart). A Thai Buddhist-era year (CE + 543) "
                    "gives the same difference. The answer is that exact whole number of years with its unit, not a "
                    "range, an approximation or years and months.")
YB_CLOSED_BOOK_RULE = ("If the question asks how many years separate two years, answer with the exact difference of "
                       "the two calendar years as a whole number with its unit (months and days do not count).")


def _yb_lines(path: dict) -> list[str]:
    from .common import years_between_gold
    diff = years_between_gold(path["hops"])
    if diff is None:
        return []
    lang = path["lang"]
    y = [str(h.get("value"))[:4] for h in path["hops"][1:]]
    unit = YB_UNIT.get(lang, "")
    pats = " / ".join(f"'{p}'" for p in YB_PHRASING.get(lang, YB_PHRASING["en"]))
    return [f"- Expected answer: {diff} (= |{y[0]} - {y[1]}|, the years of facts 2 and 3; a Thai Buddhist-era "
            f"year gives the same difference). Write the answer as \"{diff} {unit}\", answer_value \"{diff}\", and "
            f"give the bare number \"{diff}\" among the aliases.",
            f"- Natural ways to ask this in {LANG_NAME[lang]} (adapt the event word to the kind of date: born, "
            f"died, founded, opened, ...): {pats}"]

GEN_RULES = """1. ONE natural question with ONE answer, as a native speaker of {lang_name} would type it into a search
   engine or ask a librarian. Never combine several questions and never ask for the intermediate entities:
   'Who wrote X, and where was he born?' is wrong; 'Where was the author of X born?' is right. No preamble,
   no quotes around it, no hints.
2. Write the names the question names as the pages write them, or in a form in common use in {lang_name}.
   Never invent a transliteration.
3. Hidden entities (listed above as HIDDEN) must not appear in the question in any form: full or short name,
   nickname, initials, translation or another script. Describe each one through its relation to the previous
   entity, and make sure the description points to exactly one entity (e.g. 'the director of film X' only if
   the page gives X exactly one director).
4. Use 'first', 'main', 'official', 'largest', 'only', 'oldest' or similar words only if the page states that
   property in those terms.
5. Nothing time-dependent: never use words meaning 'now', 'current(ly)', 'latest', 'today', 'this year' (in any
   language, e.g. ปัจจุบัน, saat ini, kini, sekarang, hiện nay, ngayon, kasalukuyan). If a fact holds only for a
   period (an office, a record, a statistic, a membership), put its year in the question.
6. The answer (in any spelling or script) must not appear in the question. Do not refer to 'the article',
   'this page' or 'the above'; the question must make sense on its own.
7. An event or case that shares its name with others carries its year. A place that is no longer an
   administrative unit is called former or given a year (Vietnam abolished districts and merged provinces in
   2025).
8. Use only facts that the passage states plainly: not implied, hedged ('reportedly', 'konon',
   'สันนิษฐานว่า'), disputed or an opinion. If the passage gives two competing values, skip.
9. The answer is one short value: a name, a date, a number with its unit, a place or a short noun phrase. Not a
   sentence, a list, yes/no or a range.
10. If the question does not name the country and relies on the reader assuming it ({country}), set
   assumes_country to true. Make sure that, with that assumption, the description fits exactly one entity
   (e.g. not 'the Islamic Council' when every state has one).
11. {lang_rule}"""

GEN_OUTPUT = """Return one JSON object with exactly these keys, in this order:
{{
 "plan": "1-3 short sentences in English: which fact(s) you ask about, how each hidden entity is described, and why the answer is unique and stated on the page",
 "question": "the question in {lang_name}",
 "answer": "the short answer in {lang_name}, as the page states it",
 "answer_type": "person | place | organisation | work | date | year | number | other",
 "answer_value": "for dates and years the Common-Era ISO value ('YYYY-MM-DD', 'YYYY-MM' or 'YYYY'); for numbers a plain number with '.' as decimal point and no unit; otherwise null",
 "aliases": ["other accepted forms of the SAME value: other spellings, the English or Latin-script form, full and short name, other date formats, the number with its unit; never a different, broader or narrower value"],
 "facts": [
   {{"sub_question": "a self-contained one-step question in {lang_name} for this fact only; it NAMES the fact's subject (for fact 2 onwards: the entity found by the previous fact, e.g. 'Where was <B> born?')",
     "answer": "this step's answer as the page states it",
     "quote": "an exact, contiguous copy of the 1-2 sentences of the passage that state this fact (copy every character exactly)"}}
 ],
 "hidden_names": ["names of the entities the question describes without naming them, as the pages write them"],
 "assumes_country": true or false,
 "compared": [{{"entity": "entity name as in the question", "value": "its compared value (ISO date or number)"}}],
 "direction": "for comparison/temporal: which extreme the question asks for: earliest | latest | largest | smallest; otherwise null"
}}
"facts" has exactly {n_facts} element(s), one per fact above and in the same order. "compared" is [] unless the
operation is comparison, temporal or years_between. If the passages cannot support a good question under these
rules, return {{"skip": true, "reason": "..."}} instead."""


def _fmt_names(names_tbl, qid, lang):
    tl = names_tbl.names(qid, lang)[:6]
    en = names_tbl.names(qid, "en")[:3]
    parts = []
    if tl:
        parts.append(f"{lang}: {json.dumps(tl, ensure_ascii=False)}")
    if en:
        parts.append(f"en: {json.dumps(en, ensure_ascii=False)}")
    return "; ".join(parts) or "(no stored names)"


def gen_prompt(path: dict, docs: list[dict], names_tbl, hidden: set, variant: int = 0) -> str:
    lang = path["lang"]
    from .common import COUNTRY_IN
    country = COUNTRY_IN.get(path.get("country"), {}).get("en", path.get("country"))
    lines = [
        f"You write one question for a test set that measures how well a search pipeline finds web pages "
        f"for questions in Southeast-Asian languages. The question must be answerable only by reading the "
        f"given pages, one page per fact.",
        "",
        "## Target",
        f"- Language of the question: {LANG_NAME[lang]} (`{lang}`). Instructions are in English; write the "
        f"question, answer, aliases and sub-questions in {LANG_NAME[lang]}.",
        f"- Country of the entities: {country}.",
        f"- {OP_RULES[path['op']]}",
    ]
    if path["op"] == "years_between":
        lines += _yb_lines(path)
    if path["op"] == "single" and variant > 0:
        lines.append(f"- This is alternative #{variant}: choose a different fact than the most obvious one "
                     f"(e.g. the {variant + 1}th most suitable fact of the passage).")
    lines += ["", "## Entities"]
    for q in path["entities"]:
        role = "HIDDEN (never name it)" if q in hidden else "named"
        lines.append(f"- {q} [{role}]: {_fmt_names(names_tbl, q, lang)}")
    lines += ["", "## Facts, in reasoning order (one page each)"]
    for i, (h, d) in enumerate(zip(path["hops"], docs), 1):
        subj = names_tbl.best(h["subject"], lang) or names_tbl.best(h["subject"], "en") or h["subject"]
        if h.get("object"):
            obj = names_tbl.best(h["object"], lang) or names_tbl.best(h["object"], "en") or h["object"]
            obj = f"{obj} ({h['object']})"
        elif h.get("value") is not None:
            obj = f"value {h['value']}"
            if h.get("unit"):
                obj += f" (unit: {h['unit']})"
            if h.get("precision"):
                obj += f" (precision: {h['precision']})"
        else:
            obj = "(choose a fact from the passage)"
        rel = h.get("relation") or "(any fact)"
        lines.append(f"Fact {i}: {subj} ({h['subject']}) — {rel} — {obj}")
        lines.append(f"  Page {i}: \"{d.get('title') or ''}\" <{d.get('url')}> (source: {d.get('source')}, "
                     f"language: {d.get('lang')})")
        lines.append(f"  Passage {i}:\n\"\"\"\n{h.get('passage') or ''}\n\"\"\"")
        if h.get("evidence"):
            lines.append(f"  (The fact was matched in this sentence of passage {i}: \"{h['evidence']}\")")
    lines += ["", "## Rules",
              GEN_RULES.format(lang_name=LANG_NAME[lang], country=country, lang_rule=LANG_RULES.get(lang, "")),
              "", "## Output",
              GEN_OUTPUT.format(lang_name=LANG_NAME[lang], n_facts=len(path["hops"]))]
    return "\n".join(lines)


# ------------------------------------------------------------------ closed book
def closed_book_prompt(question: str, compared_entities: list[str] | None = None,
                       years_between: bool = False) -> str:
    """years_between: add the calendar-year rule (unless SEA_PROMPTS_V1=1); other prompts are unchanged."""
    from .common import legacy_prompts
    extra = ""
    fmt = '{"answer": "..."}'
    if compared_entities:
        extra = ("\nThe question compares entities. Also give, for each of these entities in this order, the "
                 f"value of the compared attribute: {json.dumps(compared_entities, ensure_ascii=False)}.")
        fmt = '{"values": ["value for entity 1", "value for entity 2", ...], "answer": "..."}'
    if years_between and not legacy_prompts():
        extra += " " + YB_CLOSED_BOOK_RULE
    return (f"Answer the question from your own knowledge; no documents are available. Always give your best "
            f"guess. Give a short answer only (a name, a date, a number or a short phrase), not an "
            f"explanation.{extra}\n\nQuestion: {question}\n\nReturn JSON: {fmt}")


# ------------------------------------------------------------------ grounded
def grounded_prompt(question: str, docs: list[dict], years_between: bool = False) -> str:
    """years_between: add the calendar-year rule (unless SEA_PROMPTS_V1=1); other prompts are unchanged."""
    from .common import legacy_prompts
    parts = []
    for i, d in enumerate(docs, 1):
        parts.append(f"[Document {i}] {d.get('title') or ''} <{d.get('url')}>\n{d['text']}")
    body = "\n\n".join(parts) if parts else "(no documents)"
    yb = (" " + YB_GROUNDED_RULE) if years_between and not legacy_prompts() else ""
    return ("Answer the question using ONLY the documents below. Do not use any outside knowledge, not even "
            "well-known facts, and do not guess. Every step needed to reach the answer must be stated in the "
            "documents; if any step is missing, the answer is \"NOT_ANSWERABLE\". If the question compares "
            "entities (which is earlier/later/larger, how many years between), the documents must state the "
            "compared value of EVERY entity involved; if any one value is missing, the answer is "
            f"\"NOT_ANSWERABLE\", even if the remaining values make one answer likely.{yb}\n\n"
            f"{body}\n\nQuestion: {question}\n\n"
            "Return JSON: {\"working\": \"brief: each step of the reasoning with the number of the document that "
            "states it, or the step that no document states\", \"answer\": \"short answer, or NOT_ANSWERABLE\"}")


# ------------------------------------------------------------------ uniqueness
def uniqueness_prompt(facts: list[dict]) -> str:
    """facts: [{"n", "sub_question", "answer", "sources": [{"label", "lang", "title", "text"}]}]"""
    parts = []
    for f in facts:
        parts.append(f"### Fact {f['n']}\nSub-question: {f['sub_question']}\nAnswer from the gold page: {f['answer']}")
        for s in f["sources"]:
            parts.append(f"Source {s['label']} ({s['lang']} Wikipedia, \"{s['title']}\"):\n\"\"\"\n{s['text']}\n\"\"\"")
    return ("We check whether independent sources agree with the facts of a question. For each fact, read "
            "the listed sources (Wikipedia pages about the same entity in other languages) and report what "
            "each says about that fact.\n"
            "- stated: true only if the source explicitly answers exactly this sub-question (same subject, "
            "same attribute, same sense). Merely naming the entity, or giving a different attribute, is not "
            "stating the fact.\n"
            "- agrees: true if the stated value is the same as the answer: other languages, scripts, "
            "transliterations, spellings and formats count as the same, a Thai Buddhist-era year = Common-era "
            "year + 543, and a less precise value that is consistent (a year for a full date in that year, a "
            "province that contains the answer's town) agrees. false if the source gives a different value for "
            "the same sub-question (another year, another person or place) or a second, competing value. null "
            "if not stated.\n\n"
            + "\n\n".join(parts) +
            "\n\nReturn JSON: {\"facts\": [{\"fact\": 1, \"sources\": [{\"source\": \"A\", \"quote\": \"the words "
            "of the source that give the value, or empty\", \"value\": \"...\", \"stated\": true, \"agrees\": true}]}]}")


# ------------------------------------------------------------------ criteria
@lru_cache(maxsize=None)
def criteria_text(name: str) -> str:
    return (CRITERIA_DIR / name).read_text("utf-8")


@lru_cache(maxsize=None)
def criteria_ids(name: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(re.findall(r"\*\*([A-Z0-9]+-\d+)\b", criteria_text(name))))


HOP_FILE = {"T1": "1_hop.md", "T2": "2_hop.md", "T3": "3_hop.md"}


def criteria_prompt(item: dict, lang_file: str, tier: str) -> str:
    hop_file = HOP_FILE[tier]
    ids = list(criteria_ids(lang_file)) + list(criteria_ids(hop_file))
    return ("You are a strict reviewer of a multilingual question-answering test set. Grade the item below "
            "against both checklists. Mark each item PASS, FAIL or N/A and quote the words of the question or "
            "doc that decide it. Fail an item for a real defect that the checklist describes, not for style "
            "preferences, but be strict: only questions that clearly pass every item are kept, so when an item "
            "is doubtful, mark it FAIL. Check in particular that the answer is a short value (not a definition "
            "or a description), that the question cannot be read as asking for something else, and that no doc "
            "gives the answer on its own when several are required. If the item has a `structure_note`, it explains how this pipeline builds the "
            "question type; apply the checklist in that light.\n\n"
            f"<checklist file=\"{lang_file}\">\n{criteria_text(lang_file)}\n</checklist>\n\n"
            f"<checklist file=\"{hop_file}\">\n{criteria_text(hop_file)}\n</checklist>\n\n"
            f"<item>\n{json.dumps(item, ensure_ascii=False, indent=1)}\n</item>\n\n"
            f"Return JSON: {{\"items\": [{{\"id\": \"...\", \"quote\": \"...\", \"reason\": \"one sentence\", "
            f"\"verdict\": \"PASS|FAIL|N/A\"}}], \"verdict\": \"PASS|FAIL\"}} with one entry for each of: "
            f"{', '.join(ids)}. Decide each verdict only after writing its quote and reason.")


# ------------------------------------------------------------------ translation
def translate_prompt(src: dict, tgt: str, allowed: list[dict], country_name: str | None,
                     must_state_country: bool, feedback: str | None = None) -> str:
    """allowed: [{"qid", "role": named|hidden, "allowed": [names]}]"""
    src_lang = src["lang"]
    if tgt == "th":
        year_rule = ("Years: Thai uses the Buddhist Era (BE = CE + 543). Write years in the question and a year "
                     "answer in BE (e.g. 2477) and add the CE year (1934) as an alias.")
    else:
        year_rule = ("Years: write every year in the Common Era (CE = BE - 543; 2477 BE = 1934). Never write a "
                     "Buddhist-era year in the question, answer or aliases (the source answer is kept as an "
                     "alias automatically).")
    ent_lines = []
    for a in allowed:
        if a["role"] == "hidden":
            ent_lines.append(f"- {a['qid']} HIDDEN: must not appear in the question in any form "
                             f"(it may appear in answers of the facts).  Allowed forms in answers: "
                             f"{json.dumps(a['allowed'], ensure_ascii=False)}")
        else:
            ent_lines.append(f"- {a['qid']} named: allowed forms {json.dumps(a['allowed'], ensure_ascii=False)}")
    country_rule = (f"The source question relies on its reader assuming the country. A reader of "
                    f"{LANG_NAME[tgt]} would assume another country, so state the country in the question: "
                    f"\"{country_name}\" (or a place that fixes it)."
                    if must_state_country else
                    f"If the question does not already name the country or a place that fixes it, add the "
                    f"country (\"{country_name}\") unless a name in the question identifies one entity worldwide.")
    fb = f"\n\n## Your previous attempt was rejected\n{feedback}\nFix these problems." if feedback else ""
    item = {"question": src["question"], "answer": src["answer"], "aliases": src.get("aliases", []),
            "facts": [{"sub_question": f["sub_question"], "answer": f["answer"]} for f in src["facts"]]}
    return (f"Translate a search question, its answer and its sub-questions from {LANG_NAME[src_lang]} into "
            f"{LANG_NAME[tgt]}. The pages that answer it stay in {LANG_NAME[src_lang]}.\n\n"
            f"## Source (op `{src['op']}`, tier {src['tier']})\n{json.dumps(item, ensure_ascii=False, indent=1)}\n\n"
            f"## Entity names\nEvery entity name you write must be one of the allowed forms below, copied "
            f"exactly. They come from Wikidata and the pages; the first form in {LANG_NAME[tgt]} is preferred. "
            f"Never transliterate or translate a name yourself.\n" + "\n".join(ent_lines) +
            f"\nFor any other name in the source question (a place, a title, a person not listed), copy it exactly "
            f"as the source writes it, or use its well-established {LANG_NAME[tgt]} or English form.\n\n"
            f"## Rules\n1. Faithful: the same entities, relations, asked attribute and constraints (dates, places, "
            f"qualifiers). Drop nothing, add nothing except the country. Hidden entities stay hidden.\n"
            f"2. Country: {country_rule}\n"
            f"3. Natural {LANG_NAME[tgt]}, as a native speaker would ask it. {LANG_RULES.get(tgt, '')}\n"
            f"4. The answer is the same value, as a short {LANG_NAME[tgt]} form; an entity answer uses an "
            f"allowed form. {year_rule}\n"
            f"5. No words meaning 'now', 'current', 'latest' or 'this year'.{fb}\n\n"
            "Return JSON (keys in this order): {\"names_used\": [{\"source\": \"name as in the source question\", "
            "\"target\": \"name as you will write it\", \"qid\": \"Q.. or null\"}], \"question\": \"...\", "
            "\"answer\": \"...\", \"aliases\": [\"other forms of the same value in " + LANG_NAME[tgt] + "\"], "
            "\"facts\": [{\"sub_question\": \"...\", \"answer\": \"...\"}], \"country_stated\": true or false}")


def backtranslate_prompt(src: dict, var: dict, tgt: str) -> str:
    sl = src["lang"]
    return (f"A question was translated from {LANG_NAME[sl]} into {LANG_NAME[tgt]}. Translate the "
            f"{LANG_NAME[tgt]} question back into {LANG_NAME[sl]}, then compare your back-translation with the "
            f"original.\n\nOriginal ({sl}): {src['question']}\nOriginal answer: {src['answer']}\n"
            f"Hidden entities (must not be named): {json.dumps(src.get('hidden_names', []), ensure_ascii=False)}\n\n"
            f"Translation ({tgt}): {var['question']}\nTranslated answer: {var['answer']}\n\n"
            "The meaning is the same if both ask for the same attribute of the same entities, through the same "
            "relations and with the same constraints (dates, places, qualifiers); hidden entities stay hidden; "
            "nothing is dropped; nothing is added except the name of the country. The answers must be the same "
            "value (a Thai Buddhist-era year = Common-era year + 543).\n\n"
            "Return JSON (keys in this order): {\"back_translation\": \"...\", \"problems\": [\"each difference in "
            "meaning or answer; empty if none\"], \"same_meaning\": true or false, \"answer_equivalent\": true or false}")
