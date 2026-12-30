"""Does a page state a fact? Locate the evidence for a hop (S, pid, O|value) in a page text.

Rules (applied to the page text, case/diacritic-insensitive via names.norm):
  * item objects: a name of O (any language/script in the name table) occurs, and a keyword of
    the relation (relations.REL[pid].kw[lang]) occurs in the same sentence;
  * dates: the year (and the Buddhist-era year on Thai pages) occurs, with the month and day
    nearby when Wikidata's precision is month/day, and a relation keyword in the same sentence;
  * quantities: the number occurs in a common written form (1,568.7 / 1.568,7 / 1 568 ...,
    rounded to no fewer than 3 significant digits), with a relation keyword in the same sentence;
  * on web pages (and when `subject_names` is given) a name of S must also occur within
    `subject_window` characters of the evidence, since the page is not about S by construction.

Stricter rules (2026-11-25, from S4 failures on the pilot; off with SEA_FACTCHECK_V1=1):
  A. a date/number must not be part of, or directly next to, a proper name: the word right before it
     (spaces or "(" between) or right after it (spaces between) must not be a capitalised word other
     than a month name or a name of S ("Metro Manila Skyway Stage 3", "Sanitary Board 1874",
     "Bundok Apo (2,954 m)"); a one-digit quantity is never accepted;
  B. dates/numbers: if the sentence names another entity (a name of an entity related to S in
     Wikidata, or a capitalised multi-word name) before the value, S itself must be named in the
     sentence (a name, a distinctive word of a name, or a pronoun opening the sentence);
     web pages: S must be named in the same sentence as an item object, and the object must not sit
     inside a longer capitalised name ("Mapolres Bone" is not Bone);
  C. dates: the page must not say "<name of S> ... <relation keyword> <different year>" in one sentence
     (keyword a content word, year within KW_TIGHT characters after it, no other capitalised name
     between S and the keyword; not applied to Thai).
"""
from __future__ import annotations

import os
import re
from decimal import Decimal, InvalidOperation

from .names import find_spans, is_word_script, min_len_ok, norm, norm_map
from .relations import keywords, kw_norm

THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
KW_NEAR = 120  # max distance (characters) between the object/value and the relation keyword
KW_TIGHT = 30  # rule C: "keyword ... year" within this many characters
STRICT = os.environ.get("SEA_FACTCHECK_V1", "") != "1"
_SENT_END = re.compile(r"[.!?。！？]\s|\n")

MONTHS = {
    "en": ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"],
    "en_abbr": ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
    "id": ["januari", "februari", "maret", "april", "mei", "juni", "juli", "agustus", "september", "oktober",
           "november", "desember"],
    "id_abbr": ["jan", "feb", "mar", "apr", "mei", "jun", "jul", "agu", "sep", "okt", "nov", "des"],
    "ms": ["januari", "februari", "mac", "april", "mei", "jun", "julai", "ogos", "september", "oktober",
           "november", "disember"],
    "fil": ["enero", "pebrero", "marso", "abril", "mayo", "hunyo", "hulyo", "agosto", "setyembre", "oktubre",
            "nobyembre", "disyembre"],
    "fil_es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiyembre", "octubre",
               "noviembre", "diciembre"],
    "th": ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน",
           "ตุลาคม", "พฤศจิกายน", "ธันวาคม"],
    "th_abbr": ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."],
    "vi_word": ["gieng", "hai", "ba", "tu", "nam", "sau", "bay", "tam", "chin", "muoi", "muoi mot", "chap"],
}
MONTH_SETS = {
    "th": ["th", "th_abbr", "en"], "id": ["id", "id_abbr", "en"], "ms": ["ms", "id", "en"],
    "fil": ["fil", "fil_es", "en", "en_abbr"], "vi": ["en"], "en": ["en", "en_abbr"], "zh": ["en"],
}


_MONTH_TOK = ({norm(m) for lst in MONTHS.values() for m in lst if "." not in m} | {"thang", "sept"}
              # time words, sometimes capitalised mid-sentence ("ditubuhkan pada Tahun 1987")
              | {"tahun", "tarikh", "tanggal", "nam", "ngay", "taon", "noong", "year", "pada", "sejak", "sekitar", "circa"})
