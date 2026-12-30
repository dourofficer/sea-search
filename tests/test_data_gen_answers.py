"""Unit tests of the answer matcher (src/sea_v2/answers.py) and of the years_between convention (S3/S4).

Run: PYTHONPATH=src .venv/bin/python -m pytest tests/ -q      (no API calls: the LLM is never reached)
"""
from __future__ import annotations

import pytest

from sea_search import llm
from sea_search.data_gen import answers, prompts, s3_generate, s4_filter
from sea_search.data_gen.answers import (_form_spans, answer_qids, judge_extra, match, match_all, resolve_qids,
                            scan_values)
from sea_search.data_gen.common import years_between_gold
from sea_search.data_gen.names import NameTable, norm


@pytest.fixture(autouse=True)
def no_api(monkeypatch):
    """Any real API call fails the test."""
    def boom(*a, **k):
        raise AssertionError("unexpected LLM call")
    monkeypatch.setattr(llm, "_get_client", boom)
    monkeypatch.setenv("SEA_LLM_CACHE_ONLY", "1")
    monkeypatch.delenv("SEA_PROMPTS_V1", raising=False)


# ---------------------------------------------------------------------------------------------- review.md cases
ONE_YEAR = ("1 tahun", ["1", "satu tahun", "1 tahun", "setahun"], "number", "1")


@pytest.mark.parametrize("pred,expected", [
    # ms-T3-years_between-000008: LOW answer accepted by the old matcher via the alias 'setahun' (substring)
    ("0 tahun (kurang daripada setahun, lebih kurang 8 bulan)", False),
    ("0", False),
    ("1 tahun", True),
    ("1", True),
    ("setahun", True),                  # whole prediction = an accepted form
    ("Setahun.", True),
    ("kurang daripada setahun", None),  # no digits: an alias in passing is not enough, the judge decides
    ("lebih kurang 8 bulan", False),
])
def test_review_one_year(pred, expected):
    assert match(pred, *ONE_YEAR) is expected


@pytest.mark.parametrize("pred,gold,expected", [
    ("45", "46", False), ("46 tahun", "46", True),                 # id-T3-years_between-000009
    ("11 tahun", "12", False), ("12 tahun", "12", True),           # id-T3-years_between-000012 (completed vs calendar)
    ("52 taon", "53", False), ("53 na taon", "53", True),          # fil-T3-years_between-000001
    ("56 na taon", "57", False),                                   # fil-T3-years_between-000006
    ("45 na taon", "45", True), ("45 taon", "45", True),           # fil-T3-years_between-000010
    ("9 na taon, 3 buwan, at 2 araw", "9", True),                  # fil-T3-years_between-000002: first value = 9
    ("36 ปี", "36", True), ("๓๖ ปี", "36", True),                   # th-T3-years_between-000008, Thai digits
    ("29 tahun", "29", True), ("8 tahun", "8", True), ("7 tahun", "7", True), ("4 na taon", "4", True),
    ("200 tahun", "199", False),   # the old 1% tolerance accepted this
    ("324 tahun", "325", False),   # and this
    ("325 tahun", "325", True),
    ("66 tahun", "66", True),
])
def test_review_years_between_exact(pred, gold, expected):
    assert match(pred, f"{gold} tahun", [gold], "number", gold) is expected


@pytest.mark.parametrize("pred,expected", [
    ("45 atau 46 tahun", None),        # hedge between two values: judge
    ("45-46 tahun", None),             # range
    ("46 hoặc 47 năm", None),
    ("lebih dari 46 tahun", None),     # inexact qualifier
    ("bukan 46 tahun", None),          # negated
    ("sekitar 46 tahun", True),        # the stated value is 46
    ("46 tahun (2008 - 1962)", True),  # computation after the value
    ("2008 - 1962 = 46 tahun", None),  # the gold is stated, but not first: judge
    ("46 tahun, bukan 45", True),
])
def test_number_hedges(pred, expected):
    assert match(pred, "46 tahun", ["46"], "number", "46") is expected


