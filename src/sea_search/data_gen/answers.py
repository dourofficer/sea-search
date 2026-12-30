"""Answer normalisation and matching (dates, numbers, Thai Buddhist-era years, aliases) plus an
LLM judge for the cases string matching cannot settle.

match(pred, answer, aliases, answer_type, answer_value) -> True | False | None (None = undecided)

Rules of `match` (2026-11-25, after outputs/sea-queries-v2/exp_reasoning/review.md):
- Typed answers (answer_type date | year | number, or a parseable answer_value) are decided on the value the
  prediction states FIRST, compared exactly: numbers on the normalised value (no tolerance; "1.500" may be
  1500 or 1.5), dates at the gold precision (a year suffices for `year` answers), years with Thai Buddhist-era
  conversion (marked พ.ศ./B.E. or unmarked >= 2100 -> CE = BE - 543). The gold value stated later only, a hedge
  ("45 atau 46"), a range or an inexact qualifier ("lebih dari 46") leave the case to the judge. Aliases of a
  typed answer count only when the whole prediction equals one ("setahun"), never as a substring, so
  "0 tahun (kurang daripada setahun)" does not pass for "1 tahun".
- Entity answers: equal to the answer or an alias (normalised), or containing one on token boundaries (Latin:
  word boundaries; Thai: Thai character-cluster boundaries) with nothing substantive left over (fillers such as
  prepositions, honorifics and the region's country names may remain). Anything else is undecided.
- match_all adds the name table: an undecided prediction that names the gold QID (`resolve_qids`) is accepted
  without a judge call; the judge prompt of an entity answer lists the gold's known names.
"""
from __future__ import annotations

import re
import threading
import unicodedata

from .names import norm

THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

MONTHS = {}
_month_lists = [
    # en
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"],
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
    # id
    ["januari", "februari", "maret", "april", "mei", "juni", "juli", "agustus", "september", "oktober",
     "november", "desember"],
    # ms
    ["januari", "februari", "mac", "april", "mei", "jun", "julai", "ogos", "september", "oktober",
     "november", "disember"],
    # fil
    ["enero", "pebrero", "marso", "abril", "mayo", "hunyo", "hulyo", "agosto", "setyembre", "oktubre",
     "nobyembre", "disyembre"],
    ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiyembre", "octubre",
     "noviyembre", "diciembre"],
    # th
    ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน",
     "ตุลาคม", "พฤศจิกายน", "ธันวาคม"],
    ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."],
]
for _lst in _month_lists:
    for _i, _m in enumerate(_lst):
        MONTHS.setdefault(_m, _i + 1)
MONTHS.update({"setiyembre": 9, "septyembre": 9, "sept": 9, "agos": 8, "peb": 2})
_MONTH_RE = "|".join(sorted((re.escape(m) for m in MONTHS), key=len, reverse=True))

_REFUSAL = re.compile(
    r"not[_ ]answerable|not[_ ]stated|cannot be determined|unknown|i don'?t know|no answer|"
    r"tidak (?:tahu|diketahui)|tak diketahui|không (?:biết|rõ|có thông tin)|ไม่ทราบ|ไม่มีข้อมูล|hindi alam",
    re.IGNORECASE)

_MULT = {"juta": 1e6, "million": 1e6, "triệu": 1e6, "ล้าน": 1e6, "milyon": 1e6, "milion": 1e6,
         "ribu": 1e3, "thousand": 1e3, "nghìn": 1e3, "ngàn": 1e3, "พัน": 1e3, "libo": 1e3,
         "miliar": 1e9, "billion": 1e9, "bilion": 1e9, "tỷ": 1e9, "bilyon": 1e9, "พันล้าน": 1e9}


def _be(y: int) -> int:
    """Buddhist-era years (>= 2300) are converted to the Common Era."""
    return y - 543 if y >= 2300 else y


