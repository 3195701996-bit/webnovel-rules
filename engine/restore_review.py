"""Compare logical config records; the revision binds the exact package and current library."""
import hashlib
import json
from pathlib import Path

from engine import annotation_archive as annotations, novel_annotations
from engine.app_utils import read_progress_map
from engine.backup_scope import EXCLUDED, TOTAL, category, limit, names_on_disk, target


class StaleReview(ValueError):
    def __init__(self):
        super().__init__("恢复点或本机记录已变化，请重新预览")


def current(data, sources, *, catalogs_locked=False):
    result = {}
    total = 0
    for name, raw in annotations.backup_records(data, catalogs_locked=catalogs_locked):
        total += len(raw)
        if total > TOTAL:
            raise ValueError("当前批注超过预演容量上限")
        result[name] = raw
    for name in names_on_disk(data, sources):
        path = target(data, sources, name)
        if not path.exists():
            continue
        if not path.is_file():
            raise ValueError("无法读取本机配置文件：" + name)
        with path.open("rb") as stream:
            content = stream.read(limit(name) + 1)
        total += len(content)
        if len(content) > limit(name) or total > TOTAL:
            raise ValueError("当前配置超过预演容量上限")
        result[name] = content
    return result


def revision(incoming, local, identity):
    def hashes(files):
        return [(k, hashlib.sha256(files[k]).hexdigest()) for k in sorted(files)]
    return hashlib.sha256(json.dumps([identity, hashes(incoming), hashes(local)]).encode()).hexdigest()


def records(name, raw):
    if raw is None:
        return {}
    try:
        obj = json.loads(raw)
        if name.startswith("novel_annotations/"):
            return {r["id"]: r for r in obj["items"]}
        if name in ("novel_bookmarks.json", "manga/_bookmarks.json"):
            return {(book, ident): row for book, marks in obj.items() for ident, row in marks.items()}
        if name == "personal_shelves.json" and isinstance(obj.get("groups"), dict):
            return obj["groups"]
        if name == "manga/_library.json" and isinstance(obj, list):
            rows = {(str(r["source"]), str(r["comic_id"])): r for r in obj}
            if len(rows) == len(obj):
                return rows
        if isinstance(obj, dict) and name in (
            "book_progress.json", "manga/_history.json", "manga/_favorites.json", "reading_status.json",
            "source_groups.json", "saved_searches.json", "novel_cleaning_exceptions.json",
            "manga/_release_preferences.json",
        ):
            return obj
        return {"": obj}
    except (ValueError, TypeError, KeyError, AttributeError):
        pass  # An unreadable existing record can still be replaced from a verified point.
    return {"": raw}


def label(ident, row):
    name = " / ".join(ident) if isinstance(ident, tuple) else ident
    if isinstance(row, dict):
        values = [row.get(k) for k in ("book_title", "title", "label", "name", "note", "bookSourceName")]
        if "pct" in row:
            values.append(f"{row['pct']}%")
        if "page" in row:
            values.append(f"第 {row['page']} 页")
        return " · ".join(dict.fromkeys(str(v)[:120] for v in values if v)) or name
    return name


def compare(incoming, local, identity):
    rows = []
    for name in sorted(incoming.keys() | local.keys()):
        old = records(name, local.get(name))
        new = records(name, incoming.get(name))
        annotation = name.startswith("novel_annotations/")
        for ident in sorted(old.keys() | new.keys() or {""}, key=str):
            before, after = old.get(ident), new.get(ident)
            if name not in incoming:
                action = "包外保留"
            elif ident not in old:
                action = "新增" if name not in local or ident in new else "相同"
            elif ident not in new:
                action = "保留本地编辑" if annotation else "随文件替换移除"
            elif before == after:
                action = "相同"
            else:
                action = "保留本地编辑" if annotation else "替换"
            key = " / ".join(ident) if isinstance(ident, tuple) else ident
            rows.append(dict(action=action, category=category(name), path=name, record=key,
                             before=label(ident, before) if before is not None else "",
                             after=label(ident, after) if after is not None else ""))
    return dict(revision=revision(incoming, local, identity), rows=rows, excluded=EXCLUDED)


def seed_trial(root, local, live, incoming):
    # Only logical config records and the edition identity enter this private directory.
    # No live SQLite databases, chapter files, symlinks or media are shared with it.
    for name, raw in local.items():
        path = target(root, root / "sources", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    for name, raw in (local | incoming).items():
        if not name.startswith("novel_annotations/"):
            continue
        bundle = annotations.decode(raw, Path(name).stem)
        key = bundle["key"]
        book = live / "books" / key
        catalog = book / "_state.json"
        if book.is_symlink() or catalog.is_symlink() or not catalog.is_file():
            continue
        state = json.loads(catalog.read_bytes())
        if novel_annotations.edition_id(key, state) != bundle["edition"]:
            continue
        dest = root / "books" / key
        dest.mkdir(parents=True, exist_ok=True)
        identity = dict(book=state.get("book"), local_import=state.get("local_import"), chapters=[])
        (dest / "_state.json").write_text(json.dumps(identity), encoding="utf-8")


def read_trial(root):
    # Use the same progress-map reader and annotation adoption/listing as the normal library.
    lines = []
    for row in read_progress_map(root / "personal_shelves.json").get("groups", {}).values():
        lines.append("书架 · " + row["name"])
    for key, row in read_progress_map(root / "book_progress.json").items():
        lines.append("小说进度 · " + label(key, row))
    for path in sorted((root / "novel_annotations").glob("*.json")):
        bundle = annotations.decode(path.read_bytes(), path.stem)
        directory = root / "books" / bundle["key"]
        catalog = directory / "_state.json"
        if catalog.is_file() and novel_annotations.edition_id(directory.name, state := json.loads(catalog.read_bytes())) == path.stem:
            annotations.adopt(directory, state)
            for row in novel_annotations.list_items(directory, state, None):
                lines.append("批注 · " + label(row["id"], row))
        else:
            lines.append(f"{bundle['key']} · {len(bundle['items'])} 条批注待原书归位")
    for name in names_on_disk(root, root / "sources"):
        path = target(root, root / "sources", name)
        if not path.is_file() or name in ("book_progress.json", "personal_shelves.json"):
            continue
        for ident, value in records(name, path.read_bytes()).items():
            detail = label(ident, value)
            lines.append(f"{category(name)} · {detail or name}")
    return lines


def native_review(library, files, manifest_hash, expected=None, staging=None):
    """Chaquopy bridge. Incoming bytes are the native v1 validator's exact entries."""
    root = Path(library)
    incoming = {str(k): bytes(files.get(k)) for k in files.keySet().toArray()}
    for name, raw in incoming.items():
        obj = json.loads(raw)
        if not isinstance(obj, (list, dict)):
            raise ValueError(f"备份记录格式异常：{name}")
    local = current(root, root / "sources")
    if expected is None:
        return json.dumps(compare(incoming, local, manifest_hash), ensure_ascii=False)
    if expected != revision(incoming, local, manifest_hash):
        raise StaleReview()
    if staging:
        seed_trial(Path(staging), local, root, incoming)


def native_readback(staging):
    return json.dumps(read_trial(Path(staging)), ensure_ascii=False)