def test_review_area_number_exact():
    # vi-T3-chain-000011
    gold = ("166,22 km²", ["166.22 km2", "166,22 km2", "166.22 km²"], "number", "166.22")
    assert match("166.22 km2", *gold) is True
    assert match("166,22 km2", *gold) is True
    assert match("166 km2", *gold) is False      # 1% tolerance no longer applies
    assert match("166,2 km2", *gold) is False


@pytest.mark.parametrize("text,gold,expected", [
    ("1,5 juta", 1_500_000, True), ("1.500.000", 1_500_000, True), ("1,5 triệu", 1_500_000, True),
    ("580.669 người", 580_669, True), ("2,500", 2.5, True), ("2,500", 2500, True), ("12,345.67", 12345.67, True),
    ("3 libo", 3000, True), ("2 ล้าน", 2_000_000, True), ("1.501.000", 1_500_000, False),
])
def test_number_formats(text, gold, expected):
    assert match(text, str(gold), [], "number", str(gold)) is expected


def test_pilot_replay_regressions():
    # found by the replay of the pilot (outputs/sea-queries-v2/exp_fixes): answer_value without the multiplier word
    g = ("satu dalam setiap 2.5 juta kehamilan", ["1 dalam 2.5 juta", "1 in 2.5 million"], "number", "2.5")
    assert match("Satu dalam setiap 2.5 juta kehamilan", *g) is True
    assert match("1 dalam 2,5 juta", *g) is True
    assert match("1 dalam 2.5 ribu", *g) is False
    # Thai multiplier followed by Thai text
    g = ("22 ล้านครั้ง", ["22 ล้านวิว", "22,000,000 ครั้ง"], "number", "22000000")
    assert match("22 ล้านครั้ง", *g) is True and match("22,000,000", *g) is True
    assert match("21 ล้านครั้ง", *g) is False
    # a lunar date written as the page writes it: equal to the gold answer
    g = ("15-8 Ất Sửu (1925)", ["15 tháng 8 năm Ất Sửu", "15/8/1925"], "date", "1925-08-15")
    assert match("15-8 Ất Sửu (1925)", *g) is True
    assert match("15/8/1925", *g) is True
    # an alias that states another value never counts, not even by equality
    assert match("45", "46 tahun", ["45", "46"], "number", "46") is False
    # closed-book area: no 1% tolerance any more (ms-T2-bridge-000017)
    assert match("243 km²", "243.65 km2", ["243.65 km²"], "number", "243.65") is False


def test_review_thai_year_chain():
    # th-T3-chain-000006: gold BE year with CE alias
    gold = ("2489", ["พ.ศ. 2489", "1946", "6 เมษายน 2489", "6 เมษายน 1946"], "year", "1946")
    assert match("พ.ศ. 2489", *gold) is True
    assert match("2489", *gold) is True
    assert match("1946", *gold) is True
    assert match("ค.ศ. 1946", *gold) is True
    assert match("6 เมษายน 2489", *gold) is True
    assert match("2488", *gold) is False
    assert match("พ.ศ. 2490", *gold) is False


# ---------------------------------------------------------------------------------------------- BE / CE years
@pytest.mark.parametrize("pred,ce,expected", [
    ("พ.ศ. 2477", 1934, True), ("2477", 1934, True), ("ปี ๒๔๗๗", 1934, True), ("1934", 1934, True),
    ("ค.ศ. 1934", 1934, True), ("2477 (1934)", 1934, True), ("พ.ศ. 2477 หรือ ค.ศ. 1934", 1934, True),
    ("2478", 1934, False), ("1935", 1934, False),
    ("พ.ศ. 2231", 1688, True),          # marked BE below the unmarked threshold
    ("2231", 1688, True),               # unmarked >= 2100 is BE
    ("1688", 1688, True),
    ("1904 Masihi", 1904, True), ("tahun 1904 M", 1904, True), ("năm 1934", 1934, True),
    ("1945 หรือ 1946", 1946, None),     # hedge
    ("27 มิถุนายน 2475", 1932, True),   # a date answers a year question
])
def test_be_ce_years(pred, ce, expected):
    assert match(pred, str(ce), [], "year", str(ce)) is expected


# ---------------------------------------------------------------------------------------------- dates
DAY = "1975-10-01"


