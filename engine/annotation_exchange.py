"""Readest v1 EPUB highlights. Everything is checked against the selected local original."""
import hashlib
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property

from . import annotation_topics
from . import epub_annotation_ranges as ranges
from . import novel_annotations as marks
from . import novel_locations as loc

FORMAT = "readest-annotations"
LIMIT = 200
COLORS = {"yellow": "yellow", "green": "green", "blue": "blue", "rose": "red"}
FROM_COLOR = {value: key for key, value in COLORS.items()}
LOCAL_ID = re.compile(r"wn1\.([a-f0-9]{64})\.([a-f0-9]{32})\.([a-f0-9]{64})")
ENVELOPE = {"$format", "version", "exportedAt", "book", "annotations", "location", "progress"}
BOOK_FIELDS = {"title", "author", "hash", "metaHash", "format"}
ENTRY = {"id", "type", "text", "note", "cfi", "color", "style", "createdAt", "updatedAt"}


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _book(directory, state):
    original = directory / "original.epub"
    imp = state.get("local_import", {})
    if imp.get("format") != "epub" or original.is_symlink() or not original.is_file():
        raise loc.LocationError("请选择保有原件的本地 EPUB", 409)
    with original.open("rb") as stream:
        digest = hashlib.sha256()
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
        sha = digest.hexdigest()
        if sha != imp.get("sha256"):
            raise loc.LocationError("原件与书库版本不符", 409)
        # Readest partialMD5: 1 KiB at 0, 1 KiB, 4 KiB, 16 KiB, ...
        partial = hashlib.md5(usedforsecurity=False)
        for start in [0] + [1024 << (2 * n) for n in range(11)]:
            stream.seek(start)
            chunk = stream.read(1024)
            if not chunk:
                break
            partial.update(chunk)
    return original, sha, partial.hexdigest()


def export(directory, state, refs, include_notes):
    if not isinstance(refs, list) or len(refs) > LIMIT:
        raise loc.LocationError("每次请选择 1 至 200 条划线")
    original, sha, partial = _book(directory, state)
    selected = marks.export(directory, state, refs, include_notes)
    pending = defaultdict(list)
    warnings = []
    with marks._store(directory) as db:
        for row in selected["items"]:
            stored = marks._row(db, marks.edition_id(directory.name, state), row["id"])
            if annotation_topics.stored(stored):
                warnings.append(f"《{row['title']}》摘录的标签不属于 Readest 高亮字段")
            created = dict(stored).get("at_ms") or 0
            position = marks.resolve(directory, state, row["id"])
            pending[position["url"]].append((row, position, created))
    out = []
    now = time.time_ns() // 1_000_000
    for section in ranges.sections(original, sha):
        group = pending.pop(section.url, [])
        if not group:
            continue
        _, text = marks._paragraphs(directory, state["chapters"], section.url)
        for row, position, created in group:
            start, end = position["start"], position["end"]
            a, b = section.original(start, False), section.original(end, True)
            if a is None or b is None or section.selection(a, b) != (start, end, row["quote"]):
                raise loc.LocationError("所选划线与 EPUB 原件不一致，无法生成可定位文件", 409)
            context = _digest(text.context(start, end))
            external = section.doc.raw[a:b]
            if "".join(external.split()) != "".join(row["quote"].split()):
                raise loc.LocationError("原件选区包含未显示的内容，请重新选择", 409)
            if len(external) > marks.MAX_QUOTE or not external.strip():
                raise loc.LocationError("原件选区超出交换格式支持的长度", 409)
            out.append({"id": f"wn1.{sha}.{row['id']}.{context}", "type": "annotation",
                        "cfi": section.doc.cfi(a, b), "text": external, "style": "highlight",
                        "color": COLORS[row["color"]], "note": row["note"],
                        "createdAt": created, "updatedAt": created})
        if not pending:
            break
    if pending:
        raise loc.LocationError("原件中缺少所选章节", 409)
    book = state.get("book", {})
    file = {"$format": FORMAT, "version": 1, "exportedAt": now,
            "book": {"title": selected["title"], "author": book.get("author", ""), "format": "EPUB", "hash": partial},
            "annotations": out}
    if len(json.dumps(file, ensure_ascii=False, indent=2).encode()) > 2 * 1024 * 1024:
        raise loc.LocationError("交换文件超过 2 MiB，请减少所选划线")
    return {"file": file, "warnings": warnings}


