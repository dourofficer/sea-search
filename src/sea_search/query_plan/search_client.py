"""Internal search-gpt HTTP client (signed HMAC-SHA256 requests over iSecsp VPN).

Environment variables:
- GPT_SEARCH_SIGN_KEY:    HMAC signing key (required)
- GPT_SEARCH_ENDPOINT:    override endpoint URL (default: http://10.50.226.156:8443/search-gpt)
- GPT_SEARCH_SN_PREFIX:   optional request serial prefix (default: api-tools-)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from urllib.parse import urlparse

import requests

DEFAULT_ENDPOINT = "http://10.50.226.156:8443/search-gpt"

SUPPORTED_LANGUAGE_CODES = (
    "en_GB", "es_ES", "fr_FR", "de_DE", "it_IT", "pl_PL", "ms_MY", "en_US",
    "ar_SA", "es_MX", "ru_RU", "zh_CN", "zh_HK", "zh_TW", "id_ID", "ar_AE",
    "ar_KW", "ar_OM", "ar_QA", "ar_IQ", "es_AR", "es_CO", "es_PE", "es_CL",
    "es_CR", "th_TH", "tl_PH",
)
SUPPORTED_COUNTRY_CODES = (
    "GB", "ES", "FR", "DE", "IT", "PL", "MY", "US", "SA", "MX", "RU", "CN",
    "HK", "TW", "ID", "AE", "KW", "OM", "QA", "IQ", "CO", "PE", "CL", "CR",
    "TH", "MO", "SG", "PH", "KH", "LA", "ZA", "MU", "MN", "BY",
)
SUPPORTED_LANGUAGES = {code.split("_", 1)[0] for code in SUPPORTED_LANGUAGE_CODES}
SUPPORTED_REGIONS = {code.lower() for code in SUPPORTED_COUNTRY_CODES}

BOX_IDS = (
    "108 1801 1311 109 200 9003 9007 2601 2602 11004 1200 1221 1260 1430 1002 "
    "1000 1001 1112 1113 1114 105 1301 1448 1449 1012 1014 1013 1011 2100 2102 "
    "2103 1211 1230 1310 1250 8620 8621 8622 8628 1051 4451 1053 8400 8401 8402 "
    "8410 8411 1900044 1900045 1900046 1900015 1900011 1900071 1900006 1900070 "
    "1900013 1900040 1900023 9995 7720 7721 7722 7723 7724 1900043 2602 9010"
).split()


def endpoint() -> str:
    return os.environ.get("GPT_SEARCH_ENDPOINT", "").strip() or DEFAULT_ENDPOINT


def normalize_search_lang(value: str) -> str:
    code = value.split("_", 1)[0].lower()
    code = "tl" if code == "fil" else code
    if code not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language: {value}")
    return code


def build_body(query: str, language: str, sregion: str, max_candidates: int) -> dict:
    return {
        "query": query,
        "lang": language,
        "sregion": sregion,
        "sn": os.environ.get("GPT_SEARCH_SN_PREFIX", "api-tools-") + uuid.uuid4().hex,
        "from": "CC002600",
        "need_box_ids": BOX_IDS,
        "device": {"vendor": "HUAWEI"},
        "extra_info": {
            "skip_cache": True,
            "need_full_page": True,
            "long_content": "true",
            "max_candidates_number": max_candidates,
        },
    }


def signed_headers(payload: str, url: str, key: str) -> dict[str, str]:
    timestamp = str(int(time.time() * 1000))
    path = urlparse(url).path
    message = f"timestamp={timestamp}&url={path}&body={payload}"
    signature = hmac.new(key.encode(), message.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"timestamp": timestamp, "Authorization": signature, "Content-Type": "application/json"}


def search(query: str, *, lang: str, region: str, count: int = 5, timeout: float = 60.0) -> list[dict]:
    """Execute one signed search-gpt request and return webreader_candidates."""
    if not query.strip():
        raise ValueError("Query must not be blank.")
    lang = normalize_search_lang(lang)
    region = region.lower()
    if region not in SUPPORTED_REGIONS:
        raise ValueError(f"Unsupported region: {region}")
    if count <= 0 or timeout <= 0:
        raise ValueError("Count and timeout must be positive.")
    key = os.environ.get("GPT_SEARCH_SIGN_KEY", "").strip()
    if not key:
        raise ValueError("Set GPT_SEARCH_SIGN_KEY before calling search-gpt.")

    url = endpoint()
    body = build_body(query, lang, region, count)
    payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    headers = signed_headers(payload, url, key)
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(url, headers=headers, data=payload.encode("utf-8"), timeout=timeout)
    except requests.RequestException as exc:
        raise RuntimeError(f"search-gpt request failed ({type(exc).__name__}). Check VPN.") from None
    if not response.ok:
        raise RuntimeError(f"search-gpt returned HTTP {response.status_code}.")
    try:
        data = json.loads(response.text.replace(key, "[REDACTED]"))
        candidates = data["results"]["webreader_candidates"]
    except (ValueError, TypeError, KeyError):
        raise RuntimeError("Missing results.webreader_candidates in the search-gpt response.") from None
    if not isinstance(candidates, list) or any(not isinstance(item, dict) for item in candidates):
        raise RuntimeError("Expected a list of web candidates from search-gpt.")
    return candidates