# words that mark a sentence as being about the page subject ("Bandar ini ...", "Film tersebut ...",
# "Kỳ đại hội này ...", "Ang pelikula ...") or units after a number
_ANAPHORA = {"ini", "tersebut", "nay", "nito", "this", "นี้", "ดังกล่าว"}
_UNIT_TOK = {"km", "km2", "km²", "m", "m2", "m²", "ha", "mdpl", "dpl", "ft", "mi", "kg", "cm", "mm", "hektar", "hektare",
             "jiwa", "orang", "metro", "meter", "met"}
# sentence-opening pronouns that refer back to the page's subject
_PRONOUNS = {"ia", "dia", "beliau", "baginda", "siya", "ito", "sya", "he", "she", "it", "they", "ong", "ba", "ngai",
             "เขา", "เธอ", "ท่าน", "พระองค์", "หล่อน"}
# words of names too generic to identify the subject; administrative / class words that may precede or
# follow a place or organisation name without making it a different name ("Kabupaten Bone")
_GENERIC = set("""universitas university universiti kota city kabupaten provinsi province propinsi kecamatan desa
kelurahan daerah negeri bandar mukim kampung sungai river gunung mount bundok bukit pulau island isla ilog lalawigan
lungsod bayan barangay munisipalidad rehiyon region district regency state municipality town village tinh thanh pho
huyen quan xa phuong thi song nui dao ho dai hoc truong cong ty sekolah school party partai parti bank stadium stadion
masjid gereja church candi wat danau tasik lake teluk bay selat strait kingdom kerajaan republik republic empire
kesultanan sultanate film filem pelikula album lagu awit festival pesta perang war battle labanan pertempuran
the of and dan ng sa de la del di ke
datuk dato tan sri tun haji hajjah raja sultan tuanku tengku tunku pangeran presiden president gubernur menteri dr prof
ir tuan puan encik cik sir don dona heneral senador senator kapitan pak bapak ibu mr mrs king queen prince princess
ustaz ustadz kyai kiai syekh sheikh habib jenderal general kolonel colonel letnan mayor""".split())
_WORD_RE = re.compile(r"[^\W_][\w'’-]*")


# page bylines ("Published June 29, 2014 03:10 PM"): the date of the page, not of a fact (web pages)
_BYLINE = {"published", "updated", "posted", "diterbitkan", "dipublikasikan", "diperbarui", "diunggah", "terbit",
           "dikemaskini", "inilathala", "cap", "dang", "เผยแพร่", "โพสต์", "อัปเดต", "by", "oleh", "ni"}
# a number right after one of these words is a date part, not a quantity ("tháng 12" = December)
_TIME_BEFORE_NUM = {"thang", "ngay", "nam", "bulan", "hari", "buwan", "araw", "month", "day", "jam", "pukul", "luc",
                    "gio", "tanggal", "tarikh", "เดือน", "วันที่"}
# keywords that are prepositions/adverbs rather than relation words (ignored by rule C)
_FUNCTION_KW = {"sejak", "noong", "pada", "vao ngay", "thang", "tahun", "ketika", "semasa", "dimulai"}


def _is_cap(tok: str) -> bool:
    return bool(tok) and tok[0].isupper() and not tok.isupper() or (len(tok) >= 2 and tok.isupper() and tok.isalpha())


def _month_names(lang: str, m: int) -> list[str]:
    out = []
    for key in MONTH_SETS.get(lang, ["en"]):
        out.append(MONTHS[key][m - 1])
    return out


# ------------------------------------------------------------------ sentence windows

def sentence_bounds(text: str, start: int, end: int, lang: str, max_side: int = 400) -> tuple[int, int]:
    """Bounds of the sentence around text[start:end]. Thai has no sentence punctuation: a
    window of +-180 characters clipped at line breaks is used instead."""
    lo = max(0, start - max_side)
    hi = min(len(text), end + max_side)
    if lang == "th":
        lo, hi = max(0, start - 180), min(len(text), end + 180)
        nl = text.rfind("\n", lo, start)
        if nl >= 0:
            lo = nl + 1
        elif lo > 0:  # snap to a word gap so the window does not start mid-word
            sp = text.find(" ", lo, start)
            if sp >= 0:
                lo = sp + 1
        nl = text.find("\n", end, hi)
        if nl >= 0:
            hi = nl
        elif hi < len(text):
            sp = text.rfind(" ", end, hi)
            if sp >= 0:
                hi = sp
        return lo, hi
    s = lo
    for m in _SENT_END.finditer(text, lo, start):
        s = m.end()
    m = _SENT_END.search(text, end, hi)
    e = m.start() + 1 if m else hi
    return s, e


