"""Line reader: text, colour class and position for every line of a PDF.

Ported from notebook cell 3a (``clean_text``, ``colour_class``, ``read_pdf_lines``)
with these changes:

* takes an already-open ``pymupdf.Document`` (validation happens in ``archive``)
* also reports whether the document has any selectable text, so scanned PDFs
  can be reported as "unsupported format" instead of producing nothing.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict

ZERO_WIDTH = "​‌‍﻿"


def clean_text(t: str) -> str:
    """Remove zero-width characters and non-breaking spaces."""
    for ch in ZERO_WIDTH:
        t = t.replace(ch, "")
    return t.replace("\xa0", " ")


def colour_class(c: int) -> str:
    """Map an exact colour code to a simple class (any shade of red -> 'red')."""
    r, g, b = (c >> 16) & 255, (c >> 8) & 255, c & 255
    if r >= 170 and g < 110 and b < 110:
        return "red"
    if g > r + 30 and g > b + 30:
        return "green"
    if max(r, g, b) < 70:
        return "black"
    if b > r + 60 and b > g:
        return "blue"
    if abs(r - g) < 20 and abs(g - b) < 20:
        return "grey"
    return "other"


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip().lower()


def read_pdf_lines(doc):
    """Return ``(kept_lines, removed_header_lines, has_text)``.

    Each line is a dict with page, bbox (x0, y0, x1, y1), rel_y, text and spans
    (text, colour, font, bold). Rotated text (watermarks) is skipped. Lines that
    repeat in the top quarter of several pages (running headers) and bare page
    numbers at the bottom are removed.
    """
    lines = []
    has_text = False
    for pno, page in enumerate(doc, 1):
        height = page.rect.height or 1
        for block in page.get_text("dict", sort=True)["blocks"]:
            for ln in block.get("lines", []):
                if abs(ln.get("dir", (1, 0))[1]) > 0.01:  # rotated text = watermark
                    continue
                spans = []
                for s in ln["spans"]:
                    t = clean_text(s["text"])
                    if t.strip() and s["flags"] & 1 and spans:  # superscript: 2^12, not 212
                        st = t.strip()
                        t = "^" + (st if len(st) == 1 or st.isdigit() else f"({st})")
                    if t.strip():
                        spans.append({"text": t, "colour": colour_class(s["color"]),
                                      "font": s["font"], "bold": bool(s["flags"] & 16)})
                if not spans:
                    continue
                has_text = True
                text = re.sub(r"\s+", " ", "".join(s["text"] for s in spans)).strip()
                x0, y0, x1, y1 = ln["bbox"]
                lines.append({"page": pno, "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                              "rel_y": y0 / height, "text": text, "spans": spans})
    n_pages = len(doc)

    # Header = same text in the top 25% of several pages, at about its typical height
    positions = defaultdict(dict)
    for L in lines:
        if L["rel_y"] < 0.25:
            positions[norm(L["text"])].setdefault(L["page"], L["y0"])
    need = 2 if n_pages < 4 else math.ceil(n_pages / 2)
    headers = set()
    for t, pg in positions.items():
        if len(pg) >= need:
            med = statistics.median(pg.values())
            if sum(abs(y - med) < 25 for y in pg.values()) >= need:
                headers.add(t)

    kept, removed = [], []
    for L in lines:
        n = norm(L["text"])
        is_header = L["rel_y"] < 0.25 and n in headers
        is_page_no = L["rel_y"] > 0.92 and re.fullmatch(r"(page\s*)?\d+(\s*(of|/)\s*\d+)?", n)
        (removed if (is_header or is_page_no) else kept).append(L)
    return kept, removed, has_text
