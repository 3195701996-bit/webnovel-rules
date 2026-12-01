"""Personal topic labels on edition-local excerpts."""
import json
import unicodedata

from engine.novel_locations import LocationError

MAX_TAGS = 12
MAX_LENGTH = 32
PAGE_SIZE = 30


def label(value):
    if not isinstance(value, str) or any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in value):
        raise LocationError("主题标签需为单行文字")
    value = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(value) <= MAX_LENGTH:
        raise LocationError(f"每个主题标签需有 1 至 {MAX_LENGTH} 个字符")
    if not any(not c.isspace() and unicodedata.category(c) != "Cf" for c in value):
        raise LocationError("主题标签需包含可见文字")
    return value


def labels(values):
    if not isinstance(values, list) or len(values) > MAX_TAGS:
        raise LocationError(f"每条摘录最多可设置 {MAX_TAGS} 个主题标签")
    distinct = {}
    for value in values:
        tag = label(value)
        distinct.setdefault(tag.casefold(), tag)
    return list(distinct.values())


def stored(row):
    if "tags" not in row.keys():
        return []
    try:
        return labels(json.loads(row["tags"]))
    except (ValueError, TypeError) as exc:
        raise LocationError("主题标签记录无法读取，请核对备份", 409) from exc


def write(db, ident, tags):
    # Caller owns the write transaction. Old databases stay readable without migration.
    if "tags" not in {col["name"] for col in db.execute("PRAGMA table_info(annotations)")}:
        db.execute("""ALTER TABLE annotations ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'""")
    db.execute("UPDATE annotations SET tags=? WHERE id=?", (json.dumps(tags, ensure_ascii=False), ident))


def catalog(books, tag, page):
    """Count facets across the whole shelf, keeping only the requested page in memory."""
    wanted = label(tag).casefold() if tag is not None else None
    counts, items = {}, []
    total = 0
    for key, title, rows in books:
        for row in rows:
            tags = row.get("tags", [])
            for name in tags:
                topic = counts.setdefault(name.casefold(), {"tag": name, "count": 0})
                topic["count"] += 1
            if wanted is not None and all(name.casefold() != wanted for name in tags):
                continue
            if (page - 1) * PAGE_SIZE <= total < page * PAGE_SIZE:
                items.append({**row, "tags": tags, "book_key": key, "book_title": title})
            total += 1
    return {"topics": sorted(counts.values(), key=lambda t: (-t["count"], t["tag"].casefold())),
            "active_tag": counts[wanted]["tag"] if wanted in counts else tag,
            "items": items, "total": total, "page": page, "pages": (total + PAGE_SIZE - 1) // PAGE_SIZE}