def _kw_in(norm_window: str, kws: list[str]) -> str | None:
    for k in kws:
        if not k:
            continue
        if is_word_script(k):
            if re.search(r"(?<![^\W_])" + re.escape(k) + r"(?![^\W_])", norm_window):
                return k
        elif k in norm_window:
            return k
    return None


class Doc:
    """A page text with its normalised form, for repeated evidence searches."""

    def __init__(self, text: str, lang: str):
        self.text = text
        self.lang = lang
        self.digits = text.translate(THAI_DIGITS)
        self.ntext, self.idx = norm_map(text)

    def orig_span(self, ns: int, ne: int) -> tuple[int, int]:
        return self.idx[ns], self.idx[ne - 1] + 1

    def _blocked(self, exclude_names, keep=()) -> list[tuple[int, int]]:
        """Original-text spans of `exclude_names` (minus names also in `keep`)."""
        if not exclude_names:
            return []
        keepn = {norm(n) for n in keep}
        out = []
        for n in exclude_names:
            if norm(n) in keepn:
                continue
            out += [self.orig_span(a, b) for a, b in find_spans(self.ntext, n)]
        return out

    def subject_near(self, subject_names, start: int, end: int, window: int) -> bool:
        lo, hi = max(0, start - window), min(len(self.text), end + window)
        nwin = norm(self.text[lo:hi])
        return any(find_spans(nwin, n) for n in subject_names)

    def _evidence(self, start, end, kws, subject_names, subject_window, matched):
        s, e = sentence_bounds(self.text, start, end, self.lang)
        # the relation keyword must be in the same sentence and within KW_NEAR characters
        nwin = kw_norm(self.text[max(s, start - KW_NEAR):min(e, end + KW_NEAR)], self.lang)
        kw = _kw_in(nwin, kws)
        if not kw:
            return None
        if subject_names and not self.subject_near(subject_names, start, end, subject_window):
            return None
        return {"start": s, "end": e, "evidence": self.text[s:e].strip(), "matched": matched, "keyword": kw,
                "pos": start}

    # -------------------------------------------------------------- strict rules (A-C, see module doc)
    @staticmethod
    def _own_tokens(names) -> set:
        """Distinctive words (>= 4 letters, not generic) of a list of names, normalised."""
        out = set()
        for n in names or ():
            for tok in norm(n).split():
                if len(tok) >= 4 and tok not in _GENERIC and not tok.isdigit():
                    out.add(tok)
        return out

    def _prev_token(self, pos: int, allow_paren=True) -> tuple[str, int]:
        t, i = self.text, pos
        while i > 0 and (t[i - 1] == " " or (allow_paren and t[i - 1] == "(")):
            i -= 1
        j = i
        while j > 0 and (t[j - 1].isalnum() or t[j - 1] in "-'’"):
            j -= 1
        return t[j:i], j

    def _next_token(self, pos: int) -> str:
        t, k = self.text, pos
        while k < len(t) and t[k] == " ":
            k += 1
        if k == pos:
            return ""
        m = k
        while m < len(t) and (t[m].isalnum() or t[m] in "-'’"):
            m += 1
        return t[k:m]

    def _sentence_initial(self, j: int) -> bool:
        t, i = self.text, j
        while i > 0 and t[i - 1] in " \"'“‘(":
            i -= 1
        return i == 0 or t[i - 1] in ".!?\n"

    def _name_next_to(self, start: int, end: int, keep: set, generic_ok=False) -> bool:
        """Rule A: a capitalised word (not a month, not in `keep`) directly before/after the span."""
        prev, j = self._prev_token(start)
        if prev and _is_cap(prev) and not self._sentence_initial(j):
            k = norm(prev)
            if k not in _MONTH_TOK and k not in keep and not (generic_ok and k in _GENERIC):
                return True
        nxt = self._next_token(end)
        if nxt and _is_cap(nxt):
            k = norm(nxt)
            if k not in _MONTH_TOK and k not in keep and not (generic_ok and k in _GENERIC):
                return True
        return False

    def _subject_in(self, s: int, e: int, subject_names, own_tok: set) -> bool:
        nsent = norm(self.text[s:e])
        if any(find_spans(nsent, n) for n in subject_names or ()):
            return True
        words = nsent.split()
        if own_tok & set(words):
            return True
        if any(w in _PRONOUNS or w in _ANAPHORA for w in words[:3]):  # "Ia lahir ...", "Itinatag ito ..."
            return True
        return self.lang == "th" and any(p in nsent[:30] for p in _PRONOUNS if not p.isascii())

    def _other_before(self, s: int, start: int, other_names, own_tok: set) -> bool:
        """Another entity named in the sentence before the value: a name of a related entity, or a run
        of >= 2 capitalised words (months and words of the subject's names excluded)."""
        pre = self.text[s:start]
        if other_names:
            npre = norm(pre)
            if any(find_spans(npre, n) for n in other_names):
                return True
        run = 0
        for tok in _WORD_RE.findall(pre):
            k = norm(tok)
            if _is_cap(tok) and k not in _MONTH_TOK and k not in own_tok and not tok.isdigit():
                run += 1
                if run >= 2:
                    return True
            else:
                run = 0
        return False

    def _literal_ok(self, ev: dict, start: int, end: int, subject_names, other_names, own_tok) -> bool:
        """Rules A and B for a date/number at text[start:end] with evidence sentence ev."""
        if self._name_next_to(start, end, own_tok | _UNIT_TOK):
            return False
        if self._subject_in(ev["start"], ev["end"], subject_names, own_tok):
            return True
        # a pronoun or a demonstrative ("this town") before the value refers back to the subject
        before = norm(self.text[ev["start"]:start]).split()
        if any(w in _PRONOUNS or w in _ANAPHORA for w in before):
            return True
        if self.lang == "th" and any(p in norm(self.text[ev["start"]:start]) for p in _PRONOUNS | _ANAPHORA
                                     if not p.isascii()):
            return True
        return not self._other_before(ev["start"], start, other_names, own_tok)

    def _byline(self, ev: dict) -> bool:
        """A short line opening with a byline word ("Published June 29, 2014 03:10 PM PHT")."""
        words = norm(ev["evidence"]).split()
        th = self.lang == "th" and any(norm(ev["evidence"]).startswith(b) for b in _BYLINE if not b.isascii())
        return (bool(words) and words[0] in _BYLINE or th) and len(words) <= 12

    def _conflicting_year(self, y: int, kws, subject_names, own_tok, blocked) -> bool:
        """Rule C: "<name of S> ... <relation keyword> ... <other year>" in one sentence: a full name of S
        within 80 characters before a content keyword (no prepositions such as "pada", "noong"), and a
        different year within KW_TIGHT characters after the keyword."""
        kws = [k for k in kws if len(k.replace(" ", "")) >= 5 and k not in _FUNCTION_KW]
        if not kws or self.lang == "th":  # Thai: no word boundaries, S's name is often inside a longer name
            return False
        t = self.digits
        for mt in re.finditer(r"(?<!\d)(1\d{3}|20[0-3]\d|2[45]\d\d)(?!\d)", t):
            yy = int(mt.group(1))
            if yy >= 2400:
                if self.lang != "th":
                    continue
                yy -= 543
            if yy == y:
                continue
            a, b = mt.span()
            if any(bs <= a and b <= be for bs, be in blocked):
                continue
            win = self.text[max(0, a - KW_TIGHT):a]
            if not _kw_in(kw_norm(win, self.lang), kws) or self._name_next_to(a, b, own_tok):
                continue
            s, _ = sentence_bounds(self.text, a, b, self.lang)
            lo = max(s, a - KW_TIGHT - (40 if self.lang == "th" else 80))
            if self._subject_leads(lo, a, subject_names, own_tok):
                return True
        return False

    def _subject_leads(self, lo: int, hi: int, subject_names, own_tok: set) -> bool:
        """A name of S in text[lo:hi], not inside a longer name, and no other capitalised word between
        it and hi (so S, not another entity, is what the keyword and the year are about)."""
        seg = self.text[lo:hi]
        nseg, idx = norm_map(seg)
        last = None
        for n in subject_names or ():
            for a, b in find_spans(nseg, n):
                oa, ob = lo + idx[a], lo + idx[b - 1] + 1
                if self._name_next_to(oa, ob, own_tok, generic_ok=True) and not self._sentence_initial(oa):
                    continue
                if last is None or ob > last:
                    last = ob
        if last is None:
            return False
        for tok in _WORD_RE.findall(self.text[last:hi]):
            if _is_cap(tok) and norm(tok) not in _MONTH_TOK and norm(tok) not in own_tok:
                return False
        return True

    # -------------------------------------------------------------- items
    def find_item(self, pid: str, obj_names, subject_names=None, subject_window=300, exclude_names=None,
                  other_names=None):
        """`exclude_names`: an object match inside one of these names does not count (e.g. "Inggris"
        inside the subject's own name "bahasa Inggris")."""
        kws = keywords(pid, self.lang)
        if not kws:
            return None
        cands = []
        for n in obj_names:
            for ns, ne in find_spans(self.ntext, n):
                cands.append((ns, ne, n))
        cands.sort()
        blocked = self._blocked(exclude_names, keep=obj_names)
        strict_web = STRICT and subject_names
        if strict_web:
            subj_tok = self._own_tokens(subject_names)
            keep = subj_tok | self._own_tokens(obj_names)
            spans = [self.orig_span(ns, ne) for ns, ne, _ in cands]
        for idx, (ns, ne, n) in enumerate(cands):
            start, end = self.orig_span(ns, ne)
            if any(bs <= start and end <= be and (be - bs) > (end - start) for bs, be in blocked):
                continue
            ev = self._evidence(start, end, kws, subject_names, subject_window, n)
            if ev and strict_web:
                # rule B (web): S named in the same sentence; the object is not inside a longer name
                # (a longer object-name match around this one is fine)
                inside = any(a <= start and end <= b and (b - a) > (end - start) for a, b in spans)
                if not self._subject_in(ev["start"], ev["end"], subject_names, subj_tok):
                    continue
                if not inside and self._name_next_to(start, end, keep, generic_ok=True):
                    continue
            if ev:
                return ev
        return None

    # -------------------------------------------------------------- dates
    def find_date(self, pid: str, iso: str, precision: str, subject_names=None, subject_window=300,
                  exclude_names=None, other_names=None):
        """`exclude_names`: a year inside one of these names does not count (event names such as
        "... Championship 2017" often carry a year that is not the date of the fact)."""
        kws = keywords(pid, self.lang)
        if not kws:
            return None
        blocked = self._blocked(exclude_names)
        y, m, d = parse_iso(iso)
        years = [str(y)]
        if self.lang == "th":
            years.append(str(y + 543))
        t = self.digits
        for ys in years:
            for mt in re.finditer(r"(?<!\d)" + ys + r"(?!\d)", t):
                start, end = mt.span()
                if any(bs <= start and end <= be for bs, be in blocked):
                    continue
                if precision in ("month", "day"):
                    if not self._month_day_near(start, end, ys, m, d if precision == "day" else None):
                        continue
                ev = self._evidence(start, end, kws, subject_names, subject_window, t[start:end])
                if ev and STRICT:
                    own = self._own_tokens(exclude_names) | self._own_tokens(subject_names)
                    sn = list(subject_names or []) + list(exclude_names or [])
                    if not self._literal_ok(ev, start, end, sn, other_names, own):
                        continue
                    if subject_names and self._byline(ev):
                        continue
                    if self._conflicting_year(y, kws, sn, own, blocked):
                        return None
                if ev:
                    return ev
        return None

    def _month_day_near(self, start, end, ys, m, d) -> bool:
        lo, hi = max(0, start - 45), min(len(self.digits), end + 25)
        raw = self.digits[lo:hi].casefold()
        win = norm(raw)
        month_ok = False
        for name in _month_names(self.lang, m):
            if "." in name:
                if name in raw:
                    month_ok = True
            elif re.search(r"(?<![^\W_])" + re.escape(norm(name)) + r"(?![^\W_])", win):
                month_ok = True
        mm = r"0?%d" % m
        if re.search(r"thang\s+" + mm + r"(?!\d)", win) or re.search(r"(?<!\d)" + mm + r"\s*月", raw):
            month_ok = True
        if self.lang == "vi" and re.search(r"thang\s+" + re.escape(MONTHS["vi_word"][m - 1]) + r"(?![^\W_])", win):
            month_ok = True
        if d is not None:
            dd = r"0?%d" % d
            numeric = (re.search(r"(?<!\d)" + dd + r"[/.\-]" + mm + r"[/.\-]" + ys, raw)
                       or re.search(ys + r"[/.\-]" + mm + r"[/.\-]" + dd + r"(?!\d)", raw)
                       or re.search(ys + r"\s*年\s*" + mm + r"\s*月\s*" + dd + r"\s*日", raw))
            if numeric:
                return True
            if not month_ok:
                return False
            rest = raw.replace(ys, " ")
            return re.search(r"(?<!\d)" + dd + r"(?!\d)", rest) is not None
        if month_ok:
            return True
        return bool(re.search(r"(?<!\d)" + mm + r"[/.\-]" + ys, raw) or re.search(ys + r"[/.\-]" + mm + r"(?!\d)", raw))

    # -------------------------------------------------------------- quantities
    def find_quantity(self, pid: str, amount, subject_names=None, subject_window=300, exclude_names=None,
                      other_names=None):
        kws = keywords(pid, self.lang)
        if not kws:
            return None
        if STRICT and abs(float(amount)) < 10 and float(amount) == int(float(amount)):
            return None  # rule A: a one-digit number matches far too much ("Stage 3")
        blocked = self._blocked(exclude_names)
        t = self.digits
        for s in number_forms(amount):
            pat = r"(?<![\d.,])" + re.escape(s) + r"(?!\d|[.,]\d)"
            for mt in re.finditer(pat, t):
                start, end = mt.span()
                if any(bs <= start and end <= be for bs, be in blocked):
                    continue
                ev = self._evidence(start, end, kws, subject_names, subject_window, t[start:end])
                if ev and STRICT:
                    own = self._own_tokens(exclude_names) | self._own_tokens(subject_names)
                    sn = list(subject_names or []) + list(exclude_names or [])
                    if not self._literal_ok(ev, start, end, sn, other_names, own):
                        continue
                    before = norm(self.text[max(0, start - 12):start]).split()
                    if before and (before[-1] in _TIME_BEFORE_NUM
                                   or self.lang == "th" and any(before[-1].endswith(w) for w in ("เดือน", "วันที่"))):
                        continue
                if ev:
                    return ev
        return None