def _entry(entry):
    if not isinstance(entry, dict):
        return "条目需要对象"
    unknown = sorted(entry.keys() - ENTRY)
    if unknown:
        return "不支持字段：" + "、".join(unknown)
    if entry.get("type") != "annotation" or entry.get("style", "highlight") != "highlight":
        return "不支持此批注类型或样式"
    if not isinstance(entry.get("color", "yellow"), str) or entry.get("color", "yellow") not in FROM_COLOR:
        return "不支持此高亮颜色"
    for key in ("createdAt", "updatedAt"):
        if key in entry and (type(entry[key]) is not int or entry[key] < 0):
            return key + " 应为非负毫秒时间"
    try:
        for name, limit in (("id", 320), ("cfi", 4096), ("text", marks.MAX_QUOTE), ("note", marks.MAX_NOTE)):
            marks._string(entry.get(name, "" if name == "note" else None), limit, name, empty=name == "note")
    except loc.LocationError as exc:
        return str(exc)
    if not entry["text"].strip():
        return "空引文"
    return ""


def _candidate(section, span, text, ctx):
    raw = section.selection(*span)
    if not raw:
        return None
    start, end, quote = raw
    if "".join(section.doc.raw[slice(*span)].split()) != "".join(quote.split()):
        return None
    try:
        a, b = text.offset(start), text.offset(end)
        exact = text.text[a:b] == quote and text.selectable(start, end)
    except loc.LocationError:
        exact = False
    if not exact:
        choices = (pair for pair in text.occurrences(quote)
                   if not ctx or _digest(text.context(*pair)) == ctx)
        match = next(choices, None)
        if not match or next(choices, None):
            return None
        start, end = match
    if ctx and _digest(text.context(start, end)) != ctx:
        return None
    if len(quote) > marks.MAX_QUOTE:
        return None
    return start, end, quote


def _normalized(text):
    return " ".join(text.split())


class _SourceSection:
    """Load the cached reader text only for candidates in this original XHTML section."""
    def __init__(self, directory, chapters, section):
        self.directory, self.chapters, self.section = directory, chapters, section

    @cached_property
    def native(self):
        return marks._paragraphs(self.directory, self.chapters, self.section.url)

    def candidate(self, span, context):
        if not (self.section.raw_start <= span[0] < span[1] <= self.section.raw_end):
            return None
        chapter, native = self.native
        value = _candidate(self.section, span, native, context)
        if value:
            start, end, quote = value
            return {"url": self.section.url, "title": chapter["name"], "revision": chapter["revision"],
                    "start": start, "end": end, "quote": quote}
        return None


@dataclass
class _Incoming:
    row: dict
    entry: dict
    ident: str
    context: str | None
    direct: dict | None = None
    moved: list = field(default_factory=list)

    @cached_property
    def pattern(self):
        words = self.entry["text"].split()
        pattern = r"\s+".join(re.escape(word) for word in words)
        return re.compile("(?=(" + pattern + "))")

    def locate(self, source):
        if self.direct:
            return
        section = source.section
        doc = section.doc
        span = doc.resolve_cfi(self.entry["cfi"])
        if span and _normalized(doc.raw[slice(*span)]) == _normalized(self.entry["text"]):
            self.direct = source.candidate(span, self.context)
        if self.direct or len(self.moved) >= 2:
            return
        for match in self.pattern.finditer(doc.raw, section.raw_start, section.raw_end):
            hit = source.candidate(match.span(1), self.context)
            if hit and hit not in self.moved:
                self.moved.append(hit)
                if len(self.moved) == 2:
                    break