@pytest.mark.parametrize("pred,expected", [
    ("1 Oktober 1975", True),            # id / ms
    ("1 Oktubre 1975", True),            # fil
    ("Oktubre 1, 1975", True),           # fil, month first
    ("October 1, 1975", True),
    ("1 tháng 10 năm 1975", True),       # vi
    ("ngày 1 tháng 10 năm 1975", True),
    ("1/10/1975", True), ("10/1/1975", True), ("01.10.1975", True),   # d/m/y, m/d/y
    ("1975-10-01", True),
    ("1 ตุลาคม 2518", True), ("1 ต.ค. 2518", True), ("1 ตุลาคม พ.ศ. 2518", True),   # th (BE)
    ("2 Oktober 1975", False), ("1 November 1975", False), ("1 Oktober 1976", False),
    ("Oktober 1975", False),             # month precision for a day gold
    ("1975", False),                     # a bare year for a full date
    ("1 Oktober 1975 atau 2 Oktober 1975", None),
])
def test_dates_day_precision(pred, expected):
    assert match(pred, "1 Oktober 1975", [], "date", DAY) is expected


@pytest.mark.parametrize("pred,expected", [
    ("Jun 1934", True), ("Juni 1934", True), ("Hunyo 1934", True), ("tháng 6 năm 1934", True),
    ("มิถุนายน 2477", True), ("27 Jun 1934", True), ("Julai 1934", False), ("1934", False),
])
def test_dates_month_precision(pred, expected):
    assert match(pred, "Jun 1934", [], "date", "1934-06") is expected


def test_date_gold_without_answer_value():
    # gold read from the answer/aliases when answer_value is missing
    assert match("6 April 1946", "6 เมษายน 2489", ["6 April 1946"], "date", None) is True
    assert match("7 April 1946", "6 เมษายน 2489", ["6 April 1946"], "date", None) is False


def test_scan_values_positions():
    _, toks = scan_values("lahir 1 Oktober 1975, 46 tahun")
    assert [t["kind"] for t in toks] == ["date", "num"]
    assert toks[0]["dates"] == {(1975, 10, 1)} and toks[1]["nums"] == {46.0}


# ---------------------------------------------------------------------------------------------- aliases, 5 languages
@pytest.mark.parametrize("pred,answer,aliases,expected", [
    # id
    ("Bandung, Indonesia", "Bandung", [], True),
    ("Kota Bandung", "Bandung", [], None),          # admin word: city vs regency is for the judge
    ("Bandungan", "Bandung", [], None),             # no token boundary
    ("Jabodetabek", "Jabodetabek", ["Greater Jakarta"], True),     # id-T3-chain-000013
    ("Jawa Barat", "Jawa", [], None),
    # ms
    ("Kuala Lumpur, Malaysia", "Kuala Lumpur", [], True),
    ("Putrajaya (bukan Kuala Lumpur)", "Kuala Lumpur", [], None),  # a different value, gold only in passing
    ("Stadium Nasional Hassanal Bolkiah", "Stadium Nasional Hassanal Bolkiah", ["SNHB"], True),
    ("Tun Dr. Mahathir Mohamad", "Mahathir Mohamad", [], True),     # honorifics
    # vi
    ("ha noi", "Hà Nội", [], True),                 # diacritics-insensitive
    ("Hà Nội, Việt Nam", "Hà Nội", [], True),
    ("Thành phố Hà Nội", "Hà Nội", [], None),
    ("Thừa Thiên Huế", "Huế", [], None),
    ("Tập đoàn Bưu chính Viễn thông Việt Nam", "Tập đoàn FPT", ["FPT"], None),   # vi-T3-temporal-000010
    # fil
    ("Sa Lungsod Quezon", "Lungsod Quezon", ["Quezon City"], True),             # fil-T2-bridge-000022
    ("Lungsod Quezon (Quezon City)", "Lungsod Quezon", ["Quezon City"], True),
    ("Lungsod Quezon, Kalakhang Maynila", "Lungsod Quezon", ["Quezon City"], None),
    ("Lungsod Quezon", "Quezon", [], None),          # city vs province
    ("Timog Leyte", "Katimugang Leyte", ["Southern Leyte"], None),               # fil-T3-chain-000001: judge/QID
    # th
    ("เชียงใหม่", "เชียงใหม่", [], True),
    ("มหาวิทยาลัยเชียงใหม่", "เชียงใหม่", [], None),  # Chiang Mai University is not Chiang Mai
    ("กรุงเทพมหานคร", "กรุงเทพ", [], None),
    ("ลำปางหลวง", "ลำปาง", [], None),
    ("คือ เชียงใหม่", "เชียงใหม่", [], True),
    ("พระบาทสมเด็จพระจอมเกล้าเจ้าอยู่หัว", "พระบาทสมเด็จพระจอมเกล้าเจ้าอยู่หัว", ["รัชกาลที่ 4"], True),
    ("พระบาทสมเด็จพระจุลจอมเกล้าเจ้าอยู่หัว", "พระบาทสมเด็จพระจอมเกล้าเจ้าอยู่หัว", ["พระจอมเกล้าเจ้าอยู่หัว"], None),
])
def test_aliases_five_languages(pred, answer, aliases, expected):
    assert match(pred, answer, aliases, "place", None) is expected