def parse_values(text: str) -> dict:
    """Dates, years and numbers mentioned in `text` (years in CE)."""
    t = unicodedata.normalize("NFC", text or "").translate(THAI_DIGITS)
    low = t.lower()
    dates = set()
    # ISO
    for m in re.finditer(r"\b(\d{3,4})-(\d{1,2})(?:-(\d{1,2}))?\b", low):
        y, mo, d = int(m.group(1)), int(m.group(2)), m.group(3)
        if 1 <= mo <= 12:
            dates.add((_be(y), mo, int(d) if d else None))
    # d month y  (also Thai "27 มิถุนายน พ.ศ. 2477")
    for m in re.finditer(r"(\d{1,2})\s*(?:de\s+)?(" + _MONTH_RE + r")\s*,?\s*(?:(?:พ\.ศ\.|ค\.ศ\.|năm|tahun|taong)\s*)?(\d{3,4})",
                         low):
        dates.add((_be(int(m.group(3))), MONTHS[m.group(2)], int(m.group(1))))
    # month d, y
    for m in re.finditer(r"(" + _MONTH_RE + r")\s+(\d{1,2}),?\s+(\d{3,4})", low):
        dates.add((_be(int(m.group(3))), MONTHS[m.group(1)], int(m.group(2))))
    # month y
    for m in re.finditer(r"(?<!\d\s)(?<!\d)(" + _MONTH_RE + r")\s*,?\s*(?:(?:พ\.ศ\.|ค\.ศ\.|năm|tahun)\s*)?(\d{4})", low):
        dates.add((_be(int(m.group(2))), MONTHS[m.group(1)], None))
    # Vietnamese: ngày 27 tháng 6 năm 1934 / tháng 6 năm 1934 / 27/6/1934
    for m in re.finditer(r"(?:(?:ngày\s*)?(\d{1,2})\s*)?tháng\s*(\d{1,2})\s*(?:năm|,)?\s*(\d{3,4})", low):
        mo = int(m.group(2))
        if 1 <= mo <= 12:
            dates.add((_be(int(m.group(3))), mo, int(m.group(1)) if m.group(1) else None))
    for m in re.finditer(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b", low):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            dates.add((_be(y), mo, d))
    years = set()
    for m in re.finditer(r"(?<![\d.,])(\d{3,4})(?![\d.,]\d)", low):
        y = int(m.group(1))
        if 500 <= y <= 2700:
            years.add(_be(y))
    for (y, _, _) in dates:
        years.add(y)
    numbers = set()
    for m in re.finditer(r"(?<![\d])(\d{1,3}(?:[.,\s]\d{3})+|\d+)(?:([.,])(\d+))?(?!\d)\s*(" +
                         "|".join(sorted(map(re.escape, _MULT), key=len, reverse=True)) + r")?", low):
        whole, sep, frac, mult = m.group(1), m.group(2), m.group(3), m.group(4)
        try:
            if re.fullmatch(r"\d{1,3}(?:[.,\s]\d{3})+", whole):
                v = float(re.sub(r"[.,\s]", "", whole))
            else:
                v = float(whole)
            if frac is not None:
                v = float(f"{int(v)}.{frac}")
            if mult:
                v *= _MULT[mult]
            numbers.add(v)
        except ValueError:
            pass
    return {"dates": dates, "years": years, "numbers": numbers}


def parse_gold_value(value) -> dict | None:
    """answer_value ('1934', '1934-06', '1934-06-27', '15', '1.5') -> typed gold value."""
    if value is None:
        return None
    s = str(value).strip().translate(THAI_DIGITS)
    m = re.fullmatch(r"(-?\d{3,4})(?:-(\d{2}))?(?:-(\d{2}))?", s)
    if m and (m.group(2) or len(m.group(1)) == 4):
        y = _be(int(m.group(1)))
        return {"kind": "date", "y": y, "m": int(m.group(2)) if m.group(2) else None,
                "d": int(m.group(3)) if m.group(3) else None, "num": float(m.group(1))}
    try:
        return {"kind": "number", "num": float(s.replace(",", ""))}
    except ValueError:
        return None


def is_refusal(pred: str) -> bool:
    return not (pred or "").strip() or bool(_REFUSAL.search(pred or ""))


def _contains(hay_norm: str, needle: str) -> bool:
    """Substring test used by the step-1 checks (value_in_text, compare_values_ok); the matcher uses
    _form_spans, which also respects Thai cluster boundaries."""
    n = norm(needle)
    if not n:
        return False
    if re.search(r"[฀-๿぀-鿿]", n):
        return n in hay_norm
    return re.search(r"(?<![^\W_])" + re.escape(n) + r"(?![^\W_])", hay_norm) is not None


# ------------------------------------------------------------------ positioned values (matcher)
_THAI_RE = re.compile(r"[฀-๿]")
_CJK_RE = re.compile(r"[぀-ヿ㐀-鿿豈-﫿]")
_LATIN_MONTHS = sorted((m for m in MONTHS if not _THAI_RE.search(m)), key=len, reverse=True)
_THAI_MONTHS = sorted((m for m in MONTHS if _THAI_RE.search(m)), key=len, reverse=True)
_MON = (r"(?:(?<![^\W\d_])(?:" + "|".join(map(re.escape, _LATIN_MONTHS)) + r")(?![^\W\d_])\.?|"
        + "|".join(map(re.escape, _THAI_MONTHS)) + ")")
_ERA_IN = r"(?:(?:พ\.\s?ศ\.?|ค\.\s?ศ\.?|b\.\s?e\.|c\.\s?e\.|a\.\s?d\.|năm|tahun|taong)\s*)?"
_ISO_RE = re.compile(r"(?<![\d/.])(\d{3,4})-(\d{1,2})(?:-(\d{1,2}))?(?![\d/])")
_DMY_RE = re.compile(r"(?<![\d.,])(\d{1,2})\s*(?:de\s+|ng\s+)?(" + _MON + r")\s*,?\s*" + _ERA_IN + r"(\d{3,4})(?!\d)")
_MDY_RE = re.compile(r"(" + _MON + r")\s+(\d{1,2}),?\s+" + _ERA_IN + r"(\d{3,4})(?!\d)")
_VI_RE = re.compile(r"(?:(?:ngày\s*)?(\d{1,2})\s*)?tháng\s*(\d{1,2})\s*(?:năm|,|/)?\s*(\d{3,4})(?!\d)")
_NUMDATE_RE = re.compile(r"(?<![\d/.])(\d{1,2})[/.](\d{1,2})[/.](\d{4})(?![\d/.])")
_MY_RE = re.compile(r"(" + _MON + r")\s*,?\s*" + _ERA_IN + r"(\d{4})(?!\d)")
_MULT_RE = ("(?:" + "|".join(sorted((re.escape(m) for m in _MULT if not _THAI_RE.search(m)), key=len, reverse=True))
            + r")(?![^\W\d_])|" + "|".join(sorted((re.escape(m) for m in _MULT if _THAI_RE.search(m)), key=len,
                                                 reverse=True)))
_NUM_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:([.,  ])\d{3})(?:\2\d{3})*|\d+)(?:([.,])(\d+))?(?!\d)"
                     r"(?:\s*(" + _MULT_RE + r"))?")
