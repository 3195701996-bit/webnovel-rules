"""Business records for private book transfers and Android configuration backups."""
from contextlib import nullcontext
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from engine import book_transfer as pack
from engine import annotation_topics
from engine import novel_annotations as marks
from engine import novel_locations as loc
from engine.txt_catalog import catalog_change

FOLDER = "novel_annotations"
FILE_LIMIT = 16 << 20  # Android configuration ZIP per-file limit
FIELDS = {"id", "revision", "url", "title", "chapter_revision", "start", "end",
          "quote", "color", "note", "before", "after"}


def _invalid():
    return pack.TransferError("小说批注数据或版本身份无效，请重新选择备份")


def validate(bundle, *, key=None, edition=None):
    if not isinstance(bundle, dict) or set(bundle) != {"key", "edition", "items"}:
        raise _invalid()
    pack.segment(bundle["key"])
    if (not isinstance(bundle["edition"], str) or not pack.HASH.fullmatch(bundle["edition"])
            or (key is not None and key != bundle["key"]) or (edition is not None and edition != bundle["edition"])
            or not isinstance(bundle["items"], list)):
        raise _invalid()
    ids = set()
    for item in bundle["items"]:
        if not isinstance(item, dict) or set(item) - {"tags"} != FIELDS:
            raise _invalid()
        for field, length in (("id", 32), ("revision", 32), ("chapter_revision", 64)):
            if not isinstance(item[field], str) or not re.fullmatch(f"[0-9a-f]{{{length}}}", item[field]):
                raise _invalid()
        if item["id"] in ids:
            raise _invalid()
        ids.add(item["id"])
        try:
            if "tags" in item and annotation_topics.labels(item["tags"]) != item["tags"]:
                raise _invalid()
            marks._style(item["color"], item["note"])
            for field, limit in (("url", marks.MAX_URL), ("title", pack.MAX_MANIFEST), ("quote", marks.MAX_QUOTE),
                                 ("before", loc.CONTEXT), ("after", loc.CONTEXT)):
                marks._string(item[field], limit, field, empty=field in ("before", "after"))
        except loc.LocationError as exc:
            raise _invalid() from exc
        for point in (item["start"], item["end"]):
            if (not isinstance(point, dict) or set(point) != {"paragraph", "offset"}
                    or any(type(v) is not int or not 0 <= v <= 2**31 - 1 for v in point.values())):
                raise _invalid()
        start, end, quote = item["start"], item["end"], item["quote"]
        breaks = quote.count("\n")
        if (end["paragraph"] - start["paragraph"] != breaks
                or end["offset"] != (len(quote.rpartition("\n")[2]) if breaks else start["offset"] + len(quote))):
            raise _invalid()
    return bundle


def _pending(directory, edition):
    return directory.parent.parent / FOLDER / (edition + ".json")


def _read(path):
    if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > FILE_LIMIT:
        raise _invalid()
    return decode(path.read_bytes(), path.stem)


def decode(raw, edition):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise _invalid()
        return obj
    if len(raw) > FILE_LIMIT:
        raise _invalid()
    try:
        return validate(json.loads(raw, object_pairs_hook=unique), edition=edition)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise _invalid() from exc


def _combine(local, incoming):
    if local["key"] != incoming["key"] or local["edition"] != incoming["edition"]:
        raise _invalid()
    items = {row["id"]: row for row in incoming["items"]}
    items.update((row["id"], row) for row in local["items"])
    return {**local, "items": [items[i] for i in sorted(items)]}


def snapshot(directory, state):
    edition = marks.edition_id(directory.name, state)
    items = []
    try:
        with marks._store(directory) as db:
            if db is not None:
                for row in db.execute("SELECT * FROM annotations WHERE edition=? ORDER BY id", (edition,)):
                    items.append({**marks._item(row), "before": row["before_text"], "after": row["after_text"]})
    except (sqlite3.Error, loc.LocationError) as exc:
        raise pack.TransferError("本书批注存储无法读取，已保留原文件", 409) from exc
    bundle = validate({"key": directory.name, "edition": edition, "items": items})
    pending = _pending(directory, edition)
    return _combine(bundle, _read(pending)) if pending.exists() else bundle


def merge(directory, bundle):
    """Only validated business values become SQL parameters. Local decisions win."""
    if not bundle["items"]:
        return
    target = directory / marks.STORE
    if not target.exists() and not target.is_symlink():
        # A failed first transaction must not leave an empty DB in the library.
        # The caller holds the catalog lock or owns this private staging directory.
        with TemporaryDirectory(dir=directory, prefix=".annotations-") as temporary:
            _insert(Path(temporary), bundle)
            (Path(temporary) / marks.STORE).replace(target)
    else:
        _insert(directory, bundle)


