"""Name table (names.jsonl) access and name matching.

Row format: {"qid": "Q..", "names": {"th": [label, alias, ...], ..., "en": [], "zh": []}, "native": [...]}
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from .config import NAME_LANGS
from .io import iter_jsonl

_THAI = re.compile(r"[฀-๿]")
_CJK = re.compile(r"[぀-ヿ㐀-鿿豈-﫿]")
# Latin/Greek/Cyrillic combining marks only: Thai vowel and tone marks are kept.
_COMB = re.compile("[̀-ͯ᪰-᫿᷀-᷿⃐-⃿︠-︯]")
_PUNCT_TO_SPACE = re.compile(r"[\s\-‐‑‒–—_/·・,.:;!?\"'“”‘’«»()\[\]{}|、，。：；！？（）「」『』《》〈〉]+")
_SPECIAL = str.maketrans({"đ": "d", "Đ": "d", "ð": "d", "ø": "o", "ł": "l", "ß": "ss", "æ": "ae", "œ": "oe"})


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).translate(_SPECIAL).casefold()
    s = unicodedata.normalize("NFC", _COMB.sub("", unicodedata.normalize("NFD", s)))
    return _PUNCT_TO_SPACE.sub(" ", s).strip()


@lru_cache(maxsize=500_000)
def _norm_cached(s: str) -> str:
    return _norm(s)


def norm(s: str) -> str:
    """Case-, diacritic- and punctuation-insensitive form used for all name matching.

    Latin diacritics are removed (Vietnamese "Hà Nội" == "ha noi"); Thai marks are kept
    because they are part of the spelling. Punctuation and whitespace runs become one space.
    """
    if not s:
        return ""
    return _norm_cached(s) if len(s) <= 256 else _norm(s)


def light_norm(s: str) -> str:
    """Case- and punctuation-insensitive, diacritics kept (Vietnamese keyword matching)."""
    if not s:
        return ""
    s = unicodedata.normalize("NFC", unicodedata.normalize("NFKC", s).casefold())
    return _PUNCT_TO_SPACE.sub(" ", s).strip()


def norm_map(text: str) -> tuple[str, list[int]]:
    """`norm(text)` computed per character, with idx[i] = offset in `text` of normalised char i.

    Used to map a match in the normalised text back to the original text.
    """
    out: list[str] = []
    idx: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        n = _char_norm(ch)
        for c in n:
            if c == " ":
                if prev_space:
                    continue
                prev_space = True
            else:
                prev_space = False
            out.append(c)
            idx.append(i)
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


@lru_cache(maxsize=100_000)
def _char_norm(ch: str) -> str:
    s = unicodedata.normalize("NFKC", ch).translate(_SPECIAL).casefold()
    s = unicodedata.normalize("NFC", _COMB.sub("", unicodedata.normalize("NFD", s)))
    return _PUNCT_TO_SPACE.sub(" ", s)


def is_word_script(n: str) -> bool:
    """True if the name should be matched on word boundaries (no Thai/CJK characters)."""
    return not (_THAI.search(n) or _CJK.search(n))


def min_len_ok(n: str) -> bool:
    """Reject names too short to be matched safely (normalised form)."""
    if _CJK.search(n):
        return len(n) >= 2
    if _THAI.search(n):
        return len(n.replace(" ", "")) >= 4  # e.g. nicknames like "ดำ" (black) are common words
    return len(n.replace(" ", "")) >= 3


def find_spans(norm_text: str, name: str) -> list[tuple[int, int]]:
    """Spans of normalised `name` in already-normalised `norm_text` (word-bounded for Latin)."""
    n = norm(name)
    if not n or not min_len_ok(n):
        return []
    if is_word_script(n):
        pat = re.compile(r"(?<![^\W_])" + re.escape(n) + r"(?![^\W_])")
        return [m.span() for m in pat.finditer(norm_text)]
    out, start = [], 0
    while True:
        i = norm_text.find(n, start)
        if i < 0:
            return out
        out.append((i, i + len(n)))
        start = i + 1


def contains(norm_text: str, name: str) -> bool:
    """True if `name` (raw) occurs in already-normalised `norm_text`."""
    return bool(find_spans(norm_text, name))


class NameTable:
    def __init__(self, rows: dict[str, dict] | None = None):
        self.rows: dict[str, dict] = rows or {}

    # ------------------------------------------------------------ construction
    @classmethod
    def load(cls, path) -> "NameTable":
        rows = {}
        if Path(path).exists():
            for r in iter_jsonl(path):
                rows[r["qid"]] = r
        return cls(rows)

    @classmethod
    def from_rows(cls, rows) -> "NameTable":
        return cls({r["qid"]: r for r in rows})

    def __contains__(self, qid: str) -> bool:
        return qid in self.rows

    def __len__(self) -> int:
        return len(self.rows)

    def qids(self) -> list[str]:
        return list(self.rows)

    # ------------------------------------------------------------ lookup
    def names(self, qid: str, lang: str | None = None) -> list[str]:
        """Names of `qid` in `lang` (label first, then aliases); all languages + native if lang is None."""
        r = self.rows.get(qid)
        if not r:
            return []
        if lang is not None:
            return list(r.get("names", {}).get(lang, []))
        out, seen = [], set()
        for lg in NAME_LANGS:
            for n in r.get("names", {}).get(lg, []):
                if n not in seen:
                    seen.add(n)
                    out.append(n)
        for n in r.get("native", []):
            if n not in seen:
                seen.add(n)
                out.append(n)
        return out

    def all_names(self, qid: str) -> set[str]:
        return set(self.names(qid))

    def native(self, qid: str) -> list[str]:
        r = self.rows.get(qid)
        return list(r.get("native", [])) if r else []

    def best(self, qid: str, lang: str) -> str | None:
        """The label of `qid` in `lang`, or None if the entity has no name in that language."""
        ns = self.names(qid, lang)
        return ns[0] if ns else None

    # ------------------------------------------------------------ matching
    def find_in(self, text: str, qids) -> list[tuple[str, str]]:
        """Names of the given entities that occur in `text`, in any script.

        Matching is case-, diacritic- and punctuation-insensitive; names in Latin script must
        match on word boundaries, Thai/CJK names as substrings. Names shorter than 3 characters
        (Thai: 4, CJK: 2; normalised form) are ignored. Returns [(qid, name)] with the raw name as stored in the table.
        """
        nt = norm(text)
        out = []
        for q in qids:
            for n in self.names(q):
                if contains(nt, n):
                    out.append((q, n))
        return out
