"""Find original text and its ink area on the visible, rotated PDF page."""

import json
import math
import re
from contextlib import closing
from itertools import islice

from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LAParams, LTChar, LTContainer, LTTextBox, LTTextLine
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser

PAGE_BATCH = 16
HIT_BATCH = 48


def _boxes(node):
    if isinstance(node, (LTTextBox, LTTextLine)):
        yield node
    elif isinstance(node, LTContainer):
        for child in node:
            yield from _boxes(child)


def _visible_box(page, rect, rotation):
    # Layout is in unrotated MediaBox space; the reader renders the CropBox.
    mx, my, mr, mt = page.mediabox
    cx, cy, cr, ct = page.cropbox
    left, bottom, right, top = max(mx, cx), max(my, cy), min(mr, cr), min(mt, ct)
    if right <= left or top <= bottom:
        return None
    x0, y0, x1, y1 = rect
    x0, x1 = [(x + mx - left) / (right - left) for x in (x0, x1)]
    y0, y1 = [(top - y - my) / (top - bottom) for y in (y1, y0)]
    if rotation == 90:
        x0, y0, x1, y1 = 1 - y1, x0, 1 - y0, x1
    elif rotation == 180:
        x0, y0, x1, y1 = 1 - x1, 1 - y1, 1 - x0, 1 - y0
    elif rotation == 270:
        x0, y0, x1, y1 = y0, 1 - x1, y1, 1 - x0
    if not all(map(math.isfinite, (x0, y0, x1, y1))):
        return None
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(1, x1), min(1, y1)
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _block_text(block, page, rotation):
    text, glyphs = [], []
    lines = [block] if isinstance(block, LTTextLine) else block
    for line_no, line in enumerate(lines):
        for item in line:
            value = item.get_text()
            rect = None
            if isinstance(item, LTChar):
                rect = _visible_box(page, item.bbox, rotation)
                if not rect or value.startswith("(cid:"):
                    # An invisible or unmapped glyph must not join adjacent words.
                    value, rect = "\0", None
            text.append(value)
            glyphs.extend([(line_no, rect)] * len(value))
    return "".join(text), glyphs


def _rects(glyphs):
    lines = {}
    for line, rect in glyphs:
        if rect is not None:
            if line in lines:
                a, b, c, d = lines[line]
                rect = (
                    min(a, rect[0]),
                    min(b, rect[1]),
                    max(c, rect[2]),
                    max(d, rect[3]),
                )
            lines[line] = rect
    return list(lines.values())


def _han(char):
    return "\u3400" <= char <= "\u9fff" or "\U00020000" <= char <= "\U000323af"


def _pattern(query):
    parts = []
    previous = ""
    for char in " ".join(query.split()):
        if previous and _han(previous) and _han(char):
            # A Chinese word may continue on the next physical line in the same column.
            parts.append(r"\n?")
        parts.append(r"\s+" if char == " " else re.escape(char))
        previous = char
    return re.compile("".join(parts), re.IGNORECASE)


def search(path, query, page, offset, total):
    if (
        not isinstance(query, str)
        or not query.strip()
        or len(query) > 200
        or "\0" in query
    ):
        raise ValueError("请输入 1 至 200 字的搜索内容")
    if not 1 <= page <= total or offset < 0:
        raise ValueError("检索位置无效")
    # A space can span a soft line break inside ONE text block, never two columns.
    pattern = _pattern(query)
    hits, missing = [], []
    last = min(total, page + PAGE_BATCH - 1)
    with open(path, "rb") as stream:
        document = PDFDocument(PDFParser(stream))
        if not document.is_extractable:
            raise ValueError("这份 PDF 限制文字提取")
        resources = PDFResourceManager()
        with closing(
            PDFPageAggregator(
                resources, laparams=LAParams(all_texts=True, detect_vertical=True)
            )
        ) as device:
            interpreter = PDFPageInterpreter(resources, device)
            number = page - 1
            for number, physical in enumerate(
                islice(PDFPage.create_pages(document), page - 1, last), page
            ):
                rotation = physical.rotate % 360
                physical.rotate = 0
                interpreter.process_page(physical)
                has_text = False
                found = 0
                for block in _boxes(device.get_result()):
                    text, glyphs = _block_text(block, physical, rotation)
                    if text.replace("\0", "").strip():
                        has_text = True
                    for match in pattern.finditer(text):
                        rects = _rects(glyphs[match.start() : match.end()])
                        if not rects:
                            continue
                        found += 1
                        if number == page and found <= offset:
                            continue
                        if len(hits) == HIT_BATCH:
                            return {
                                "hits": hits,
                                "unavailable": missing,
                                "next": [number, found - 1],
                            }
                        before = text[max(0, match.start() - 24) : match.start()].split(
                            "\0"
                        )[-1]
                        after = text[match.end() : match.end() + 24].split("\0")[0]
                        hits.append(
                            {
                                "page": number,
                                "text": match.group(),
                                "rects": rects,
                                "excerpt": (before + match.group() + after).strip(),
                            }
                        )
                if not has_text:
                    missing.append(number)
            if number != last:
                raise ValueError("PDF 页数与导入时不符")
    return {
        "hits": hits,
        "unavailable": missing,
        "next": [last + 1, 0] if last < total else None,
    }


def search_json(path, query, page, offset, total):
    return json.dumps(search(path, query, page, offset, total), ensure_ascii=False)
