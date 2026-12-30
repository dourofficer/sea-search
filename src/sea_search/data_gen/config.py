"""Shared constants and per-scale sizes for the SEA Queries v2 pipeline."""
from __future__ import annotations

from .io import MODELS

# ---------------------------------------------------------------- languages
LANGS = ["th", "id", "vi", "ms", "fil"]            # pipeline codes of the five target languages
XLANGS = ["en", "zh"]                              # extra languages for names and cross-checks
NAME_LANGS = LANGS + XLANGS                        # keys of names.jsonl `names`
WIKI_CODE = {"th": "th", "id": "id", "vi": "vi", "ms": "ms", "fil": "tl", "en": "en", "zh": "zh"}
FROM_WIKI_CODE = {v: k for k, v in WIKI_CODE.items()}
# Wikidata label/alias language codes that feed each pipeline language (first = preferred label)
WD_LABEL_LANGS = {
    "th": ["th"], "id": ["id"], "vi": ["vi"], "ms": ["ms", "ms-arab"], "fil": ["tl", "fil"],
    "en": ["en", "en-gb", "en-us"], "zh": ["zh", "zh-hans", "zh-cn", "zh-hant", "zh-tw", "zh-hk", "zh-my", "zh-sg"],
}
LANG_NAME = {"th": "Thai", "id": "Indonesian", "vi": "Vietnamese", "ms": "Malay (Malaysian)",
             "fil": "Filipino", "en": "English", "zh": "Chinese"}
# GlotLID label -> pipeline code; anything else maps to "other".
GLOTLID_MAP = {
    "tha_Thai": "th", "ind_Latn": "id", "vie_Latn": "vi",
    "zsm_Latn": "ms", "zlm_Latn": "ms", "msa_Latn": "ms",
    "fil_Latn": "fil", "tgl_Latn": "fil",
    "eng_Latn": "en",
    "cmn_Hani": "zh", "zho_Hani": "zh", "zho_Hans": "zh", "zho_Hant": "zh",
}
GLOTLID_MODEL = MODELS / "glotlid" / "model_v4.ftz"

# ---------------------------------------------------------------- countries
COUNTRIES = {"TH": "Q869", "ID": "Q252", "VN": "Q881", "MY": "Q833", "BN": "Q921", "PH": "Q928"}
COUNTRY_LANG = {"TH": "th", "ID": "id", "VN": "vi", "MY": "ms", "BN": "ms", "PH": "fil"}
LANG_COUNTRIES = {"th": ["TH"], "id": ["ID"], "vi": ["VN"], "ms": ["MY", "BN"], "fil": ["PH"]}
COUNTRY_NAME = {"TH": "Thailand", "ID": "Indonesia", "VN": "Vietnam", "MY": "Malaysia",
                "BN": "Brunei", "PH": "Philippines"}

# ---------------------------------------------------------------- entities / paths
TYPES = ["person", "place", "work", "organisation", "event", "culture"]
POPULARITY = ["head", "torso", "tail"]
TIERS = ["T1", "T2", "T3"]
OPS = {"T1": ["single"], "T2": ["bridge", "comparison"], "T3": ["chain", "temporal", "years_between"]}

# ---------------------------------------------------------------- models (S3-S8)
GEN_MODEL = "deepseek-v4.1-flash"       # generation, translation, closed-book reader
VERIFY_MODEL = "deepseek-v4-pro"        # verification
CLOSED_BOOK_MODEL = GEN_MODEL
LLM_CONCURRENCY = 6

# ---------------------------------------------------------------- sizes
# final native questions per language x tier. The design (wp1.1.md) says 50; the full build of 2026-11-25 targets 30
# per cell (450 native, x5 variants = 2,250), the size S2's full paths were built for (SCALES["full"]["paths_per_cell"]).
FINAL_PER_CELL = 30