# ------------------------------------------------------------------ literal helpers

def parse_iso(iso: str) -> tuple[int, int | None, int | None]:
    parts = iso.lstrip("+").split("-")
    y = int(parts[0])
    m = int(parts[1]) if len(parts) > 1 else None
    d = int(parts[2]) if len(parts) > 2 else None
    return y, m, d


def wd_date(value: str, prec: int | None) -> tuple[str, str] | None:
    """Wikidata time literal + precision -> (ISO string at that precision, precision name)."""
    m = re.match(r"^(-?)(\d{1,6})-(\d\d)-(\d\d)", value or "")
    if not m or m.group(1) == "-" or prec is None or prec < 9:
        return None
    y, mo, d = int(m.group(2)), int(m.group(3)), int(m.group(4))
    if y < 1000 or y > 2026:
        return None
    if prec == 9 or mo == 0:
        return f"{y:04d}", "year"
    if prec == 10 or d == 0:
        return f"{y:04d}-{mo:02d}", "month"
    return f"{y:04d}-{mo:02d}-{d:02d}", "day"


def wd_amount(value) -> float | int | None:
    try:
        v = Decimal(str(value))
    except (InvalidOperation, TypeError):
        return None
    if v <= 0:
        return None
    return int(v) if v == v.to_integral_value() else float(v)


