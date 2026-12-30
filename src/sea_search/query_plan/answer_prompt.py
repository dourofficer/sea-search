"""Answer prompt renderer using the bundled deepseek_answer.txt template."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from urllib.parse import urlsplit

TEMPLATE = Path(__file__).resolve().parent / "prompts" / "deepseek_answer.txt"
TZ = dt.timezone(dt.timedelta(hours=7))
NOW = dt.datetime(2026, 11, 26, 12, 0, 0, tzinfo=TZ)
DEVICE = {"DEVICE_TYPE": "phone", "DEVICE_NAME": "HUAWEI Mate X7", "OPERATING_SYSTEM": "EmotionUI_15.0.0"}
COUNTRY = {
    "TH": "Thailand", "ID": "Indonesia", "MY": "Malaysia", "BN": "Brunei",
    "PH": "Philippines", "VN": "Vietnam",
}
SYSTEM_LANGUAGE = {
    "th": "ไทย", "id": "Bahasa Indonesia", "ms": "Bahasa Melayu",
    "fil": "Filipino", "en": "English", "vi": "Tiếng Việt",
}
NO_RESULTS = "No search results were retrieved."
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _load_blocks() -> tuple[str, str]:
    text = TEMPLATE.read_text("utf-8")
    sys_m = re.search(r"^## System\n\n```text\n(.*?)\n```\n", text, re.S | re.M)
    usr_m = re.search(r"^## User\n\n```text\n(.*?)\n```", text, re.S | re.M)
    if not sys_m or not usr_m:
        raise ValueError(f"Could not parse System/User blocks from {TEMPLATE}")
    return sys_m.group(1), usr_m.group(1)


SYSTEM_TEMPLATE, USER_TEMPLATE = _load_blocks()


def fill(template: str, values: dict[str, str]) -> str:
    """Replace every {{NAME}} placeholder in one pass."""
    names = set(re.findall(r"\{\{([A-Z_]+)\}\}", template))
    missing = names - set(values)
    if missing:
        raise ValueError(f"unfilled placeholders {sorted(missing)}")
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: values[m.group(1)], template)


def query_datetime(now: dt.datetime = NOW) -> str:
    off = now.utcoffset() or dt.timedelta(0)
    h, m = divmod(int(off.total_seconds()) // 60, 60)
    sign = "+" if off >= dt.timedelta(0) else "-"
    return f"{now:%Y-%m-%d %H:%M:%S} UTC{sign}{abs(h):02d}:{m:02d}, {now:%A}"


def calendar_reference(now: dt.datetime = NOW) -> str:
    today = now.date()
    monday = today - dt.timedelta(days=today.weekday())
    lines = []
    for w, label in ((-1, "Last Week"), (0, "This Week"), (1, "Next Week")):
        for i in range(7):
            day = monday + dt.timedelta(days=7 * w + i)
            if day == today:
                lines.append(f"Today: {day:%Y-%m-%d} ({DAYS[i]}, past above, future below)")
            else:
                lines.append(f"{label} {DAYS[i]}: {day:%Y-%m-%d}")
    return "\n".join(lines)


def _clean_field(x) -> str:
    x = (x or "").strip() if isinstance(x, str) else x
    return x if x else "Unknown"


def result_line(i: int, doc: dict) -> str:
    host = urlsplit(doc.get("url") or "").netloc.lower()
    return (
        f"[{i}]Webpage Title: {_clean_field(doc.get('title'))}|||Publish Time (report date, not event date): "
        f"Unknown|||Category: Unknown|||Website Name: Unknown|||Website Domain: {_clean_field(host)}|||"
        f"Content: {doc.get('text') or ''}"
    )


def system_message(country: str, lang: str) -> str:
    return fill(SYSTEM_TEMPLATE, {
        "RESIDENCE_REGION": COUNTRY[country],
        "CURRENT_LOCATION": COUNTRY[country],
        **DEVICE,
        "SYSTEM_LANGUAGE": SYSTEM_LANGUAGE[lang],
    })


def user_message(question: str, search_queries: list[str], docs: list[dict]) -> str:
    results = "\n".join(result_line(i + 1, d) for i, d in enumerate(docs)) if docs else NO_RESULTS
    return fill(USER_TEMPLATE, {
        "SEARCH_QUERIES": "\n".join(search_queries),
        "WEB_SEARCH_RESULTS": results,
        "QUERY_DATETIME": query_datetime(),
        "CALENDAR_REFERENCE": calendar_reference(),
        "CURRENT_QUERY": question,
    })


def answer_messages(country: str, lang: str, question: str, search_queries: list[str], docs: list[dict]) -> list[dict]:
    return [
        {"role": "system", "content": system_message(country, lang)},
        {"role": "user", "content": user_message(question, search_queries, docs)},
    ]