def insert_item(db, edition, r):
    p, q = r["start"], r["end"]
    cursor = db.execute("""INSERT INTO annotations (id,edition,url,title,chapter_revision,p0,a0,p1,a1,
               quote,before_text,after_text,color,note,revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO NOTHING""",
               (r["id"], edition, r["url"], r["title"], r["chapter_revision"],
                p["paragraph"], p["offset"], q["paragraph"], q["offset"], r["quote"],
                r["before"], r["after"], r["color"], r["note"], r["revision"]))
    if cursor.rowcount and r.get("tags"):
        annotation_topics.write(db, r["id"], r["tags"])
    if not cursor.rowcount and db.execute(
            "SELECT edition FROM annotations WHERE id=?", (r["id"],)).fetchone()[0] != edition:
        raise pack.TransferError("批注标识已属于另一个版本，请核对转移来源", 409)


def _insert(directory, bundle):
    try:
        with marks._store(directory, write=True, create=True) as db:
            for r in bundle["items"]:
                insert_item(db, bundle["edition"], r)
    except (sqlite3.Error, loc.LocationError) as exc:
        raise pack.TransferError("无法写入本书批注，已保留原记录", 409) from exc


def adopt(directory, state):
    """Called with the book's catalog lock, before edits or moving the book to trash."""
    edition = marks.edition_id(directory.name, state)
    path = _pending(directory, edition)
    if path.exists():
        bundle = validate(_read(path), key=directory.name, edition=edition)
        try:
            check_originals(directory, state, bundle)
        except pack.TransferError as exc:
            # A config-only restore may precede the original book. Preserve a
            # rejected snapshot for inspection without blocking subsequent edits.
            path.rename(directory / f".annotations-{uuid4().hex}.rejected")
            raise pack.TransferError("恢复的批注与本版原文不符，已隔离该记录文件。请刷新后核对备份", 409) from exc
        merge(directory, bundle)
        path.unlink()


def merge_transfer(target, final_directory, bundle):
    pending = _pending(final_directory, bundle["edition"])
    if pending.exists():
        bundle = _combine(_read(pending), bundle)
        check_originals(target, json.loads((target / "_state.json").read_bytes()), bundle)
    merge(target, bundle)


def check_originals(directory, state, bundle):
    """Check ranges against matching cached revisions; older/missing text remains an archived quote."""
    from engine.app_utils import cache_key_of
    by_url = {}
    for item in bundle["items"]:
        by_url.setdefault(item["url"], []).append(item)
    for url, items in by_url.items():
        try:
            if not (directory / (cache_key_of(url) + ".cache")).is_file():
                continue
            chapter, text = marks._paragraphs(directory, state["chapters"], url)
        except loc.LocationError:
            continue  # Removed or ambiguous chapter; normal resolve will request review.
        for r in items:
            if chapter["revision"] != r["chapter_revision"]:
                continue
            try:
                a, b = text.offset(r["start"]), text.offset(r["end"])
                if (not text.selectable(r["start"], r["end"]) or text.text[a:b] != r["quote"]
                        or (r["before"], r["after"]) != text.evidence(r["start"], r["end"], r["quote"])):
                    raise _invalid()
            except loc.LocationError as exc:
                raise _invalid() from exc


def backup_records(root, *, catalogs_locked=False):
    """Do not recurse into media, trash or any other SQLite file."""
    root = Path(root)
    folder = root / FOLDER
    pending = (sorted(p for p in folder.glob("*.json") if pack.HASH.fullmatch(p.stem))
               if folder.is_dir() and not folder.is_symlink() else [])
    seen = set()

    def payload(bundle):
        raw = pack.canonical(bundle)
        if len(raw) > FILE_LIMIT:
            raise pack.TransferError("单本小说批注超过配置备份文件大小上限")
        return f"{FOLDER}/{bundle['edition']}.json", raw

    books = root / "books"
    if books.is_dir() and not books.is_symlink():
        for directory in books.iterdir():
            if (directory.name.startswith(".") or directory.is_symlink() or not directory.is_dir()
                    or (not (directory / marks.STORE).exists() and not (pending and (directory / "_state.json").is_file()))):
                continue
            with (nullcontext() if catalogs_locked else catalog_change(directory)):
                path = directory / "_state.json"
                if path.is_symlink():
                    raise _invalid()
                bundle = snapshot(directory, json.loads(path.read_bytes()))
                seen.add(bundle["edition"])
            if bundle["items"]:
                yield payload(bundle)
    for path in pending:
        if path.stem not in seen:
            yield payload(_read(path))


def write_backup(root, temporary):
    total = 0
    for name, raw in backup_records(root):
        total += len(raw)
        if total > 64 << 20:
            raise pack.TransferError("小说批注超过配置备份总容量上限")
        path = Path(temporary) / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw)


def prepare_restore(root, edition, raw):
    """Build a checked JSON file for the existing all-files restore journal. No live writes."""
    incoming = decode(bytes(raw), edition)
    directory = Path(root) / "books" / incoming["key"]
    pending = _pending(directory, edition)
    if pending.exists():
        incoming = _combine(_read(pending), incoming)
    catalog = directory / "_state.json"
    if not directory.is_symlink() and not catalog.is_symlink() and catalog.is_file():
        state = json.loads(catalog.read_bytes())
        if marks.edition_id(directory.name, state) == edition:
            check_originals(directory, state, incoming)
    result = pack.canonical(incoming)
    if len(result) > FILE_LIMIT:
        raise _invalid()
    return result


def restore_json(root, edition, text):
    return prepare_restore(root, edition, text.encode()).decode()