def _group(intpart: str, sep: str) -> str:
    out = []
    while len(intpart) > 3:
        out.insert(0, intpart[-3:])
        intpart = intpart[:-3]
    out.insert(0, intpart)
    return sep.join(out)


def number_forms(amount) -> list[str]:
    """Written forms of a number: exact, and rounded to >= 3 significant digits."""
    v = Decimal(str(amount))
    exact_dec = max(0, -v.normalize().as_tuple().exponent)
    forms = []
    for k in range(min(exact_dec, 3), -1, -1):
        r = round(v, k)
        sig = len(str(int(abs(r)))) + k if int(abs(r)) else k
        if k < exact_dec and sig < 3:
            continue
        s = f"{r:.{k}f}"
        ip, _, fp = s.partition(".")
        if int(ip) < 1000:
            groupings = [("", ".", ","), ]
        else:
            groupings = [(",", "."), (".", ","), (" ", ","), (" ", "."), ("", "."), ("", ","), (" ", ","),
                         (" ", ",")]
        for g in groupings:
            gs, ds = g[0], g[1]
            base = _group(ip, gs) if gs else ip
            if fp:
                forms.append(base + ds + fp)
                if len(g) > 2:
                    forms.append(base + g[2] + fp)
            else:
                forms.append(base)
    return list(dict.fromkeys(forms))
