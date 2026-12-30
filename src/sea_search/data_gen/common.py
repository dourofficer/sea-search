"""Helpers shared by stages S3-S8 (owner: S3-S8 agent).

- scale handling (`pilot`, `full`, plus `fixture` = outputs/sea-queries-v2/fixture for development)
- stage settings (oversampling ratio, caps) in STAGE_CFG
- corpus/name loading, doc excerpts for prompts
- "now/current" word lists, language notes, country names
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import unicodedata
from pathlib import Path

from . import config
from .io import RELEASE, WORK, read_jsonl, write_jsonl
from .names import NameTable, norm

SCALE_CHOICES = ["pilot", "full", "fixture", "smoke", "fullsmoke"]   # smoke: copy of S2's pilot-smoke output (dev only)
# fullsmoke: a ~30-path slice of outputs/sea-queries-v2/full/paths.jsonl (same corpus and names) to run S3-S8 end to
# end before the full build; dev only, its release goes to outputs/sea-queries-v2/fullsmoke/release/. Its LLM calls
# are shared with `full` through the cache (same prompts).
DEV_SCALES = ("fixture", "smoke", "fullsmoke")

# ------------------------------------------------------------------ stage settings
# Oversampling ratio = candidates generated per final question, per language x tier (full scale).
# Set from the 2026-11-18 pilot (reasoning off; 556 candidates after the S2 recheck, 143 verified):
# ratio = max(cell's candidates per usable item, tier average) x 1.2 safety. Tier averages: T1 2.6, T2 5.3,
# T3 5.4. Cells with few survivors (ms-T3: 3, fil-T2: 3) are noisy. S2 must supply this many paths per cell
# (S3 makes at most max_variants_per_path candidates per path).
FULL_RATIO = {
    "th": {"T1": 3.1, "T2": 6.4, "T3": 6.5},
    "id": {"T1": 3.1, "T2": 7.2, "T3": 6.5},
    "vi": {"T1": 5.9, "T2": 6.4, "T3": 6.5},
    "ms": {"T1": 3.4, "T2": 6.4, "T3": 13.2},
    "fil": {"T1": 3.6, "T2": 15.6, "T3": 7.8},
}

STAGE_CFG = {
    "pilot": {
        "final_per_cell": config.SCALES["pilot"].get("final_per_cell", 10),
        "ratio": None,                 # None: one candidate per path, all paths
        "max_variants_per_path": 1,    # extra candidates per path when paths < ratio * final
        "s7_max_per_cell": 1,          # test items per language x tier that get translated (budget: $15 pilot cap)
        "s7_targets": ["en", "th", "id", "vi", "ms", "fil"],
    },
    "full": {
        "final_per_cell": config.SCALES["full"].get("final_per_cell", 50),
        "ratio": FULL_RATIO,
        "max_variants_per_path": 2,
        "s7_max_per_cell": None,
        "s7_targets": ["en", "th", "id", "vi", "ms", "fil"],
    },
    "smoke": {
        "final_per_cell": 2,
        "ratio": None,
        "max_variants_per_path": 1,
        "s7_max_per_cell": 1,
        "s7_targets": ["en", "th", "id", "vi", "ms", "fil"],
    },
    "fixture": {
        "final_per_cell": 2,
        "ratio": None,
        "max_variants_per_path": 1,
        "s7_max_per_cell": 1,
        "s7_targets": ["en", "th", "id", "vi", "ms", "fil"],
    },
    "fullsmoke": {
        "final_per_cell": 2,
        "ratio": None,
        "max_variants_per_path": 1,
        "s7_max_per_cell": 1,
        "s7_targets": ["en", "th", "id", "vi", "ms", "fil"],
    },
}
# S7 order of target languages: jobs run in this order, so that a budget stop leaves complete earlier targets
S7_TARGET_ORDER = ["en", "th", "id", "vi", "ms", "fil"]

GEN_MODEL = config.GEN_MODEL
VERIFY_MODEL = config.VERIFY_MODEL
CB_MODEL = config.CLOSED_BOOK_MODEL


def stage_dir(scale: str) -> Path:
    d = WORK / scale
    d.mkdir(parents=True, exist_ok=True)
    return d


def release_dir(scale: str) -> Path:
    if scale in DEV_SCALES:
        return WORK / scale / "release"
    return RELEASE


class _ScaleParser(argparse.ArgumentParser):
    def parse_args(self, *a, **k):
        ns = super().parse_args(*a, **k)
        from .. import llm
        llm.RUN_CONTEXT["scale"] = ns.scale  # usage log rows are attributed to the scale
        return ns


def scale_parser(desc: str) -> argparse.ArgumentParser:
    ap = _ScaleParser(description=desc)
    ap.add_argument("--scale", choices=SCALE_CHOICES, default="pilot")
    ap.add_argument("--limit", type=int, default=None, help="process at most N items (debugging)")
    ap.add_argument("--max-usd", type=float, default=None,
                    help="stop cleanly (resumable) once the account balance has dropped by more than this")
    return ap


def log(stage: str, msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {stage}: {msg}", flush=True)


# ------------------------------------------------------------------ data access
class Corpus:
    """doc_id -> doc, loaded lazily from corpus.jsonl."""

    def __init__(self, path: Path):
        self.docs = {d["doc_id"]: d for d in read_jsonl(path)}
        self.by_url = {d["url"]: d for d in self.docs.values() if d.get("url")}

    def __getitem__(self, k):
        return self.docs[k]

    def get(self, k, default=None):
        return self.docs.get(k, default)

    def __contains__(self, k):
        return k in self.docs


def load_inputs(scale: str):
    d = stage_dir(scale)
    corpus = Corpus(d / "corpus.jsonl")
    names = NameTable.load(d / "names.jsonl")
    return d, corpus, names


def write_report(d: Path, name: str, obj: dict):
    p = d / "reports"
    p.mkdir(exist_ok=True)
    (p / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")


def read_report(d: Path, name: str) -> dict | None:
    p = d / "reports" / f"{name}.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else None


# ------------------------------------------------------------------ text helpers
_WS = re.compile(r"\s+")
_QUOTES = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "«": '"', "»": '"',
                         " ": " ", "​": "", "‌": "", "‍": "", "–": "-", "—": "-"})


def squash(s: str) -> str:
    """NFC, unify quotes/dashes, collapse whitespace (used for quote-in-page checks)."""
    s = unicodedata.normalize("NFC", s or "").translate(_QUOTES)
    return _WS.sub(" ", s).strip()


def excerpt(text: str, anchor: str | None, width: int = 6000, lead: int = 1500) -> str:
    """Page lead plus a window around `anchor` (an evidence quote), bounded in size."""
    text = text or ""
    if len(text) <= width + lead:
        return text
    head = text[:lead]
    if anchor and os.environ.get("SEA_EXCERPT_V1"):
        # behaviour used by the 2026-11-18 pilot run (kept so its cached calls can be replayed): the window was
        # located in the whitespace-squashed text and could split evidence that starts near the lead boundary
        i = squash(text).find(squash(anchor)[:80])
        if i < 0:
            i = text.find(anchor[:40])
        if i >= 0:
            s = max(lead, i - width // 2)
            return head + "\n[...]\n" + text[s:s + width]
        return text[:width + lead]
    if anchor:
        i = text.find(anchor[:40])
        if i < 0:
            # the evidence was whitespace-normalised (squash): match it with flexible whitespace in the raw text
            words = squash(anchor)[:80].split(" ")
            pat = r"\s+".join(re.escape(w) for w in words if w)
            m = re.search(pat, unicodedata.normalize("NFC", text).translate(_QUOTES)) if pat else None
            i = m.start() if m else -1
        if i >= 0:
            if i - width // 2 <= lead:  # the evidence is near the top: one contiguous slice
                return text[:width + lead]
            s = i - width // 2
            return head + "\n[...]\n" + text[s:s + width]
    return text[:width + lead]


# ------------------------------------------------------------------ language data
LANG_NAME = dict(config.LANG_NAME)
LANG_NAME["ms"] = "Malay (Bahasa Melayu as written in Malaysia)"

COUNTRY_IN = {  # country name written in each question language
    "TH": {"th": "ประเทศไทย", "id": "Thailand", "vi": "Thái Lan", "ms": "Thailand", "fil": "Thailand", "en": "Thailand"},
    "ID": {"th": "อินโดนีเซีย", "id": "Indonesia", "vi": "Indonesia", "ms": "Indonesia", "fil": "Indonesia", "en": "Indonesia"},
    "VN": {"th": "เวียดนาม", "id": "Vietnam", "vi": "Việt Nam", "ms": "Vietnam", "fil": "Vietnam", "en": "Vietnam"},
    "MY": {"th": "มาเลเซีย", "id": "Malaysia", "vi": "Malaysia", "ms": "Malaysia", "fil": "Malaysia", "en": "Malaysia"},
    "BN": {"th": "บรูไน", "id": "Brunei", "vi": "Brunei", "ms": "Brunei", "fil": "Brunei", "en": "Brunei"},
    "PH": {"th": "ฟิลิปปินส์", "id": "Filipina", "vi": "Philippines", "ms": "Filipina", "fil": "Pilipinas", "en": "Philippines"},
}
COUNTRY_ALT = {  # other accepted spellings (script check for "country stated")
    "TH": ["Thai", "ไทย", "Tailandia", "Thái"], "ID": ["Indonesian"], "VN": ["Viet Nam", "Vietnamese", "Việt"],
    "MY": ["Malaysian", "Malaysiya"], "BN": ["Brunei Darussalam"],
    "PH": ["Philippine", "Filipino", "Pilipino", "Pinas", "Filipinas"],
}

# Words meaning "now / current / latest / this year" that make an answer time-dependent.
NOW_WORDS = {
    "th": ["ปัจจุบัน", "ขณะนี้", "ตอนนี้", "ล่าสุด", "ปีนี้", "เวลานี้", "ทุกวันนี้", "คนปัจจุบัน"],
    "id": ["sekarang", "saat ini", "kini", "terkini", "terbaru", "tahun ini", "dewasa ini", "masa kini",
           "sampai saat ini", "hingga kini"],
    "ms": ["sekarang", "kini", "terkini", "terbaru", "tahun ini", "pada masa ini", "masa kini", "dewasa ini",
           "setakat ini", "hingga kini", "pada waktu ini"],
    "vi": ["hiện nay", "hiện tại", "bây giờ", "ngày nay", "hiện giờ", "đương nhiệm", "mới nhất", "năm nay",
           "hiện đang", "gần đây nhất", "đương kim"],
    "fil": ["ngayon", "ngayong", "kasalukuyan", "kasalukuyang", "pinakabago", "pinakahuling", "sa ngayon"],
    "en": ["current", "currently", "now", "nowadays", "today", "latest", "this year", "at present", "presently",
           "incumbent", "most recent"],
}


def now_words_in(text: str, lang: str) -> list[str]:
    """Now/current words found in `text` (all five languages + English are checked)."""
    found = []
    low = unicodedata.normalize("NFC", text or "").casefold()
    for lg, words in NOW_WORDS.items():
        for w in words:
            wl = w.casefold()
            if re.search(r"[฀-๿]", w):
                if wl in low:
                    found.append(w)
            elif re.search(r"(?<![^\W_])" + re.escape(wl) + r"(?![^\W_])", low):
                found.append(w)
    # language-specific false friends: Malay/Indonesian 'kini' never ambiguous; Filipino 'ngayon' ok.
    return sorted(set(found))


# Interrogatives per language: a question with two of them is usually two questions in one
# ('Who wrote X, and where was he born?'), which the criteria (one answer, one hop per fact) reject.
QWORDS = {
    "th": ["ใคร", "อะไร", "ที่ไหน", "เมื่อไร", "เมื่อไหร่", "เท่าไร", "เท่าใด", "อย่างไร", "ทำไม", "ใด", "ไหน", "กี่"],
    "id": ["siapa", "apa", "apakah", "kapan", "di mana", "dimana", "berapa", "bagaimana", "mengapa", "mana"],
    "ms": ["siapa", "siapakah", "apa", "apakah", "bila", "bilakah", "di mana", "di manakah", "berapa",
           "berapakah", "bagaimana", "mengapa", "manakah"],
    "vi": ["ai", "gì", "nào", "bao nhiêu", "ở đâu", "khi nào", "bao giờ", "mấy", "tại sao"],
    "fil": ["sino", "ano", "kailan", "saan", "ilan", "ilang", "paano", "bakit", "alin", "magkano"],
    "en": ["who", "what", "when", "where", "which", "how many", "how much", "how", "why", "whom", "whose"],
}
ARTICLE_REFS = {
    "th": ["บทความนี้", "บทความ", "ข้างต้น", "ดังกล่าวข้างต้น"],
    "id": ["artikel ini", "menurut artikel", "dalam artikel", "teks ini", "di atas"],
    "ms": ["artikel ini", "menurut artikel", "dalam artikel", "teks ini", "di atas"],
    "vi": ["bài viết", "theo bài", "trong bài", "văn bản trên", "nêu trên"],
    "fil": ["artikulo", "sa itaas", "tekstong ito"],
    "en": ["the article", "this article", "the text", "the above", "this page"],
}


def _find_words(text: str, words) -> list[tuple[int, str]]:
    low = unicodedata.normalize("NFC", text or "").casefold()
    hits = []
    for w in sorted(words, key=len, reverse=True):
        wl = w.casefold()
        if re.search(r"[\u0E00-\u0E7F]", w):
            start = 0
            while True:
                i = low.find(wl, start)
                if i < 0:
                    break
                if not any(i < e and i + len(wl) > s for s, e, _ in hits):
                    hits.append((i, i + len(wl), w))
                start = i + len(wl)
        else:
            for m in re.finditer(r"(?<![^\W_])" + re.escape(wl) + r"(?![^\W_])", low):
                if not any(m.start() < e and m.end() > s for s, e, _ in hits):
                    hits.append((m.start(), m.end(), w))
    return [(s, w) for s, e, w in sorted(hits)]


CONJ = {"th": ["และ", "แล้ว"], "id": ["dan", "serta", ","], "ms": ["dan", "serta", ","], "vi": ["và", ","],
        "fil": ["at", ","], "en": ["and", ","]}
RELATIVE = {"fil": [r"kung\s+saan", r"kung\s+ano"], "id": [r"\byang\s+mana\b"], "ms": [r"\byang\s+mana\b"]}


def question_words(text: str, lang: str) -> list[str]:
    return [w for _, w in _find_words(text, QWORDS.get(lang, []))]


def compound_question(text: str, lang: str) -> list[str]:
    """Two interrogatives joined by a conjunction ('Who wrote X, and where was he born?'); returns the
    interrogatives found, or [] if the question is a single question. Relative uses ('kung saan') are ignored."""
    t = text or ""
    for pat in RELATIVE.get(lang, []):
        t = re.sub(pat, " ", t, flags=re.I)
    qs = _find_words(t, QWORDS.get(lang, []))
    if len(qs) < 2:
        return []
    low = unicodedata.normalize("NFC", t).casefold()
    conj_pos = []
    for c in CONJ.get(lang, []):
        if c == ",":
            conj_pos += [m.start() for m in re.finditer(",", low)]
        elif re.search(r"[\u0E00-\u0E7F]", c):
            conj_pos += [m.start() for m in re.finditer(re.escape(c), low)]
        else:
            conj_pos += [m.start() for m in re.finditer(r"(?<![^\W_])" + re.escape(c) + r"(?![^\W_])", low)]
    first, last = qs[0][0], qs[-1][0]
    return [w for _, w in qs] if any(first < p < last for p in conj_pos) else []


def article_refs(text: str, lang: str) -> list[str]:
    return [w for _, w in _find_words(text, ARTICLE_REFS.get(lang, []) + ARTICLE_REFS["en"])]


def strip_names(text: str, names: list[str]) -> str:
    out = text
    for n in sorted(names, key=len, reverse=True):
        if len(n) >= 3:
            out = re.sub(re.escape(n), " ", out, flags=re.IGNORECASE)
    return _WS.sub(" ", out).strip()


def jdump(o) -> str:
    return json.dumps(o, ensure_ascii=False, indent=1)


# ------------------------------------------------------------------ years_between convention
YEAR_PRECISIONS = ("year", "month", "day")


def years_between_gold(hops) -> int | None:
    """Gold answer of a `years_between` path or candidate: |year(date 2) - year(date 3)|, the difference of the
    two CALENDAR years (months and days do not count; a Thai Buddhist-era year gives the same difference).
    `hops` are the path's hops or the candidate's facts (both carry `value`; hops also `precision`). None when
    the op cannot use the path: not three hops, a date without year precision, or both dates in the same year."""
    if not hops or len(hops) != 3:
        return None
    years = []
    for h in hops[1:]:
        prec = h.get("precision")
        if prec is not None and prec not in YEAR_PRECISIONS:
            return None
        m = re.fullmatch(r"(\d{3,4})(?:-\d{2}(?:-\d{2})?)?", str(h.get("value") or "").strip())
        if not m:
            return None
        years.append(int(m.group(1)))
    if years[0] == years[1]:
        return None
    return abs(years[0] - years[1])


__all__ = ["stage_dir", "release_dir", "scale_parser", "log", "Corpus", "load_inputs", "write_report",
           "read_report", "squash", "excerpt", "LANG_NAME", "COUNTRY_IN", "NOW_WORDS", "now_words_in",
           "STAGE_CFG", "GEN_MODEL", "VERIFY_MODEL", "CB_MODEL", "norm", "read_jsonl", "write_jsonl",
           "strip_names", "jdump", "COUNTRY_ALT", "years_between_gold", "legacy_prompts"]


def legacy_prompts() -> bool:
    """SEA_PROMPTS_V1=1: the pilot's (2026-11-18) closed-book / grounded / grading prompts for years_between,
    before the calendar-year convention of 2026-11-25, so that the pilot's cached calls can be replayed."""
    return bool(os.environ.get("SEA_PROMPTS_V1"))