def test_review_thai_long_answer_is_judged():
    # th-T2-bridge-000006 (LOW): names the intermediate king as well; the rule no longer decides
    pred = ("มหาวิทยาลัยคือจุฬาลงกรณ์มหาวิทยาลัย พระราชทานนามเป็นพระบรมราชานุสรณ์แด่พระบาทสมเด็จพระจุลจอมเกล้า"
            "เจ้าอยู่หัว (รัชกาลที่ 5) และพระราชบิดาคือ พระบาทสมเด็จพระจอมเกล้าเจ้าอยู่หัว (รัชกาลที่ 4)")
    assert match(pred, "พระบาทสมเด็จพระจอมเกล้าเจ้าอยู่หัว",
                 ["พระจอมเกล้าเจ้าอยู่หัว", "รัชกาลที่ 4", "Mongkut", "King Mongkut", "Rama IV"], "person") is None


def test_thai_cluster_boundaries():
    assert _form_spans(norm("เกาะสมุย"), "เก") == []     # would end before a following vowel (า)
    assert _form_spans(norm("พระเจ้า"), "จ") == []        # would start after a leading vowel (เ)
    assert _form_spans(norm("รัชกาลที่ 40"), "รัชกาลที่ 4") == []   # digit boundary
    assert _form_spans(norm("จังหวัดเชียงใหม่"), "เชียงใหม่") == [(7, 16)]


def test_refusals():
    for p in ["NOT_ANSWERABLE", "", "  ", "tidak diketahui", "ไม่ทราบ", "hindi alam", "không rõ"]:
        assert match(p, "Jakarta", [], "place") is False


# ---------------------------------------------------------------------------------------------- name table (QID)
LEYTE = {"qid": "Q13884", "names": {
    "th": ["จังหวัดตีโมกเลเต", "ตีโมกเลเต"], "id": ["Leite Selatan", "Leyte Selatan", "Leiti Selatan"],
    "vi": ["Nam Leyte"], "ms": ["Leyte Selatan"],
    "fil": ["Katimugang Leyte", "Lalawigan ng Katimugang Leyte", "Probinsiya ng Katimugang Leyte",
            "Probinsya ng Katimugang Leyte"],
    "en": ["Southern Leyte", "Province of Southern Leyte"], "zh": ["南萊特省", "南莱特省"]}, "native": []}
MAASIN = {"qid": "Q1025387", "names": {"fil": ["Maasin", "Lungsod Maasin"], "en": ["Maasin", "Maasin City"]},
          "native": []}
CHAIN = {"op": "chain", "answer": "Katimugang Leyte", "answer_type": "place",
         "aliases": ["Southern Leyte", "Lalawigan ng Katimugang Leyte"],
         "facts": [{"subject": "Q1", "object": "Q2"}, {"subject": "Q2", "object": "Q1025387"},
                   {"subject": "Q1025387", "object": "Q13884"}]}


@pytest.fixture
def table():
    return NameTable.from_rows([LEYTE, MAASIN])