def exchange(directory, state, payload, confirm=""):
    original, sha, partial = _book(directory, state)
    if (not isinstance(payload, dict) or payload.get("$format") != FORMAT or
            type(payload.get("version")) is not int or payload["version"] != 1):
        raise loc.LocationError("需要 Readest 批注 JSON v1 文件")
    book = payload.get("book")
    entries = payload.get("annotations")
    if not isinstance(book, dict) or not isinstance(entries, list) or not 1 <= len(entries) <= LIMIT:
        raise loc.LocationError("文件需包含作品信息和 1 至 200 条批注")
    extra = sorted(payload.keys() - ENVELOPE) + ["book." + k for k in sorted(book.keys() - BOOK_FIELDS)]
    if extra:
        raise loc.LocationError("不支持文件字段：" + "、".join(extra))
    warnings = []
    if "progress" in payload or "location" in payload:
        warnings.append("文件带有阅读位置或进度，本次只导入批注")
    if any(isinstance(entry, dict) and ("createdAt" in entry or "updatedAt" in entry) for entry in entries):
        warnings.append("来源时间不覆盖本机笔记时间")
    if any(isinstance(entry, dict) and entry.get("note") for entry in entries):
        warnings.append("文件含个人想法，将随确认的新划线导入")
    wrong = book.get("hash") != partial or book.get("format") not in ("EPUB", "epub")
    rows, active = [], []
    for number, entry in enumerate(entries, 1):
        row = {"number": number, "status": "skipped", "message": ""}
        rows.append(row)
        reason = _entry(entry)
        if reason:
            row["message"] = reason
            continue
        own = LOCAL_ID.fullmatch(entry["id"])
        if wrong or (own and own[1] != sha) or (entry["id"].startswith("wn1.") and not own):
            row["message"] = "版本不符或缺少有效版本标识"
            continue
        ident = own[2] if own else _digest(["readest", sha, entry["id"]])[:32]
        active.append(_Incoming(row, entry, ident, own[3] if own else None))
    if any(not job.context for job in active):
        warnings.append("外部划线只有 Readest 抽样指纹，请确认所选 EPUB 版本及预览引文")
    for section in ranges.sections(original, sha) if active else ():
        source = _SourceSection(directory, state["chapters"], section)
        for job in active:
            job.locate(source)
        if all(job.direct for job in active):
            break
    existing = list(marks.iter_items(directory, state))
    by_id = {r["id"]: r for r in existing}
    def position(r):
        return (r["url"], r["start"]["paragraph"], r["start"]["offset"],
                r["end"]["paragraph"], r["end"]["offset"], r["quote"])
    by_range = defaultdict(list)
    for item in existing:
        by_range[position(item)].append(item)
    ready = []
    for job in active:
        row, entry, ident = job.row, job.entry, job.ident
        matches = [job.direct] if job.direct else job.moved
        if len(matches) != 1:
            row["message"] = "引文有多处匹配" if matches else "无法核对引文和上下文"
            continue
        hit = matches[0]
        row.update(title=hit["title"], quote=hit["quote"])
        color, note = FROM_COLOR[entry.get("color", "yellow")], entry.get("note", "")
        prior = [by_id[ident]] if ident in by_id else by_range[position(hit)]
        if prior:
            same = any(position(old) == position(hit) and old["color"] == color and
                       (not note or note == old["note"]) for old in prior)
            row.update(status="duplicate" if same else "skipped",
                       message="已有相同划线" if same else "身份、颜色或想法冲突，保留已有批注")
            continue
        row.update(status="ready", message="原位置已核对" if job.direct else "已按引文重新定位")
        record = dict(hit, id=ident, color=color, note=note)
        ready.append(record)
        by_id[ident] = record
        by_range[position(hit)].append(record)
    try:
        stamp = _digest([sha, payload, rows, ready])
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise loc.LocationError("文件含无效 JSON 或 Unicode 字符") from exc
    if confirm:
        if confirm != stamp:
            raise loc.LocationError("预览后原文或批注已变化，请重新核对", 409)
        with marks._store(directory, write=True, create=bool(ready)) as db:
            for record in ready:
                _, text = marks._paragraphs(directory, state["chapters"], record["url"])
                before, after = text.evidence(record["start"], record["end"], record["quote"])
                marks.insert_range(db, marks.edition_id(directory.name, state), record, before, after)
    return {"rows": rows, "warnings": warnings, "token": stamp, "imported": len(ready) if confirm else 0}