SCALES = {
    "pilot": {
        # S1
        "seeds_per_lang_type": 60,          # target seeds per (language, type); split over head/torso/tail
        "sparql_limit_per_query": 400,      # rows requested per (country, type, popularity) query
        # S2
        "paths_per_cell": 40,               # target paths per (language, tier)
        "max_linked_per_seed": 8,           # linked entities fetched per seed (level 1)
        "max_linked_per_entity": 5,         # objects followed per level-1 entity (level 2)
        "fineweb_rows_per_lang": 150000,    # rows streamed from each FineWeb-2 subset
        "fineweb_max_hits_per_entity": 3,   # candidate web pages kept per entity before live re-fetch
        "web_fetch_budget_per_lang": 400,   # live re-fetches of web candidates per language
        "xref_langs": ["th", "id", "vi", "ms", "fil", "en", "zh"],
        # S3+ (owned by the S3-S8 agent; kept here so all sizes live in one place)
        "final_per_cell": 10,
    },
    "full": {
        "seeds_per_lang_type": 600,
        "sparql_limit_per_query": 3000,
        # paths per (language, tier) = ceil(30 final questions x common.FULL_RATIO[lang][tier] x 1.3 margin)
        # (sizing of 2026-11-25: test set of 30 per cell; FULL_RATIO as of that date); 3,969 paths in all
        "paths_per_cell": {"th": {"T1": 121, "T2": 250, "T3": 254}, "id": {"T1": 121, "T2": 281, "T3": 254},
                           "vi": {"T1": 231, "T2": 250, "T3": 254}, "ms": {"T1": 133, "T2": 250, "T3": 515},
                           "fil": {"T1": 141, "T2": 609, "T3": 305}},
        "max_linked_per_seed": 12,
        "max_linked_per_entity": 8,
        "fineweb_rows_per_lang": 2_000_000,
        "fineweb_max_hits_per_entity": 5,
        "web_fetch_budget_per_lang": 4000,
        "xref_langs": ["th", "id", "vi", "ms", "fil", "en", "zh"],
        "final_per_cell": FINAL_PER_CELL,
    },
}


def scale_cfg(scale: str) -> dict:
    return SCALES[scale]


# ---------------------------------------------------------------- LLM prices and reasoning (owner: S3-S8 agent)
# USD per 1M tokens, MEASURED on 2026-11-18 from billing-quota deltas around calibration batches
# (`python -m sea_v2.usage --calibrate --reasoning on|off`; raw data in
# notes/api-usage/sea-queries-v2/calibration/calibration_reasoning_{on,off}.json). NOT official proxy prices.
# Prices depend on the reasoning mode: pro output costs ~2x with thinking on. Reasoning tokens are billed as
# output. The reasoning-on pro batch may include a few concurrent probe calls (approximate, +-5%).
# The authoritative money figure of a run is the balance delta recorded in
# notes/api-usage/sea-queries-v2/<scale>/runs.jsonl.
LLM_PRICES = {
    "deepseek-v4.1-flash": {"input": 0.50, "cached_input": 0.0092, "output": 1.80,
                            "source": "measured 2026-11-18 (same with reasoning on and off), not official"},
    "deepseek-v4-pro": {"input": 2.00, "cached_input": 0.0699, "output": 6.00,
                        "source": "measured 2026-11-18 with reasoning off, not official",
                        "reasoning_on": {"input": 1.96, "cached_input": 0.0345, "output": 12.15,
                                         "source": "measured 2026-11-18 with reasoning on, approximate"}},
}

# Reasoning ("thinking") per step tag (longest prefix match in llm.reasoning_for; unknown tags: off).
# User decision 2026-11-18: reasoning OFF for every call in every stage, closed-book and grounded included.
# Values: "off" (= False; request body {"thinking": {"type": "disabled"}}), "low" (body {"reasoning_effort":
# "low"}), "default" (= True; nothing sent, the proxy's default: thinking on); see llm.reasoning_mode. The mode is
# part of the LLM cache key and of the usage ledger (`reasoning_on`, `reasoning`).
LLM_REASONING = {
    "s3.generate": False,
    "s4.closed_book_flash": False, "s4.closed_book_pro": False,
    # S4 step 3, per call kind: "s4.grounded" = grounded answer from all gold pages, "s4.loo" = the leave-one-out
    # calls. Optionally per op: "s4.grounded.<op>" / "s4.loo.<op>" (op of the candidate before any demotion, e.g.
    # "s4.grounded.years_between": "low") override the call-kind value. The answer-equivalence judges of these
    # calls have their own entries so that they do not follow the verifier's mode.
    "s4.grounded": False, "s4.loo": False,
    # User-approved 2026-11-25 after outputs/sea-queries-v2/exp_reasoning/report.md: reasoning "low" on the all-pages grounded
    # call for multi-hop ops only (grounded accuracy 59% -> 73%); leave-one-out and everything else stay off.
    "s4.grounded.bridge": "low", "s4.grounded.chain": "low", "s4.grounded.years_between": "low",
    "s4.grounded_judge": False, "s4.loo_judge": False,
    "s4.uniqueness": False, "s4.criteria": False,
    "s7.translate": False, "s7.back_translate": False, "s7.closed_book_flash": False, "s7.criteria": False,
    "judge": False,           # answer-equivalence judge (tags ending in _judge match their step prefix)
    "calibrate": True,        # price calibration needs output tokens; not part of the pipeline
}