_BE_BEFORE = re.compile(r"(?:พ\.\s?ศ\.?|b\.\s?e\.?|(?<![^\W\d_])be)\s*$")
_BE_AFTER = re.compile(r"^\s*(?:พ\.\s?ศ\.?|b\.\s?e\.?|be(?![^\W\d_])|buddhist)")
_CE_BEFORE = re.compile(r"(?:ค\.\s?ศ\.?|c\.\s?e\.?|a\.\s?d\.?|(?<![^\W\d_])(?:ce|ad|masihi|masehi))\s*$")
_CE_AFTER = re.compile(r"^\s*(?:ค\.\s?ศ\.?|c\.\s?e\.?|a\.\s?d\.?|(?:ce|ad|masihi|masehi|m)(?![^\W\d_]))")
BE_UNMARKED_FROM = 2100   # an unmarked year >= 2100 is Buddhist-era (BE 2100 = CE 1557; no CE year that late occurs)
# words that make the first stated value inexact or negated ("lebih dari 46 tahun", "bukan 46"): undecided
_INEXACT = re.compile(
    r"(?:lebih (?:dari|daripada)|kurang (?:dari|daripada)|more than|less than|over|under|at least|at most|"
    r"nearly|almost|not|hampir|bukan|tidak|hơn|dưới|gần|trên|không phải|không đến|higit sa|mahigit|halos|"
    r"kulang sa|hindi|lampas|เกือบ|มากกว่า|น้อยกว่า|กว่า|ไม่ใช่|ไม่ถึง)\s*$")
# connectors that make two different values a hedge or a range ("45 atau 46", "45-46", "1945 หรือ 1946")
_ALT = re.compile(r"^[\s(,]*(?:-|–|—|~|/|(?<![^\W\d_])(?:atau|or|hoặc|hay|o|hingga|sampai|sehingga|to|until|"
                  r"đến|tới|hanggang|dan|and|at|và)(?![^\W\d_])|หรือ|ถึง|และ)")


def _ce_year(y: int, low: str, start: int, end: int) -> int:
    """CE year of a year written at low[start:end]: an era marker before or after decides, else >= 2100 is BE."""
    before, after = low[max(0, start - 14):start], low[end:end + 12]
    if _BE_BEFORE.search(before) or _BE_AFTER.search(after):
        return y - 543
    if _CE_BEFORE.search(before) or _CE_AFTER.search(after):
        return y
    return y - 543 if y >= BE_UNMARKED_FROM else y


def _num_values(whole: str, sep: str | None, fsep: str | None, frac: str | None, mult: str | None) -> set[float]:
    vals = set()
    if sep:  # digit groups: "1.500.000", "2,500" (one group of 3 after a '.'/',' may also be a decimal)
        groups = re.split(r"[.,  ]", whole)
        vals.add(float("".join(groups)))
        if len(groups) == 2 and sep in ".," and frac is None:
            vals.add(float(f"{groups[0]}.{groups[1]}"))
        if frac is not None:  # "12,345.67"
            vals = {float("".join(groups) + "." + frac)}
    else:
        vals.add(float(f"{whole}.{frac}") if frac is not None else float(whole))
    if mult:
        vals = {v * _MULT[mult] for v in vals}
    return vals