def test_resolve_qids(table):
    assert resolve_qids("Leyte Selatan", table) == {"Q13884"}
    assert resolve_qids("sa Nam Leyte", table) == {"Q13884"}      # filler at the edge
    assert resolve_qids("Timog Leyte", table) == set()            # not a stored name
    assert answer_qids(CHAIN, table) == ["Q13884"]
    assert answer_qids({**CHAIN, "answer_type": "number"}, table) == []


def test_qid_accepts_without_judge(table):
    ok, info = match_all("Q?", ["Nam Leyte", "Leyte Selatan", "Maasin"], CHAIN["answer"], CHAIN["aliases"],
                         "place", None, use_judge=False, names=table, gold_qids=answer_qids(CHAIN, table))
    assert ok == [True, True, False] and info["qid"] == 2 and info["judged"] == 0


def test_judge_gets_known_names(table, monkeypatch):
    seen = {}

    def fake_judge(question, answer, aliases, preds, extra="", model=None, tag="judge"):
        seen["extra"] = extra
        seen["prompt"] = answers.JUDGE_PROMPT.format(question=question, answer=answer, aliases=list(aliases),
                                                     extra=extra, cands="1. x")
        return [True] * len(preds), "fake"
    monkeypatch.setattr(answers, "judge", fake_judge)
    ok, info = match_all("Q?", ["Timog Leyte"], CHAIN["answer"], CHAIN["aliases"], "place", None,
                         names=table, gold_qids=["Q13884"])
    assert ok == [True] and info["judged"] == 1
    assert "Leyte Selatan" in seen["extra"] and "Nam Leyte" in seen["extra"] and "not a complete list" in seen["extra"]
    # names already among the aliases are not repeated
    assert '"Southern Leyte"' not in seen["extra"] and '"Province of Southern Leyte"' in seen["extra"]
    assert seen["extra"] in seen["prompt"]


def test_judge_prompt_unchanged_for_typed_answers():
    assert judge_extra("46 tahun", ["46"], "number") == ""
    assert judge_extra("2489", [], "year") == ""
    assert "not a complete list" in judge_extra("Jakarta", [], "place")


# ---------------------------------------------------------------------------------------------- years_between gold
def _hops(v1, v2, p1="day", p2="day"):
    return [{"subject": "A", "object": "B", "value": None},
            {"subject": "B", "value": v1, "precision": p1}, {"subject": "C", "value": v2, "precision": p2}]


@pytest.mark.parametrize("v1,v2,p1,p2,expected", [
    ("2008-02-06", "1962-09-06", "day", "day", 46),
    ("1975-10-01", "1987-08-11", "day", "day", 12),    # calendar years, not completed years (11)
    ("1999-03-07", "1998-07-11", "day", "day", 1),     # 8 months apart, different years
    ("1995", "1987-04-09", "year", "day", 8),
    ("1998-07-11", "1998-12-01", "day", "day", None),  # same year: op unusable
    ("1890", "1950", "decade", "year", None),          # no year precision
    (None, "1950", None, "year", None),
])
def test_years_between_gold(v1, v2, p1, p2, expected):
    assert years_between_gold(_hops(v1, v2, p1, p2)) == expected


def _yb_cand(answer, answer_value, v1="1975-10-01", v2="1987-08-11"):
    facts = [{"subject": "A", "object": "B", "value": None, "answer": "x"},
             {"subject": "B", "value": v1, "answer": v1}, {"subject": "C", "value": v2, "answer": v2}]
    return {"op": "years_between", "facts": facts, "answer": answer, "answer_value": answer_value,
            "answer_type": "number", "aliases": []}


def test_step1_years_between_check():
    assert s4_filter.answer_consistency(_yb_cand("12 tahun", "12"), None) == []
    assert s4_filter.answer_consistency(_yb_cand("๑๒ ปี", "12"), None) == []
    r = s4_filter.answer_consistency(_yb_cand("11 tahun", "12"), None)
    assert len(r) == 1 and r[0].startswith("years_between_wrong(expected 12, answer")
    r = s4_filter.answer_consistency(_yb_cand("12 tahun", "11"), None)
    assert len(r) == 1 and "answer_value" in r[0]
    assert s4_filter.answer_consistency(_yb_cand("0 tahun", "0", "1998-07-11", "1998-12-01"), None) == \
        ["years_between_dates"]


