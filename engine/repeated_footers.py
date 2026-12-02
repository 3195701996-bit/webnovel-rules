"""Book-local review of repeated boundary lines. Frequency alone never authorizes an edit."""
from collections import Counter
from contextlib import ExitStack
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from . import cleaning_batches
from .app_utils import cache_key_of, text_write_lock
from .chapter_edges import edges, line_key, trim_edges
from .cleaning_review import chapter_id, kept_ids
from .cleaning_rules import ReviewError
from .reading_time import image_markers
from .text_recovery import rule_original, save_cleaned_cache

PAGE_SIZE = 25


def _raw(path):
    if path.is_symlink():
        raise ReviewError("章节缓存路径异常", 409)
    with path.open(encoding="utf-8", newline="") as stream:
        return stream.read()


def _inspect(path, name, markers):
    raw = _raw(path)
    lines = raw.splitlines()
    chapter = {"name": name, "images": dict.fromkeys(markers)}
    hits = tuple((side, lines[i].strip(), before, after) for side, i, before, after in edges(lines, chapter))
    return hashlib.sha256(raw.encode()).hexdigest(), hits


@lru_cache(maxsize=4096)
def _cached(path, name, markers, stamp):
    # Cache only two short contexts, never a whole chapter. Writes re-read actual bytes.
    return _inspect(path, name, markers)


def _identity(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _file(directory, chapter):
    return directory / (cache_key_of(chapter["url"]) + ".cache")


def _valid(ch):
    return isinstance(ch, dict) and isinstance(ch.get("url"), str) and bool(ch["url"])


def scan(directory, chapters, *, fresh=False):
    directory = Path(directory)
    if directory.is_symlink():
        raise ReviewError("书籍路径异常", 409)
    counts = Counter(_file(directory, ch) for ch in chapters if _valid(ch))
    kept = kept_ids(directory)
    groups = {}
    digests = {}
    revision = hashlib.sha256(str(directory.resolve()).encode())
    for index, ch in enumerate(chapters, 1):
        if not _valid(ch):
            continue
        cid = chapter_id(ch)
        name = str(ch.get("name") or "")
        path = _file(directory, ch)
        markers = tuple(sorted(image_markers(ch)))
        eligible = cid not in kept and counts[path] == 1
        stamp = None
        if eligible:
            if path.is_symlink():
                raise ReviewError("章节缓存路径异常", 409)
            try:
                st = path.stat()
            except FileNotFoundError:
                pass
            else:
                stamp = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        digest, hits = "", ()
        if stamp is not None:
            digest, hits = _inspect(path, name, markers) if fresh else _cached(path, name, markers, stamp)
            digests[index] = digest
        revision.update(_identity(index, cid, name, markers, eligible, digest).encode())
        chapter_groups = set()
        for side, text, before, after in hits:
            key = line_key(text)
            group = groups.setdefault(key, dict(id=key, text=text, chapters=0, matches=[]))
            if key not in chapter_groups:
                chapter_groups.add(key)
                group["chapters"] += 1
            group["matches"].append(dict(id=_identity(cid, side, key), index=index, name=name,
                                         position=side, text=text, before=before, after=after))
    return revision.hexdigest(), digests, {k: g for k, g in groups.items() if g["chapters"] >= 3}


def _group(group):
    return {k: group[k] for k in ("id", "text", "chapters")} | {"hits": len(group["matches"])}


def _page(items, page):
    pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    if not 1 <= page <= pages:
        raise ReviewError("页码超出当前范围，请重新查看")
    return dict(items=items[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], pages=pages, page=page, total=len(items))


def listing(directory, chapters, page, group=None, expected=None):
    revision, digests, groups = scan(directory, chapters)
    result = dict(ok=True, revision=revision, scanned=len(digests))
    if (expected is not None and expected != revision) or (group is not None and not expected):
        raise ReviewError("章节、正文或保留设置已变化，请重新查找", 409)
    if group is None:
        items = sorted((_group(g) for g in groups.values()), key=lambda g: (-g["chapters"], g["text"]))
    else:
        if group not in groups:
            raise ReviewError("所选文字不在这次预览中", 409)
        result["group"] = _group(groups[group])
        items = groups[group]["matches"]
    return result | _page(items, page)


def apply(directory, chapters, expected, group, exclude):
    directory = Path(directory)
    if (not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected)
            or not isinstance(group, str) or not re.fullmatch(r"[a-f0-9]{64}", group)
            or not isinstance(exclude, list) or any(not isinstance(i, str) for i in exclude)):
        raise ReviewError("请先核对这一组文字，再确认清洗")
    with ExitStack() as locks:
        stripes = {text_write_lock(_file(directory, c)) for c in chapters if _valid(c)}
        for lock in sorted(stripes, key=id):
            locks.enter_context(lock)
        revision, digests, groups = scan(directory, chapters, fresh=True)
        if expected != revision or group not in groups:
            raise ReviewError("章节、正文或保留设置已变化，请重新查找", 409)
        matches = groups[group]["matches"]
        skipped = set(exclude)
        if not skipped <= {m["id"] for m in matches}:
            raise ReviewError("保留项不属于这组文字，请重新核对", 409)
        selected = {}
        for m in matches:
            if m["id"] not in skipped:
                selected.setdefault(m["index"], []).append([m["position"], group])
        if not selected:
            raise ReviewError("请至少选择一处需要移除的文字")
        origins = {}

        def editions():
            for index, pairs in selected.items():
                ch = chapters[index - 1]
                ident = chapter_id(ch)
                path = _file(directory, ch)
                raw = _raw(path)
                if hashlib.sha256(raw.encode()).hexdigest() != digests[index]:
                    raise ReviewError("章节内容已变化，请重新查找", 409)
                after = trim_edges(raw, ch, pairs)
                if len(raw.splitlines()) - len(after.splitlines()) != len(pairs):
                    raise ReviewError("章节内容已变化，请重新查找", 409)
                _, origin = rule_original(directory, path.name, raw)
                if origin is not None:
                    old = origin if isinstance(origin, dict) else {"original": origin, "edges": []}
                    origins[ident] = {"original": old["original"], "edges": old["edges"] + pairs}
                yield {"id": ident, "index": index, "name": str(ch.get("name") or "")}, raw, after

        db = locks.enter_context(cleaning_batches.store(directory, create=True))
        batch = cleaning_batches.prepare(db, editions())
        changed = removed = 0
        failed = []
        for record in cleaning_batches.chapters(db, batch)[1]:
            ident, index = record["id"], record["position"]
            origin = origins.get(ident)
            cleaning_batches.mark(db, batch, ident, "writing")
            try:
                save_cleaned_cache(directory, _file(directory, chapters[index - 1]).name,
                                   cleaning_batches.read_edition(db, record["before_sha256"]),
                                   cleaning_batches.read_edition(db, record["after_sha256"]),
                                   track_rules=origin is not None, origin=origin)
            except (OSError, ValueError) as exc:
                cleaning_batches.mark(db, batch, ident, "failed", str(exc))
                failed.append(dict(index=index, reason="章节未能保存，请核对后重试"))
                continue
            cleaning_batches.mark(db, batch, ident, "applied")
            changed += 1
            removed += len(selected[index])
    return dict(ok=True, batch_id=batch, changed=changed, removed=removed, failed=failed)
