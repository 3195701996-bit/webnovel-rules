"""Personal word cards tied to an actual occurrence in a local edition."""
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import novel_annotations as marks, novel_locations as loc

DAY = 86400
INTERVALS = (1, 3, 7, 14, 30, 60)
PUNCTUATION = re.compile(r"[。！？!?…]+[”’」』）)]*|[.](?=\s|$)")


@contextmanager
def database(data_dir):
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "vocabulary.sqlite3", timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS cards (
            id TEXT PRIMARY KEY, book_key TEXT NOT NULL, edition TEXT NOT NULL, book_title TEXT NOT NULL,
            word TEXT NOT NULL, sentence TEXT NOT NULL, word_offset INTEGER NOT NULL, anchor TEXT NOT NULL,
            due_at INTEGER NOT NULL, stage INTEGER NOT NULL, version INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS vocabulary_due ON cards(due_at,id)")
        yield db


def _view(row):
    fields = dict(row)
    fields["anchor"] = json.loads(fields["anchor"])
    return fields


def get(data_dir, ident):
    with database(data_dir) as db:
        row = db.execute("SELECT * FROM cards WHERE id=?", (ident,)).fetchone()
    if row is None:
        raise loc.LocationError("本机已无这张生词卡", 404)
    return _view(row)


def _sentence(line, start, end):
    left = max((m.end() for m in PUNCTUATION.finditer(line, 0, start)), default=0)
    following = PUNCTUATION.search(line, end)
    right = following.end() if following else len(line)
    # Keep a bounded context even in sources without sentence breaks.
    left, right = max(left, start - 250), min(right, end + 250)
    while left < start and line[left].isspace():
        left += 1
    return line[left:right], start - left


def remember(data_dir, directory, state, anchor):
    if not isinstance(anchor, dict):
        raise loc.LocationError("请选择原文中的词语")
    word = anchor.get("quote")
    if (not isinstance(word, str) or not word.strip() or len(word) > 255 or
            any(c in "\r\n" or 0xd800 <= ord(c) <= 0xdfff for c in word)):
        raise loc.LocationError("请选择同一段中的一个词或短语")
    chapter, text = marks._paragraphs(directory, state["chapters"], anchor.get("url"))
    p, start = anchor.get("paragraph"), anchor.get("start")
    if (chapter["revision"] != anchor.get("revision") or type(p) is not int or type(start) is not int
            or not 0 <= p < len(text.lines) or p in text.images or not 0 <= start < len(text.lines[p])
            or not text.lines[p].startswith(word, start)):
        raise loc.LocationError("选中的原句已变化，请重新选择", 409)
    edition = marks.edition_id(directory.name, state)
    point = loc.location(chapter, text.lines, p, start, start + len(word))
    sentence, offset = _sentence(text.lines[p], start, start + len(word))
    ident = loc.digest(json.dumps([edition, point["url"], p, start, word, sentence], ensure_ascii=False))
    with database(data_dir) as db:
        cursor = db.execute("INSERT OR IGNORE INTO cards VALUES(?,?,?,?,?,?,?,?,?,0,1)",
                            (ident, directory.name, edition, state["book"].get("name") or directory.name, word,
                             sentence, offset, json.dumps(point, ensure_ascii=False), int(time.time())))
        return _view(db.execute("SELECT * FROM cards WHERE id=?", (ident,)).fetchone()), cursor.rowcount == 1


def listing(data_dir, *, book="", due_only=False, page=1, now=None):
    if type(page) is not int or not 1 <= page <= 1_000_000:
        raise loc.LocationError("页码无效")
    now = int(time.time()) if now is None else now
    condition = " WHERE book_key=?" if book else " WHERE 1=1"
    args = [book] if book else []
    with database(data_dir) as db:
        total, due = db.execute("SELECT count(*),count(CASE WHEN due_at<=? THEN 1 END) FROM cards" + condition,
                                [now, *args]).fetchone()
        if due_only:
            condition += " AND due_at<=?"
            args.append(now)
        rows = db.execute("SELECT * FROM cards" + condition + " ORDER BY due_at,id LIMIT 30 OFFSET ?",
                          [*args, (page - 1) * 30])
        return dict(items=[_view(r) for r in rows], total=total, due=due,
                    has_more=page * 30 < (due if due_only else total))


def _current(db, ident, version):
    if type(version) is not int or version < 1:
        raise loc.LocationError("生词卡版本无效")
    row = db.execute("SELECT * FROM cards WHERE id=?", (ident,)).fetchone()
    if not row:
        raise loc.LocationError("本机已无这张生词卡", 404)
    if row["version"] != version:
        raise loc.LocationError("这张卡片已有变化，请刷新", 409)
    return row


def remove(data_dir, ident, version):
    with database(data_dir) as db:
        db.execute("BEGIN IMMEDIATE")
        _current(db, ident, version)
        db.execute("DELETE FROM cards WHERE id=?", (ident,))


def grade(data_dir, ident, result, version, *, now=None):
    if result not in ("forgot", "remembered"):
        raise loc.LocationError("请选择复习结果")
    now = int(time.time()) if now is None else now
    with database(data_dir) as db:
        db.execute("BEGIN IMMEDIATE")
        row = _current(db, ident, version)
        if result == "forgot":
            stage, due = 0, now + 600
        else:
            stage = min(len(INTERVALS), row["stage"] + 1)
            due = now + INTERVALS[stage - 1] * DAY
        db.execute("UPDATE cards SET due_at=?,stage=?,version=version+1 WHERE id=?", (due, stage, ident))
        return _view(db.execute("SELECT * FROM cards WHERE id=?", (ident,)).fetchone())


def original(card, directory, state):
    if marks.edition_id(directory.name, state) != card["edition"]:
        raise loc.LocationError("本机作品版本已变化，已保留收藏时的原句", 409)
    anchor = card["anchor"]
    chapter, text = marks._paragraphs(directory, state["chapters"], anchor["url"])
    _, matches, count = loc.resolve_in_chapter((chapter, text.lines), anchor)
    if count != 1 or matches[0]["paragraph"] in text.images:
        raise loc.LocationError("当前正文有多个可能位置，已保留收藏时的原句", 409)
    point = matches[0]
    sentence, offset = _sentence(text.lines[point["paragraph"]], point["start"], point["start"] + len(card["word"]))
    return {"anchor": point, "sentence": sentence, "word_offset": offset, "word": card["word"]}
