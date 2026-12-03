"""Pair exact reader paragraphs with intervals in an existing local audio file."""
from collections import defaultdict
from contextlib import closing
import html
import json
import re
import sqlite3
from uuid import uuid4

from . import novel_locations as locations

Failure = locations.LocationError
STAMP = r"(?:(\d{2,}):)?([0-5]\d):([0-5]\d)\.(\d{3})"
LIMIT = 2 << 20


def chapter(directory, state, url):
    chapters = state.get("chapters") or []
    urls = locations.chapter_urls(chapters)
    if not url or urls.count(url) != 1:
        raise Failure("章节已移除或标识重复，请返回目录核对", 409)
    index = urls.index(url) + 1
    page = locations.local_chapter(directory, chapters, index, urls=urls)
    if not page:
        raise Failure("此章节缺少可唯一定位的本地正文", 409)
    ch, lines = page
    unavailable = set(chapters[index - 1].get("unavailable_images") or [])
    book = state.get("book") or {}
    # Shelf directory + original identity also distinguishes downloaded editions.
    identity = ((state.get("local_import") or {}).get("sha256") or
                locations.digest(json.dumps([directory.name, book.get("source_uid"), book.get("book_url")])))
    return dict(edition=identity, book_name=book.get("name", ""), chapter_url=url, index=index,
                name=ch["name"], revision=ch["revision"],
                paragraphs=[dict(paragraph=i, text=line) for i, line in enumerate(lines)
                            if line not in ch["images"] and line not in unavailable])


def _milliseconds(stamp):
    match = re.fullmatch(STAMP, stamp)
    if not match or len(stamp) > 20:
        raise Failure("VTT 时间应为 mm:ss.mmm 或 hh:mm:ss.mmm")
    h, m, s, ms = (int(v or 0) for v in match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def parse_vtt(value, paragraphs):
    if not isinstance(value, str) or len(value.encode()) > LIMIT:
        raise Failure("请提供 2 MiB 以内的 UTF-8 WebVTT")
    blocks = re.split(r"\n[ \t]*\n+", value.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip())
    if not re.fullmatch(r"WEBVTT(?:[ \t][^\n]*)?", blocks[0]):
        raise Failure("缺少 WEBVTT 文件头或文件头后的空行")
    by_text = defaultdict(list)
    for p in paragraphs:
        by_text[p["text"]].append(p["paragraph"])
    cues = []
    for block in blocks[1:]:
        lines = block.splitlines()
        if re.match(r"^NOTE(?:\s|$)", lines[0]):
            continue
        identifier = "" if "-->" in lines[0] else lines.pop(0)
        if len(lines) < 2:
            raise Failure("VTT 片段缺少时间或原文")
        times = re.fullmatch(r"(\S+)[ \t]+-->[ \t]+(\S+)(?:[ \t]+.*)?", lines[0])
        if not times:
            raise Failure("VTT 片段时间格式无效")
        text = html.unescape("\n".join(lines[1:]))
        precise = re.fullmatch(r"p:([1-9]\d{0,8})", identifier)
        matches = by_text.get(text, [])
        if precise:
            paragraph = int(precise[1]) - 1
        elif len(matches) == 1:
            paragraph = matches[0]
        else:
            raise Failure("VTT 原文缺失或重复，请核对原文并用 p:段号 指定重复段")
        cues.append(dict(paragraph=paragraph, text=text, start_ms=_milliseconds(times[1]),
                         end_ms=_milliseconds(times[2])))
    return cues


def make_pair(page, body, track):
    if ("vtt" in body) == ("cues" in body):
        raise Failure("请选择逐段标时或 WebVTT")
    paragraphs = {row["paragraph"]: row["text"] for row in page["paragraphs"]}
    rows = parse_vtt(body["vtt"], page["paragraphs"]) if "vtt" in body else body["cues"]
    if not isinstance(rows, list) or not 0 < len(rows) <= len(paragraphs):
        raise Failure("至少标记一个有效正文段落，每段最多一次")
    cues, seen, end = [], set(), 0
    for row in rows:
        if not isinstance(row, dict):
            raise Failure("无效的标时片段")
        p, text = row.get("paragraph"), row.get("text")
        start, stop = row.get("start_ms"), row.get("end_ms")
        if type(p) is not int or p not in paragraphs or text != paragraphs[p]:
            raise Failure("标时原文与当前段落不符，请重新核对", 409)
        if (p in seen or type(start) is not int or type(stop) is not int
                or not end <= start < stop <= track["duration_ms"]):
            raise Failure("段落不可重复，时间须递增、互不重叠且在音轨时长内")
        seen.add(p)
        end = stop
        cues.append(dict(paragraph=p, text=text, start_ms=start, end_ms=stop))
    return dict(edition=page["edition"], revision=page["revision"], track_id=track["id"], cues=cues)


def load_pair(directory, url):
    path = directory / "_audio_pairs.sqlite3"
    if not path.exists():
        return "", None
    with closing(sqlite3.connect(path)) as db:
        # Another connection can see a newly created DB before its schema commits.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pairs'").fetchone():
            return "", None
        row = db.execute("SELECT version, data FROM pairs WHERE url=?", (url,)).fetchone()
    return (row[0], json.loads(row[1])) if row else ("", None)


def can_undo_draft(directory, url, version):
    if not version:
        return False
    with closing(sqlite3.connect(directory / "_audio_pairs.sqlite3")) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='draft_undo'").fetchone():
            return False
        return bool(db.execute("SELECT 1 FROM draft_undo WHERE url=? AND version=?", (url, version)).fetchone())


def store_pair(directory, url, expected, pair, *, keep_previous=False, undo=False):
    with closing(sqlite3.connect(directory / "_audio_pairs.sqlite3", timeout=8)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS pairs(url TEXT PRIMARY KEY, version TEXT NOT NULL, data TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS draft_undo(url TEXT PRIMARY KEY, version TEXT NOT NULL, data TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT version, data FROM pairs WHERE url=?", (url,)).fetchone()
        if expected != (row[0] if row else ""):
            raise Failure("配对已在别处更改，请重新载入核对", 409)
        version = uuid4().hex
        if undo:
            old = db.execute("SELECT data FROM draft_undo WHERE url=? AND version=?", (url, expected)).fetchone()
            if not old:
                raise Failure("这次草稿配对已变化，无法撤销", 409)
            pair = json.loads(old[0])
        db.execute("DELETE FROM draft_undo WHERE url=?", (url,))
        if keep_previous:
            db.execute("INSERT INTO draft_undo VALUES(?,?,?)", (url, version, row[1] if row else "null"))
        db.execute("INSERT OR REPLACE INTO pairs VALUES (?,?,?)",
                   (url, version, json.dumps(pair, ensure_ascii=False)))
        return version
