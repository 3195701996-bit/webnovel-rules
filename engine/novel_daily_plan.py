"""Personal EPUB installments. The original TOC, book files and reader progress stay independent."""
from contextlib import closing
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from uuid import uuid4

from . import novel_locations as loc
from .app_utils import cache_key_of, file_fingerprint
from .reading_time import image_markers

DATABASE = "_daily_plan.sqlite3"
END_OF_SENTENCE = re.compile(r"(?:[。！？][”’」』）)]*|[.!?][’”\"')]*(?=\s|$))")
WORD_BREAK = re.compile(r"[，、；：]|\s+")


class PlanError(ValueError):
    def __init__(self, message, status=400, code="invalid", revision=None):
        super().__init__(message)
        self.status = status
        self.body = {"error": message, "code": code}
        if revision is not None:
            self.body["revision"] = revision


def _changed(revision):
    return PlanError("原文或目录已变化，请重新制定计划", 409, "edition_changed", revision)


def local_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise PlanError("请选择有效的本地日期")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise PlanError("请选择有效的本地日期") from None


class Edition:
    def __init__(self, directory, state):
        self.directory = directory
        self.chapters = state.get("chapters") or []
        self.urls = loc.chapter_urls(self.chapters)
        self.ambiguous = loc.ambiguous_cache_keys(self.urls)
        self.signature = loc.digest(json.dumps([
            state["local_import"].get("sha256"),
            [(url, loc.chapter_name(ch, i), sorted(image_markers(ch))) if isinstance(ch, dict) else None
             for i, (ch, url) in enumerate(zip(self.chapters, self.urls), 1)]
        ], ensure_ascii=False, separators=(",", ":")))

    def page(self, index, revision=None):
        url = self.urls[index - 1]
        path = self.directory / (cache_key_of(url) + ".cache")
        try:
            before = file_fingerprint(path.lstat())
            if path.is_symlink() or not path.is_file():
                raise OSError
            page = loc.local_chapter(self.directory, self.chapters, index,
                                     urls=self.urls, ambiguous=self.ambiguous)
            if page and before == file_fingerprint(path.lstat()):
                return page
        except OSError:
            pass
        if revision:
            raise _changed(revision)
        raise PlanError("有章节缺少可确认的本地正文，请检查导入的 EPUB", 409, "unavailable")


def _portions(edition, target, db):
    """Yield inclusive original code-point coordinates; hold at most one chapter of text."""
    start = end = None
    size = 0
    minimum = (target * 4 + 4) // 5
    for idx, ch in enumerate(edition.chapters, 1):
        page, lines = edition.page(idx)
        db.execute("INSERT INTO chapters VALUES (?,?)", (idx, page["revision"]))
        markers = image_markers(ch)
        for p, line in enumerate(lines):
            if line in markers:
                continue
            at = 0
            # A nearby paragraph break is a better stopping point than a split mid-sentence.
            if size >= minimum and size + len(line) > target:
                yield (size, *start, *end)
                size = 0
            while at < len(line):
                if not size:
                    start = (idx, p, at)
                stop = min(len(line), at + target - size)
                split = stop < len(line)
                if split:
                    first = at + max(0, minimum - size - 1)
                    # Search the preceding fifth of the installment. Prefer a full
                    # sentence, then a phrase/word break, then the code-point limit.
                    for delimiter in (END_OF_SENTENCE, WORD_BREAK):
                        last = None
                        for match in delimiter.finditer(line, first, stop):
                            last = match.end()
                        if last is not None:
                            stop = last
                            break
                size += stop - at
                end = (idx, p, stop - 1)
                at = stop
                if split or size == target:
                    yield (size, *start, *end)
                    size = 0
    if size:
        yield (size, *start, *end)


def _connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db


def _indexed_revisions(db):
    return tuple(row[0] for row in db.execute("SELECT revision FROM chapters ORDER BY idx"))


def _create(path, edition, target, day, previous=None):
    if type(target) is not int or not 100 <= target <= 20000:
        raise PlanError("每日字数须在 100 至 20000 之间")
    fd, name = tempfile.mkstemp(prefix=".daily-plan-", dir=path.parent)
    os.close(fd)
    try:
        with closing(_connect(name)) as db, db:
            db.executescript("""
                CREATE TABLE chapters (idx INTEGER PRIMARY KEY, revision TEXT NOT NULL);
                CREATE TABLE portions (number INTEGER PRIMARY KEY, chars INTEGER NOT NULL,
                    first_ch INT, first_p INT, first_offset INT, last_ch INT, last_p INT, last_offset INT);
                CREATE TABLE plan (revision TEXT, edition TEXT, status TEXT, target_chars INT,
                    completed INT, total INT, ready_on TEXT);
            """)
            total = 0
            for total, portion in enumerate(_portions(edition, target, db), 1):
                db.execute("INSERT INTO portions VALUES (?,?,?,?,?,?,?,?)", (total, *portion))
            if not total:
                raise PlanError("这本 EPUB 缺少可分段的文字", 409, "unavailable")
            if previous is not None and previous == (edition.signature, _indexed_revisions(db)):
                raise PlanError("已有同一版本的计划，请刷新后继续", 409, "conflict")
            db.execute("INSERT INTO plan VALUES (?,?,?,?,0,?,?)",
                       (uuid4().hex, edition.signature, "active", target, total, day.isoformat()))
            result = _summary(db, edition, _read_plan(db), day)
        os.replace(name, path)
        return result
    finally:
        Path(name).unlink(missing_ok=True)


