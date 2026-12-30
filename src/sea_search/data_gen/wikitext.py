"""Plain text from Wikipedia article HTML (prose only: no infobox, tables, navboxes, references)."""
from __future__ import annotations

import re

import lxml.html

EXTRACT_VERSION = 2  # bump when extract() changes: cached pages are re-extracted from their HTML

# Section headings after which the article body ends (references, links, see-also ...).
END_SECTIONS = {
    "references", "external links", "notes", "further reading", "see also", "bibliography", "sources",
    "footnotes", "citations",
    "อ้างอิง", "แหล่งข้อมูลอื่น", "ดูเพิ่ม", "เชิงอรรถ", "บรรณานุกรม", "หมายเหตุ", "แหล่งอ้างอิง", "ดูเพิ่มเติม",
    "referensi", "pranala luar", "lihat pula", "lihat juga", "catatan", "daftar pustaka", "bacaan lanjutan",
    "catatan kaki", "rujukan", "sumber", "tautan luar",
    "pautan luar", "nota", "bibliografi", "bacaan lanjut", "nota kaki",
    "tham khảo", "liên kết ngoài", "xem thêm", "chú thích", "ghi chú", "đọc thêm", "nguồn", "thư mục",
    "sanggunian", "mga sanggunian", "mga kawing panlabas", "panlabas na kawing", "tingnan din", "mga tala",
    "talasanggunian", "kawing panlabas", "mga panlabas na kawing", "mga talababa",
    "参考文献", "外部链接", "參考文獻", "外部連結", "参见", "參見", "注释", "註釋", "參考資料", "参考资料",
    "延伸阅读", "延伸閱讀", "脚注", "腳註", "注解", "註解", "相关条目", "相關條目",
}

DROP_XPATH = (
    ".//table | .//style | .//script | .//figure | .//sup[contains(@class,'reference')] "
    "| .//span[contains(@class,'mw-editsection')] | .//div[contains(@class,'hatnote')] "
    "| .//div[contains(@class,'navbox')] | .//div[contains(@class,'reflist')] "
    "| .//ol[contains(@class,'references')] | .//div[contains(@class,'thumb')] "
    "| .//div[contains(@class,'metadata')] | .//div[contains(@class,'ambox')] "
    "| .//*[@id='toc'] | .//div[contains(@class,'toc')] | .//div[contains(@class,'shortdescription')] "
    "| .//*[contains(@class,'noprint')] | .//*[@id='coordinates'] | .//div[contains(@class,'gallery')] "
    "| .//ul[contains(@class,'gallery')] | .//div[contains(@class,'mw-references-wrap')] "
    "| .//div[contains(@class,'sistersitebox')] | .//div[contains(@class,'infobox')] "
    "| .//span[contains(@class,'mw-cite-backlink')] | .//div[contains(@class,'portal')] "
    "| .//link | .//sup[contains(@class,'noprint')] | .//span[contains(@class,'reference-accessdate')] "
    "| .//div[contains(@class,'side-box')] | .//div[contains(@class,'mbox')] | .//div[@role='note'] "
    "| .//div[contains(@class,'mw-heading')]//span[contains(@class,'mw-editsection')]"
)

BLOCK = {"p", "li", "dd", "dt", "h2", "h3", "h4", "h5", "h6", "pre"}
CONTAINER = {"div", "section", "ul", "ol", "dl", "blockquote", "center", "span"}
_WS = re.compile(r"[ \t ​]+")


def _heading_text(el) -> str:
    return _WS.sub(" ", el.text_content()).strip().rstrip(":").strip()


def extract(html: str, wiki: str = "") -> dict:
    """Return {"text": plain article text}. Headings become their own lines."""
    doc = lxml.html.fromstring(html)
    roots = doc.xpath("//div[@id='mw-content-text']//div[contains(@class,'mw-parser-output')]")
    if not roots:
        return {"text": ""}
    root = roots[0]
    for el in root.xpath(DROP_XPATH):
        if el.getparent() is not None:
            el.drop_tree()  # keeps the element's tail text
    lines: list[str] = []
    stop = False

    def walk(el):
        nonlocal stop
        for ch in el:
            if stop:
                return
            tag = ch.tag if isinstance(ch.tag, str) else ""
            cls = ch.get("class") or ""
            if tag == "div" and "mw-heading" in cls:
                hs = [h for h in ch if isinstance(h.tag, str) and h.tag in ("h2", "h3", "h4", "h5", "h6")]
                if hs:
                    ht = _heading_text(hs[0])
                    if hs[0].tag == "h2" and ht.casefold() in END_SECTIONS:
                        stop = True
                        return
                    if ht:
                        lines.append(ht)
                continue
            if tag in ("h2", "h3", "h4", "h5", "h6"):
                ht = _heading_text(ch)
                if tag == "h2" and ht.casefold() in END_SECTIONS:
                    stop = True
                    return
                if ht:
                    lines.append(ht)
                continue
            if tag in BLOCK:
                # nested lists inside a list item: emit the item's own text, then recurse
                nested = [x for x in ch if isinstance(x.tag, str) and x.tag in ("ul", "ol", "dl")]
                for x in nested:
                    x.drop_tree()
                t = _WS.sub(" ", ch.text_content()).strip()
                if t:
                    lines.append(t)
                for x in nested:
                    walk(x)
                continue
            if tag in CONTAINER:
                walk(ch)

    walk(root)
    text = "\n".join(l for l in lines if l)
    text = re.sub(r"\[\s*(?:\d+|[a-z]|note \d+|cần dẫn nguồn|ต้องการอ้างอิง|perlu rujukan|rujukan\?)\s*\]", "", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return {"text": text.strip()}