def scan_values(text: str) -> tuple[str, list[dict]]:
    """Dates and numbers stated in `text`, in order of position. Returns (lowercased text, tokens); a token is
    {"start", "end", "kind": "date" | "num", "dates": {(y, m, d)} (CE), "nums": {float}, "year": CE year or None}.
    Numeric dates d/m/y are read both ways when ambiguous (Filipino pages also write m/d/y)."""
    low = unicodedata.normalize("NFC", text or "").translate(THAI_DIGITS).lower()
    found = []   # (start, end, {(y, m, d)})

    def ok(mo, d=None):
        return 1 <= mo <= 12 and (d is None or 1 <= d <= 31)

    for m in _ISO_RE.finditer(low):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else None
        if ok(mo, d) and len(m.group(1)) == 4:
            found.append((m.start(), m.end(), {(_ce_year(y, low, m.start(1), m.end(1)), mo, d)}))
    for m in _DMY_RE.finditer(low):
        mo, d = MONTHS[m.group(2).rstrip(".") if m.group(2).rstrip(".") in MONTHS else m.group(2)], int(m.group(1))
        if ok(mo, d):
            found.append((m.start(), m.end(), {(_ce_year(int(m.group(3)), low, m.start(3), m.end(3)), mo, d)}))
    for m in _MDY_RE.finditer(low):
        mo, d = MONTHS[m.group(1).rstrip(".") if m.group(1).rstrip(".") in MONTHS else m.group(1)], int(m.group(2))
        if ok(mo, d):
            found.append((m.start(), m.end(), {(_ce_year(int(m.group(3)), low, m.start(3), m.end(3)), mo, d)}))
    for m in _VI_RE.finditer(low):
        mo, d = int(m.group(2)), int(m.group(1)) if m.group(1) else None
        if ok(mo, d):
            found.append((m.start(), m.end(), {(_ce_year(int(m.group(3)), low, m.start(3), m.end(3)), mo, d)}))
    for m in _NUMDATE_RE.finditer(low):
        a, b, y = int(m.group(1)), int(m.group(2)), _ce_year(int(m.group(3)), low, m.start(3), m.end(3))
        vals = {(y, b, a)} if ok(b, a) else set()
        if ok(a, b):
            vals.add((y, a, b))
        if vals:
            found.append((m.start(), m.end(), vals))
    for m in _MY_RE.finditer(low):
        mo = MONTHS[m.group(1).rstrip(".") if m.group(1).rstrip(".") in MONTHS else m.group(1)]
        found.append((m.start(), m.end(), {(_ce_year(int(m.group(2)), low, m.start(2), m.end(2)), mo, None)}))
    # overlapping matches: keep the longest (the full date over its month-year tail)
    found.sort(key=lambda x: (-(x[1] - x[0]), x[0]))
    dates = []
    for s, e, v in found:
        if all(e <= s2 or s >= e2 for s2, e2, _ in dates):
            dates.append((s, e, v))
    toks = [{"start": s, "end": e, "kind": "date", "dates": v, "nums": set(), "year": None} for s, e, v in dates]
    for m in _NUM_RE.finditer(low):
        if any(m.start() < e and m.end() > s for s, e, _ in dates):
            continue
        whole, sep, fsep, frac, mult = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        try:
            vals = _num_values(whole, sep, fsep, frac, mult)
        except ValueError:
            continue
        year = None
        if not sep and frac is None and not mult and 3 <= len(whole) <= 4 and 500 <= int(whole) <= 2700:
            year = _ce_year(int(whole), low, m.start(1), m.end(1))
        toks.append({"start": m.start(), "end": m.end(), "kind": "num", "dates": set(), "nums": vals, "year": year})
    toks.sort(key=lambda t: t["start"])
    return low, toks