def test_s3_sets_gold_in_code(monkeypatch):
    path = {"path_id": "id-T3-years_between-000099", "lang": "id", "tier": "T3", "op": "years_between",
            "country": "ID", "entities": ["A", "B", "C"], "hidden": ["B"],
            "hops": [{**h, "doc_id": f"d{i}", "relation": "r", "passage": "p"}
                     for i, h in enumerate(_hops("1975-10-01", "1987-08-11"))]}
    calls = []

    def fake_chat(model, messages, **kw):
        calls.append(messages[0]["content"])
        return {"model_returned": "fake", "parsed": {
            "question": "Berapa tahun selisih antara tahun kelahiran X dan tahun kelahiran Y?", "answer": "11 tahun",
            "answer_type": "other", "answer_value": "11", "aliases": ["11", "12", "12 tahun", "dua belas tahun"],
            "facts": [{"sub_question": "s", "answer": "a", "quote": "q"}] * 3, "hidden_names": [],
            "assumes_country": False}}
    monkeypatch.setattr(llm, "chat", fake_chat)
    names = NameTable.from_rows([])
    c = s3_generate.generate_one((path, 0), {}, names)
    assert c["answer_value"] == "12" and c["answer_type"] == "number"
    assert c["gen"]["generated"] == {"answer_type": "other", "answer_value": "11"}
    assert c["aliases"] == ["12", "12 tahun", "dua belas tahun"]     # '11' dropped
    assert "Expected answer: 12" in calls[0] and "CALENDAR YEARS" in calls[0] and "tahun kelahiran" in calls[0]
    # the generator's answer text still says 11: step 1 rejects it
    assert s4_filter.answer_consistency(c, None)[0].startswith("years_between_wrong")
    # same-year path: skipped without a generator call
    same = {**path, "hops": [{**h, "doc_id": "d"} for h in _hops("1998-07-11", "1998-12-01")]}
    r = s3_generate.generate_one((same, 0), {}, names)
    assert r["skip_reason"].startswith("years_between_dates") and len(calls) == 1


# ---------------------------------------------------------------------------------------------- prompts, max_tokens
def test_yb_rule_only_for_years_between(monkeypatch):
    docs = [{"title": "t", "url": "u", "text": "x"}]
    base = prompts.grounded_prompt("Q", docs)
    yb = prompts.grounded_prompt("Q", docs, years_between=True)
    assert prompts.YB_GROUNDED_RULE in yb and prompts.YB_GROUNDED_RULE not in base
    assert prompts.YB_CLOSED_BOOK_RULE in prompts.closed_book_prompt("Q", None, years_between=True)
    assert prompts.closed_book_prompt("Q") == prompts.closed_book_prompt("Q", None, years_between=False)
    monkeypatch.setenv("SEA_PROMPTS_V1", "1")   # replays of the pilot: the old prompts exactly
    assert prompts.grounded_prompt("Q", docs, years_between=True) == base
    assert prompts.closed_book_prompt("Q", None, years_between=True) == prompts.closed_book_prompt("Q")


def test_grounded_max_tokens(monkeypatch):
    seen = []

    def fake_chat(model, messages, **kw):
        seen.append((kw["max_tokens"], llm.reasoning_mode(kw["reasoning"])))
        return {"model_returned": "fake", "parsed": {"answer": "x"}}
    monkeypatch.setattr(llm, "chat", fake_chat)
    c = {"question": "Q", "op": "bridge"}
    docs = [{"title": "t", "url": "u", "text": "x"}]
    s4_filter.grounded_answer(c, docs, "s4.grounded", reasoning="off")
    s4_filter.grounded_answer(c, docs, "s4.grounded", reasoning="low")
    s4_filter.grounded_answer(c, docs, "s4.loo", reasoning=None)            # config: loo off
    s4_filter.grounded_answer(c, docs, "s4.grounded", reasoning=None)       # config: grounded.bridge low
    assert seen == [(3072, "off"), (6144, "low"), (3072, "off"), (6144, "low")]
