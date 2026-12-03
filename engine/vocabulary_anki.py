"""UTF-8 Anki text import from immutable, saved word occurrences."""
import csv
import io
import json
import re

from .novel_locations import LocationError
from .vocabulary import database

_DIGEST = re.compile("[0-9a-f]{64}")
LIMIT = 500
PAGE_SIZE = 30


def editions(root):
    with database(root) as db:
        rows = db.execute("""SELECT edition, book_key, min(book_title) AS title, count(*) AS count
                             FROM cards GROUP BY edition, book_key ORDER BY title, edition""")
        return [dict(row) for row in rows]


def choices(root, edition, page):
    if not isinstance(edition, str) or not _DIGEST.fullmatch(edition):
        raise LocationError("请选择一个作品版本")
    if type(page) is not int or not 1 <= page <= 1_000_000:
        raise LocationError("页码无效")
    with database(root) as db:
        rows = db.execute("""SELECT id, word, sentence, anchor FROM cards
                             WHERE edition=? ORDER BY id LIMIT ? OFFSET ?""",
                          (edition, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)).fetchall()
    return dict(items=[dict(id=r["id"], word=r["word"], sentence=r["sentence"],
                            chapter=json.loads(r["anchor"])["title"]) for r in rows[:PAGE_SIZE]],
                has_more=len(rows) > PAGE_SIZE)


def export_text(root, ids):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= LIMIT or
            any(not isinstance(i, str) or not _DIGEST.fullmatch(i) for i in ids) or len(set(ids)) != len(ids)):
        raise LocationError("请选择 1 至 500 条不同的原句")
    with database(root) as db:
        placeholders = ",".join("?" for _ in ids)
        rows = db.execute(f"""SELECT id, word, sentence, book_title, edition, anchor FROM cards
                              WHERE id IN ({placeholders}) ORDER BY edition, id""", ids).fetchall()
    if len(rows) != len(ids):
        raise LocationError("所选生词已移除，请重新选择后导出", 409)
    stream = io.StringIO(newline="")
    stream.write("#separator:Tab\n#html:false\n#notetype:书架生词\n#columns:身份\t词\t原句\t出处\n")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\r\n")
    for row in rows:
        anchor = json.loads(row["anchor"])
        source = f"{row['book_title']} · {anchor['title']} · 第 {anchor['paragraph'] + 1} 段 · 版本 {row['edition'][:12]}"
        writer.writerow(("wr-vocab-" + row["id"], row["word"], row["sentence"], source))
    return stream.getvalue()


def note_type_text():
    """Anki Desktop's native ForeignData format, with zero notes or cards."""
    model = dict(name="书架生词", fields=["身份", "词", "原句", "出处"], is_cloze=False,
                 templates=[dict(name="原句", qfmt="{{词}}",
                                 afmt='{{FrontSide}}<hr id=answer><div style="white-space:pre-wrap">{{原句}}</div><p>{{出处}}</p>')])
    return json.dumps(dict(notetypes=[model], notes=[], default_deck=""), ensure_ascii=False)
