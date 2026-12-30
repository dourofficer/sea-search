"""Language identification with GlotLID (tells Malay from Indonesian).

`detect(text) -> (lang, score)` with lang in `th id vi ms fil en zh` or `other`.
"""
from __future__ import annotations

import re
import threading
from collections import defaultdict

from .config import GLOTLID_MAP, GLOTLID_MODEL

_model = None
_lock = threading.Lock()
_WS = re.compile(r"\s+")


def _load():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                import fasttext
                fasttext.FastText.eprint = lambda *a, **k: None  # silence load warning
                _model = fasttext.load_model(str(GLOTLID_MODEL))
    return _model


def raw_predict(text: str, k: int = 3) -> list[tuple[str, float]]:
    """Top-k raw GlotLID labels (e.g. `zsm_Latn`) with probabilities."""
    text = _WS.sub(" ", text or "").strip()
    if not text:
        return []
    labels, probs = _load().predict(text, k=k)
    return [(lab.replace("__label__", ""), float(p)) for lab, p in zip(labels, probs)]


def _map(label: str) -> str:
    return GLOTLID_MAP.get(label, "other")


def detect(text: str, max_chars: int = 20000) -> tuple[str, float]:
    """Detect the language of `text`.

    Short texts (< 600 chars) are classified in one pass. Longer texts are split into
    chunks of ~500 chars; each chunk votes with its probability weighted by its length,
    and the score is the winning language's share of the total weight. This is more
    robust than one pass on a page that mixes boilerplate (often English) with content.
    """
    text = _WS.sub(" ", text or "").strip()[:max_chars]
    if not text:
        return ("other", 0.0)
    if len(text) < 600:
        pred = raw_predict(text, k=1)
        return (_map(pred[0][0]), round(pred[0][1], 4)) if pred else ("other", 0.0)
    chunks, cur = [], []
    n = 0
    for tok in text.split(" "):
        cur.append(tok)
        n += len(tok) + 1
        if n >= 500:
            chunks.append(" ".join(cur))
            cur, n = [], 0
    if cur and (n >= 100 or not chunks):
        chunks.append(" ".join(cur))
    weights: dict[str, float] = defaultdict(float)
    total = 0.0
    for c in chunks:
        pred = raw_predict(c, k=1)
        if not pred:
            continue
        w = len(c)
        weights[_map(pred[0][0])] += w * pred[0][1]
        total += w
    if not total:
        return ("other", 0.0)
    lang = max(weights, key=weights.get)
    return (lang, round(weights[lang] / total, 4))
