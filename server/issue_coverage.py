"""Explicit series inventories and edition-specific issue start pages."""
import re

from flask import make_response
from werkzeug.exceptions import NotFound
from server.shelves import ShelfError, _segment, _display_entry


def known_numbers(expression):
    if not isinstance(expression, str) or len(expression) > 16000:
        raise ShelfError("请输入已知系列的期号")
    if not expression.strip():
        return []
    result = set()
    for part in re.split(r"[,，、]", expression.strip()):
        match = re.fullmatch(r"\s*([0-9]{1,5})(?:\s*[-–—]\s*([0-9]{1,5}))?\s*", part)
        if not match:
            raise ShelfError("期号请写成 1–6 或 1、3、5–8")
        start = int(match[1])
        end = int(match[2] or start)
        if start > end or end - start >= 2000:
            raise ShelfError("请输入正序的非负整数期号，每个系列最多 2000 期")
        result.update(range(start, end + 1))
        if len(result) > 2000:
            raise ShelfError("每个系列最多 2000 期")
    return sorted(result)


def series(members):
    return sorted({n for row in members.values() for n in row.get("known_issues", [])})


def share_catalog(members, known):
    if len(known) > 2000:
        raise ShelfError("关联后系列超过 2000 期")
    for row in members.values():
        if known:
            row["known_issues"] = known
        else:
            row.pop("known_issues", None)


def report(revision, members, ident):
    known = series(members)
    confirmed, review = set(), set()
    editions = []
    for key, row in members.items():
        mappings = sorted(row.get("issue_starts", {}).values(), key=lambda m: m["issue"])
        if row["owned"]:
            for item in mappings:
                (review if item["evidence"] == "pending" else confirmed).add(item["issue"])
        editions.append(dict(source=row["source"], key=row["key"], local=_display_entry(row)["local"],
                             title=row["title"], label=row["label"],
                             owned=row["owned"], current=key == ident, mappings=mappings))
    return dict(revision=revision, known=known, editions=editions,
                missing=sorted(set(known) - confirmed - review), review=sorted(review - confirmed))


def chapters(row):
    from server.manga_api import api_manga_detail
    try:
        response = make_response(api_manga_detail(row["source"], row["key"], local_catalog=True))
    except NotFound:
        return []
    if response.status_code == 404:
        return []
    if response.status_code != 200:
        raise ShelfError("无法读取该副本的本地目录，请检查下载", response.status_code)
    data = response.get_json()
    return [dict(id=ch["id"], label=ch.get("name") or ch["id"])
            for ch in [*data.get("volumes", []), *data.get("chapters", [])] if ch.get("id")]


def locate(row, chapter, page):
    from server.manga_api import _offline_page_urls
    hits = [(i, ch) for i, ch in enumerate(chapters(row)) if ch["id"] == chapter]
    if len(hits) != 1 or page not in {n for n, _ in _offline_page_urls(row["source"], row["key"], chapter, True)}:
        raise ShelfError("此副本的本地章节或原页不可读，请检查下载或修改收录位置", 409)
    index, ch = hits[0]
    return dict(source=row["source"], key=row["key"], title=row["title"], chapter_id=chapter,
                label=ch["label"], index=index, page=page)


def update(data, members, ident):
    action = data.get("action")
    if action == "catalog":
        known = known_numbers(data.get("numbers"))
        if any(m["issue"] not in known for row in members.values() for m in row.get("issue_starts", {}).values()):
            raise ShelfError("要移出的期号仍有收录记录，请先移除对应记录", 409)
        share_catalog(members, known)
        return
    number = data.get("issue")
    if type(number) is not int or number not in series(members):
        raise ShelfError("请选择已知系列内的期号")
    row = members[ident]
    if action == "remove":
        row.get("issue_starts", {}).pop(str(number), None)
        return
    evidence = data.get("evidence")
    if action != "map" or evidence not in ("reader", "publisher", "pending"):
        raise ShelfError("请选择收录依据")
    citation = data.get("citation", "")
    if not isinstance(citation, str) or len(citation) > 500 or (evidence == "publisher" and not citation.strip()):
        raise ShelfError("请注明出版社目录的名称、页码或网址，限 500 字")
    chapter, page = data.get("chapter_id", ""), data.get("page")
    if chapter:
        chapter = _segment(chapter)
        if type(page) is not int or page < 1:
            raise ShelfError("请输入本期在该章的起始原页码")
        locate(row, chapter, page)
    elif chapter != "" or page is not None:
        raise ShelfError("请先选择本地章节")
    row.setdefault("issue_starts", {})[str(number)] = dict(issue=number, evidence=evidence,
        citation=citation.strip() if evidence == "publisher" else "", chapter_id=chapter, page=page)