def _read_plan(db):
    row = db.execute("SELECT * FROM plan").fetchone()
    if not row:
        raise PlanError("本书的阅读计划记录不完整", 409, "unavailable")
    return dict(row)


def checked_portion(db, edition, revision, number):
    row = db.execute("SELECT * FROM portions WHERE number=?", (number,)).fetchone()
    if not row:
        raise PlanError("本书的阅读计划记录不完整", 409, "unavailable")
    part = {"number": row["number"], "chars": row["chars"]}
    # Check interior chapters too. An edited chapter between the endpoints must
    # not be acknowledged against the old text. Other portions are read on demand.
    for idx in range(row["first_ch"], row["last_ch"] + 1):
        ch, lines = edition.page(idx, revision)
        saved = db.execute("SELECT revision FROM chapters WHERE idx=?", (idx,)).fetchone()
        if not saved or ch["revision"] != saved["revision"]:
            raise _changed(revision)
        for field, prefix in (("start", "first"), ("end", "last")):
            if idx == row[prefix + "_ch"]:
                p, at = row[prefix + "_p"], row[prefix + "_offset"]
                part[field] = loc.location(ch, lines, p, at, at + 1)
    return part


def _summary(db, edition, plan, day):
    revision = plan["revision"]
    if plan["edition"] != edition.signature:
        raise _changed(revision)
    summary = {k: plan[k] for k in ("revision", "status", "completed", "target_chars", "total", "ready_on")}
    summary["available"] = plan["status"] == "active" and day.isoformat() >= plan["ready_on"]
    summary["portion"] = None
    if plan["completed"] < plan["total"]:
        summary["portion"] = checked_portion(db, edition, revision, plan["completed"] + 1)
    return {"eligible": True, "plan": summary}


def daily_plan(directory, state, day, command):
    """Caller holds the existing per-book catalog lock across read/compare/write."""
    imported = state.get("local_import")
    if not isinstance(imported, dict) or imported.get("format") != "epub":
        if command is None:
            return {"eligible": False, "plan": None}
        raise PlanError("每日分段适用于已导入的 EPUB", 409, "ineligible")
    path = Path(directory) / DATABASE
    action = None if command is None else command.get("action")
    if command is not None and (action not in ("create", "pause", "resume", "complete")
                                or not isinstance(command.get("revision"), str)):
        raise PlanError("操作或计划版本无效")
    if path.is_symlink():
        raise PlanError("本书的阅读计划文件异常", 409, "unavailable")
    if not path.exists():
        if command is None:
            return {"eligible": True, "plan": None}
        if action != "create" or command["revision"] != "":
            raise PlanError("计划已变化，请刷新后再操作", 409, "conflict")
        return _create(path, Edition(path.parent, state), command.get("target_chars"), day)

    edition = Edition(path.parent, state)
    with closing(_connect(path)) as db, db:
        plan = _read_plan(db)
        if command is not None and command["revision"] != plan["revision"]:
            raise PlanError("计划已变化，请刷新后再操作", 409, "conflict")
        if action != "create":
            summary = _summary(db, edition, plan, day)
            if command is None:
                return summary
            from .novel_daily_schedule import has_calendar, update_legacy_action
            allowed = ((action == "pause" and plan["status"] == "active")
                       or (action == "resume" and plan["status"] == "paused")
                       or (action == "complete" and summary["plan"]["available"]))
            if not allowed:
                raise PlanError("当前份额不能执行这项操作，请刷新计划", 409, "conflict")
            if has_calendar(db):
                update_legacy_action(db, plan, day, action)
            elif action == "pause":
                plan["status"] = "paused"
            elif action == "resume":
                plan["status"] = "active"
            else:
                if day == date.max:
                    raise PlanError("日期超出每日计划范围")
                plan["completed"] += 1
                plan["ready_on"] = (day + timedelta(days=1)).isoformat()
                if plan["completed"] == plan["total"]:
                    plan["status"] = "done"
            next_revision = uuid4().hex
            # Validate the next installment before committing anything. On conflict
            # callers can still rebuild with the actual persisted revision.
            result = _summary(db, edition, plan, day)
            db.execute("UPDATE plan SET revision=?, status=?, completed=?, ready_on=?",
                       (next_revision, plan["status"], plan["completed"], plan["ready_on"]))
            result["plan"]["revision"] = next_revision
            return result
        previous = (plan["edition"], _indexed_revisions(db))
    # Rebuild only after closing the old handle, including on Windows.
    return _create(path, edition, command.get("target_chars"), day, previous)