def _num_eq(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def _first_value_decides(low: str, cands: list[dict], same) -> bool | None:
    """The first stated value decides. True if it equals gold and is not qualified as inexact/negated and not
    hedged with a different value; False if no stated value equals gold; None (judge) otherwise."""
    if not cands:
        return None
    first = cands[0]
    if same(first):
        if _INEXACT.search(low[max(0, first["start"] - 25):first["start"]]):
            return None
        # a hedge or range: the next value differs and is joined to the stated one ("45 atau 46", "45-46");
        # values after that (a computation such as "46 tahun (2008 - 1962)") do not matter
        if len(cands) > 1:
            nxt = cands[1]
            if not same(nxt) and nxt["start"] - first["end"] <= 16 and _ALT.search(low[first["end"]:nxt["start"]]):
                return None
        return True
    if any(same(o) for o in cands[1:]):
        return None   # the gold value is mentioned, but not as the stated answer
    return False


def _typed_match(pred: str, gold: dict, answer_type: str | None, answer: str | None = None) -> bool | None:
    """Exact typed comparison on the first stated value (see the module docstring). Dates agree at the gold
    precision (day/month/year as far as the gold gives them), except for `year` answers, where the year
    suffices; numbers on the normalised value. A number may also equal the value the gold `answer` text states
    first: answer_value carries no multiplier word ('2.5' for 'satu dalam 2.5 juta')."""
    low, toks = scan_values(pred)
    if gold["kind"] == "date" and answer_type != "number":
        gy, gm, gd = gold["y"], gold["m"], gold["d"]
        if answer_type == "year" or gm is None:
            cands = [t for t in toks if t["kind"] == "date" or t["year"] is not None]
            return _first_value_decides(low, cands, lambda t: gy in ({y for (y, _, _) in t["dates"]} or {t["year"]}))
        cands = [t for t in toks if t["kind"] == "date"]
        if not cands:
            return False if any(t["year"] is not None for t in toks) else None  # a bare year where a date was asked
        return _first_value_decides(low, cands, lambda t: any(
            y == gy and m == gm and (gd is None or d == gd) for (y, m, d) in t["dates"]))
    gs = {gold["num"]} if gold.get("num") is not None else set()
    if answer:
        first = next((t for t in scan_values(answer)[1] if t["kind"] == "num"), None)
        if first and len(first["nums"]) == 1:
            gs |= first["nums"]
    cands = [t for t in toks if t["kind"] == "num"]
    return _first_value_decides(low, cands, lambda t: any(_num_eq(v, g) for v in t["nums"] for g in gs))


def _gold_from_forms(golds: list[str], answer_type: str | None) -> dict | None:
    """Typed gold value read from the answer/aliases when answer_value is missing."""
    for g in golds:
        _, toks = scan_values(g)
        ds = [t for t in toks if t["kind"] == "date"]
        if ds and answer_type in ("date", "year"):
            y, m, d = sorted(ds[0]["dates"], key=lambda x: (x[1] is None, x[2] is None))[0]
            return {"kind": "date", "y": y, "m": None if answer_type == "year" else m,
                    "d": None if answer_type == "year" else d, "num": y}
        ys = [t for t in toks if t["year"] is not None]
        if answer_type in ("year", "date") and ys:
            return {"kind": "date", "y": ys[0]["year"], "m": None, "d": None, "num": None}
        ns = [t for t in toks if t["kind"] == "num"]
        if answer_type == "number" and ns and len(ns[0]["nums"]) == 1:
            return {"kind": "number", "num": next(iter(ns[0]["nums"]))}
    return None


# fillers that may surround an entity name without changing it (normalised with names.norm at import):
# prepositions/copulas/articles, honorifics, the region's country names. Administrative words (kota, lungsod,
# tỉnh, จังหวัด, ...) are NOT fillers: "Lungsod Quezon" is not "Quezon" province.
_FILLER_RAW = [
    # en
    "the", "a", "an", "of", "in", "at", "is", "was", "located in", "mr", "mrs", "sir", "dr", "prof",
    # id / ms
    "di", "ke", "dari", "adalah", "ialah", "iaitu", "yaitu", "yakni", "terletak di", "berada di", "pada",
    "tun", "tan sri", "datuk", "dato", "datin", "haji", "hajah", "hj", "pak", "bapak", "ibu", "bu", "encik",
    # vi
    "ở", "tại", "là", "nằm ở", "thuộc", "ông", "bà",
    # fil
    "sa", "ng", "ang", "si", "ni", "kay", "ay", "nasa", "matatagpuan sa", "g", "gng", "bb", "ginoong", "ginang",
    # th
    "คือ", "ที่", "ใน", "ณ", "อยู่ที่", "ได้แก่", "นาย", "นาง", "นางสาว", "คุณ",
]


def _filler_list() -> list[str]:
    from .common import COUNTRY_ALT, COUNTRY_IN
    raw = list(_FILLER_RAW)
    for d in COUNTRY_IN.values():
        raw += list(d.values())
    for lst in COUNTRY_ALT.values():
        raw += lst
    raw += ["Philippines", "Vietnam", "Viet Nam", "Malaysia", "Indonesia", "Thailand", "Brunei"]
    out = sorted({norm(x) for x in raw if norm(x)}, key=len, reverse=True)
    return out


_FILLERS: list[str] | None = None


def _fillers() -> list[str]:
    global _FILLERS
    if _FILLERS is None:
        _FILLERS = _filler_list()
    return _FILLERS


_THAI_LEADING = set("เแโใไ")                       # written before the consonant they follow in speech
_THAI_FOLLOWING = set("ะัาำิีึืฺุู็่้๊๋์ํๅๆ")   # attach to the preceding consonant


def _thai_boundary_ok(text: str, s: int, e: int) -> bool:
    """A Thai match text[s:e] must start and end on Thai character-cluster boundaries: it may not start with a
    following vowel/tone mark or right after a leading vowel, nor end with a leading vowel or right before a
    following vowel/tone mark. Digit and Latin ends need ordinary boundaries."""
    if s >= e:
        return False
    first, last = text[s], text[e - 1]
    before = text[s - 1] if s > 0 else ""
    after = text[e] if e < len(text) else ""
    if first in _THAI_FOLLOWING or before in _THAI_LEADING or last in _THAI_LEADING or after in _THAI_FOLLOWING:
        return False
    for ch, nb in ((first, before), (last, after)):
        if nb and (ch.isdigit() and nb.isdigit() or ch.isascii() and ch.isalpha() and nb.isascii() and nb.isalpha()):
            return False
    return True


def _form_spans(np_: str, form: str) -> list[tuple[int, int]]:
    """Spans of the normalised `form` in the normalised prediction, on token boundaries."""
    n = norm(form)
    if not n:
        return []
    if _THAI_RE.search(n) or _CJK_RE.search(n):
        out, start = [], 0
        while True:
            i = np_.find(n, start)
            if i < 0:
                return out
            if _CJK_RE.search(n) or _thai_boundary_ok(np_, i, i + len(n)):
                out.append((i, i + len(n)))
            start = i + 1
    return [m.span() for m in re.finditer(r"(?<![^\W_])" + re.escape(n) + r"(?![^\W_])", np_)]


def _strip_fillers(s: str) -> str:
    for f in _fillers():
        if _THAI_RE.search(f):
            s = s.replace(f, " ")
        else:
            s = re.sub(r"(?<![^\W_])" + re.escape(f) + r"(?![^\W_])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _alias_match(np_: str, golds: list[str]) -> bool | None:
    """True if a gold form occurs on token boundaries and nothing substantive is left over; None otherwise."""
    spans = sorted(sp for g in golds for sp in _form_spans(np_, g))
    if not spans:
        return None
    keep, pos = [], 0
    for s, e in spans:
        if s > pos:
            keep.append(np_[pos:s])
        pos = max(pos, e)
    keep.append(np_[pos:])
    rest = _strip_fillers(" ".join(keep))
    return None if re.search(r"[^\W_]", rest) else True


def _typed_match_v1(pred: str, gold: dict, answer_type: str | None) -> bool | None:
    """Matcher of the 2026-11-18 pilot (any stated value, numbers within 1%); kept for compare_values_ok,
    the closed-book knowledge probe of comparison questions."""
    pv = parse_values(pred)
    if gold["kind"] == "date" and answer_type not in ("number",):
        gy, gm, gd = gold["y"], gold["m"], gold["d"]
        year_only = answer_type == "year" or gm is None
        if year_only:
            if pv["years"] or pv["dates"]:
                return gy in pv["years"]
            return None
        if pv["dates"]:
            return any(y == gy and m == gm and (gd is None or d == gd) for (y, m, d) in pv["dates"])
        if pv["years"]:
            return False  # a bare year where a full date was asked
        return None
    # number
    g = gold["num"]
    nums = pv["numbers"]
    if nums:
        for v in nums:
            if (g == 0 and v == 0) or (g != 0 and abs(v - g) / abs(g) <= 0.01):
                return True
        return False
    return None


TYPED = ("date", "year", "number")


def match(pred: str, answer: str, aliases=(), answer_type: str | None = None,
          answer_value=None) -> bool | None:
    """True/False when decidable by rules, None when an LLM judge is needed (see the module docstring)."""
    if is_refusal(pred):
        return False
    np_ = norm(pred)
    if not np_:
        return False
    golds = [str(g) for g in [answer] + list(aliases or []) if g and norm(str(g))]
    gold = parse_gold_value(answer_value)
    if gold is None and answer_type in TYPED:
        gold = _gold_from_forms(golds, answer_type)
    typed = gold is not None and answer_type in TYPED + (None,)
    # the whole prediction is the answer or an accepted form ("setahun" for "1 tahun", a lunar date written as
    # the page writes it); an alias of a typed answer that states another value does not count
    forms = golds[:1] + [g for g in golds[1:] if not typed or _typed_match(g, gold, answer_type, answer) is not False]
    if any(norm(g) == np_ for g in forms):
        return True
    if typed:
        r = _typed_match(pred, gold, answer_type, answer)
        if r is not None:
            return r
        if answer_type in TYPED:
            return None   # no comparable value stated (number words, prose): the judge decides
    # a gold form inside the prediction, on token boundaries, with only fillers around it; a short gold contained
    # the other way round ("Ayutthaya" vs "Phra Nakhon Si Ayutthaya") stays undecided
    return _alias_match(np_, golds)


# ------------------------------------------------------------------ name table (QID resolution)
_INDEX_LOCK = threading.Lock()


def _name_index(names) -> dict:
    """norm(name) -> set of QIDs over every name of the table (built once per NameTable object)."""
    idx = getattr(names, "_answers_index", None)
    if idx is not None:
        return idx
    with _INDEX_LOCK:
        idx = getattr(names, "_answers_index", None)
        if idx is None:
            idx = {}
            for q in names.qids():
                for n in names.names(q):
                    k = norm(n)
                    if k:
                        idx.setdefault(k, set()).add(q)
            names._answers_index = idx
    return idx


def _strip_edge_fillers(n: str) -> str:
    """Leading/trailing fillers removed ('sa lungsod quezon' -> 'lungsod quezon'); inner words kept."""
    prev = None
    while prev != n:
        prev = n
        for f in _fillers():
            if _THAI_RE.search(f):
                if n.startswith(f):
                    n = n[len(f):].strip()
                if n.endswith(f):
                    n = n[:-len(f)].strip()
            else:
                n = re.sub(r"^" + re.escape(f) + r"(?:\s+|$)", "", n)
                n = re.sub(r"(?:^|\s+)" + re.escape(f) + r"$", "", n).strip()
    return n


def resolve_qids(text: str, names) -> set[str]:
    """QIDs of which `text` (as a whole, fillers at the edges ignored) is a stored name."""
    if names is None or not text:
        return set()
    idx = _name_index(names)
    n = norm(text)
    out = set(idx.get(n, ()))
    s = _strip_edge_fillers(n)
    if s and s != n:
        out |= idx.get(s, set())
    return out


def answer_qids(c: dict, names) -> list[str]:
    """QIDs the gold answer of candidate/variant `c` denotes: the object of the last fact (bridge, chain,
    demoted chain) when the answer or an alias is a stored name of it (the generator may answer at another
    granularity than the path: 'Jalan Liku, Bangsar, Kuala Lumpur' for the object Kuala Lumpur); for
    comparison/temporal the compared entity the answer names; otherwise the answer's name-table entry when it
    is unique. [] for typed answers."""
    if names is None or c.get("answer_type") in TYPED:
        return []
    facts = c.get("facts") or []
    op = c.get("op")
    if op in ("comparison", "temporal"):
        lit = [f for f in facts if f.get("value") is not None and f.get("subject")]
        res = resolve_qids(c.get("answer") or "", names)
        hit = [f["subject"] for f in lit if f["subject"] in res]
        comp = [x for x in (c.get("compared") or []) if isinstance(x, dict)]
        if not hit and len(comp) == len(lit):
            hit = [f["subject"] for f, x in zip(lit, comp) if norm(str(x.get("entity") or "")) == norm(c.get("answer") or "")]
        return list(dict.fromkeys(hit))
    last = facts[-1] if facts else {}
    if op not in ("single", "years_between") and last.get("object"):
        obj = last["object"]
        forms = [c.get("answer") or ""] + [str(a) for a in (c.get("aliases") or []) if a]
        return [obj] if any(obj in resolve_qids(f, names) for f in forms) else []
    res = resolve_qids(c.get("answer") or "", names)
    return sorted(res) if len(res) == 1 else []


def judge_extra(answer: str, aliases, answer_type, names=None, gold_qids=None, max_names: int = 24) -> str:
    """Extra judge-prompt lines for an entity answer: the gold's other known names from the name table and a
    note that the forms are not exhaustive. Empty for typed answers, so their judge prompts (and cache keys)
    are unchanged."""
    if answer_type in TYPED:
        return ""
    seen = {norm(str(a)) for a in [answer] + list(aliases or []) if a}
    known = []
    for q in gold_qids or []:
        for n in (names.names(q) if names is not None else []):
            k = norm(n)
            if k and k not in seen:
                seen.add(k)
                known.append(n)
    lines = []
    if known:
        import json as _json
        lines.append("Other known names of the gold entity (Wikidata labels and aliases, several languages): "
                     + _json.dumps(known[:max_names], ensure_ascii=False))
    lines.append("These forms are examples, not a complete list: another name of the same entity, including a "
                 "translation of the name or of a descriptive part of it (e.g. 'Kanlurang Java' = 'Jawa Barat' = "
                 "'West Java'), is the same value.")
    return "\n".join(lines) + "\n"


def value_in_text(value: str, text: str, alt_names=()) -> bool:
    """Step-1 check: does a fact answer occur in its quote? Strings, then typed values, then names."""
    if not value:
        return False
    nt = norm(text)
    if _contains(nt, value) or norm(value) in nt:
        return True
    gv = parse_values(value)
    tv = parse_values(text)
    if gv["dates"]:
        ok = all(any(y == ty and (m is None or tm is None or m == tm) and (d is None or td is None or d == td)
                     for (ty, tm, td) in tv["dates"] | {(yy, None, None) for yy in tv["years"]})
                 for (y, m, d) in gv["dates"])
        if ok:
            return True
    elif gv["years"] and gv["years"] <= tv["years"] and not gv["numbers"] - {float(y) for y in gv["years"]} - tv["numbers"]:
        return True
    elif gv["numbers"] and all(any(abs(a - b) <= 0.01 * max(1, abs(a)) for b in tv["numbers"]) for a in gv["numbers"]):
        return True
    # entity answers: the answer names the hop's object (any stored name) and the quote mentions the object by
    # any of its names ('Wage Rudolf Soepratman' vs a quote saying 'WR Supratman')
    nv = norm(value)
    names_ = [n for n in alt_names if n and norm(n)]
    if any(norm(n) == nv or (len(norm(n)) >= 4 and (norm(n) in nv or nv in norm(n))) for n in names_) and \
            any(_contains(nt, n) for n in names_):
        return True
    return False


# ------------------------------------------------------------------ LLM judge
JUDGE_PROMPT = """You are grading short answers to a question against the gold answer.

Question: {question}
Gold answer: {answer}
Accepted alternative forms: {aliases}
{extra}
Candidate answers:
{cands}

For each candidate, decide whether it gives the same value as the gold answer. Rules:
- Different spellings, transliterations, scripts, languages, abbreviations, honorifics and extra qualifiers
  (e.g. "Kuala Lumpur, Malaysia" for "Kuala Lumpur") count as the same value.
- A Thai Buddhist-era year equals the Common-era year + 543 (2477 = 1934).
- A date must agree with the gold date at the gold answer's precision: if the gold gives a day, the candidate
  must give the same day, month and year; a year alone is enough only when the gold answer is a year.
- A broader or narrower entity is wrong (a province for a city, a country for a province), and so is a
  candidate that lists several different answers or hedges between them.
- A refusal or "unknown" is wrong.

Return JSON: {{"judgements": [{{"n": 1, "why": "a few words", "same": true or false}}, ...]}} with one entry per
candidate, in order."""


def judge(question: str, answer: str, aliases, preds: list[str], extra: str = "",
          model: str | None = None, tag: str = "judge") -> tuple[list[bool], str | None]:
    """LLM equivalence judge for several candidate answers at once. Returns (verdicts, model_returned)."""
    from .. import llm
    from .config import VERIFY_MODEL
    if not preds:
        return [], None
    cands = "\n".join(f"{i + 1}. {p}" for i, p in enumerate(preds))
    prompt = JUDGE_PROMPT.format(question=question, answer=answer, aliases=list(aliases or []),
                                 extra=extra, cands=cands)
    def _ok(p):
        js = p.get("judgements") if isinstance(p, dict) else None
        return isinstance(js, list) and len(js) == len(preds) and all(
            isinstance(j, dict) and isinstance(j.get("same"), bool) for j in js)
    r = llm.chat(model or VERIFY_MODEL, [{"role": "user", "content": prompt}], max_tokens=1536, json=True,
                 tag=tag, validate=_ok)
    p = r.get("parsed")
    p = p if isinstance(p, dict) else {}
    js = p.get("judgements")
    if isinstance(js, list):
        v = [bool(j.get("same")) if isinstance(j, dict) else bool(j) for j in js]
    else:
        v = p.get("verdicts") or []
    out = [bool(v[i]) if i < len(v) else False for i in range(len(preds))]
    return out, r["model_returned"]


def match_all(question: str, preds: list[str], answer: str, aliases, answer_type=None, answer_value=None,
              use_judge: bool = True, tag: str = "judge", names=None, gold_qids=None) -> tuple[list[bool], dict]:
    """Rule-based matching, then the name table (a prediction naming one of `gold_qids` is accepted), then one
    batched LLM-judge call for the predictions still undecided (with the gold's known names, see judge_extra)."""
    res = [match(p, answer, aliases, answer_type, answer_value) for p in preds]
    info = {"rule": sum(r is not None for r in res), "qid": 0, "judged": 0, "judge_model": None}
    if names is not None and gold_qids:
        gq = set(gold_qids)
        for i, r in enumerate(res):
            if r is None and gq & resolve_qids(preds[i], names):
                res[i] = True
                info["qid"] += 1
    und = [i for i, r in enumerate(res) if r is None]
    if und and use_judge:
        uniq = sorted({preds[i] for i in und})
        extra = judge_extra(answer, aliases, answer_type, names, gold_qids)
        verdicts, mr = judge(question, answer, aliases, uniq, extra=extra, tag=tag)
        vmap = dict(zip(uniq, verdicts))
        for i in und:
            res[i] = vmap.get(preds[i], False)
        info["judged"] = len(und)
        info["judge_model"] = mr
    return [bool(r) for r in res], info


def compare_values_ok(pred_values: list, gold_values: list[str]) -> bool:
    """Comparison closed-book rule: every compared value must be stated correctly.
    pred_values: model's values (strings), aligned with gold_values (ISO dates / numbers / strings)."""
    if len(pred_values) < len(gold_values):
        return False
    for pv, gv in zip(pred_values, gold_values):
        g = parse_gold_value(gv)
        if g is None:
            if not (pv and (_contains(norm(str(pv)), gv) or norm(str(pv)) == norm(gv))):
                return False
            continue
        # compared dates count at year precision (the comparison is decided by the year, see SCHEMA ops);
        # a knowledge probe, so the pilot's lenient matcher is kept (numbers within 1%)
        r = _typed_match_v1(str(pv or ""), g, "number" if g["kind"] == "number" else "year")
        if not r:
            return False
    return True
