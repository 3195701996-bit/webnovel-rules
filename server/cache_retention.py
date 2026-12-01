"""Explicit per-work retention of completed local reading, with a revision-bound preview."""

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import ExitStack, closing, nullcontext
from pathlib import Path

from flask import jsonify, request
from werkzeug.exceptions import NotFound

from engine import cleaning_review, novel_locations, novel_recap, txt_catalog
from engine.app_utils import (
    InvalidProgressStore,
    cache_key_of,
    file_fingerprint,
    read_progress_map,
    text_write_lock,
)
from engine.manga.download_manager import _is_volume_only, _sort_chapters
from engine.manga.manager import adapter_class, local_only_work
from engine.manga.media_files import linked_book
from engine.novel_annotations import edition_id
from server import manga_api as manga
from server import novel_api as novels
from server import state, storage


class RetentionError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        ).encode()
    ).hexdigest()


def valid_policy(value):
    if not isinstance(value, dict) or type(value.get("enabled")) is not bool:
        raise RetentionError("请选择是否启用这本书的缓存回收")
    latest = value.get("keep_latest")
    if type(latest) is not int or not 0 <= latest <= 1000:
        raise RetentionError("保留数量须为 0 到 1000 的整数")
    return {"enabled": value["enabled"], "keep_latest": latest}


def work_of(work):
    if not isinstance(work, dict) or work.get("kind") not in ("novel", "manga"):
        raise RetentionError("请选择需要管理的小说或漫画")
    key = work.get("key")
    source = work.get("source") if work["kind"] == "manga" else ""
    for value in [key, source] if work["kind"] == "manga" else [key]:
        if (
            not isinstance(value, str)
            or not value
            or len(value) > 512
            or value.startswith(".")
            or ".." in value
            or any(c in value for c in "/\\\x00")
        ):
            raise RetentionError("本地书籍标识无效")
    if source:
        if ":" in source:
            raise RetentionError("来源标识无效")
        try:
            key = state._safe_comic_id(source, key)
        except NotFound as error:
            raise RetentionError("本地漫画标识无效") from error
        source = manga.manga_identity_source(source)
    return work["kind"], source, key


def policy_work(work):
    kind, source, key = work
    if kind == "novel":
        folder = Path(novels.BOOKS_DIR) / key
        path = folder / "_state.json"
        if folder.is_symlink() or path.is_symlink():
            raise RetentionError("本地作品路径需核对", 409)
        snapshot = state.load_book_state(str(path))
        if not isinstance(snapshot, dict) or not snapshot:
            raise RetentionError("本机没有这本小说", 404)
        return edition_id(key, snapshot), snapshot
    return digest([kind, source, key]), None


def policy_at(db, identity):
    row = db.execute(
        "SELECT enabled,keep_latest,revision FROM policies WHERE identity=?",
        (identity,),
    ).fetchone()
    if not row:
        return {"enabled": False, "keep_latest": 3}, "0"
    return {"enabled": bool(row[0]), "keep_latest": row[1]}, str(row[2])


def receipt(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        return None
    return file_fingerprint(st), st.st_size


def novel_rows(work, snapshot, policy):
    _, _, key = work
    folder = Path(novels.BOOKS_DIR) / key
    book = snapshot.get("book") or {}
    if snapshot.get("local_import") or any(folder.glob("original.*")):
        return [], 0, "本地导入的小说保留全部章节。"
    url = book.get("book_url")
    source_uid = book.get("source_uid") or key.rsplit("_", 1)[0]
    source = novels.get_by_uid(source_uid) if isinstance(source_uid, str) else None
    if (
        not isinstance(url, str)
        or not url.startswith(("http://", "https://"))
        or not source
        or not source.get("enabled", True)
    ):
        return [], 0, "这本书缺少可重新下载的书源，保留全部章节。"
    entries = snapshot.get("chapters")
    if (
        not isinstance(entries, list)
        or not all(isinstance(entry, dict) for entry in entries)
        or not isinstance(snapshot.get("failed") or {}, dict)
        or not isinstance(snapshot.get("completed") or [], list)
    ):
        raise RetentionError("无法核对本书的章节目录，请刷新后重试", 409)
    urls = novel_locations.chapter_urls(entries)
    ambiguous = novel_locations.ambiguous_cache_keys(urls)
    candidates = {}
    total = 0
    for n, (entry, url) in enumerate(zip(entries, urls), 1):
        if not url:
            continue
        filename = cache_key_of(url)
        if filename in ambiguous:
            continue
        path = folder / (filename + ".cache")
        proof = receipt(path)
        if not proof:
            continue
        total += 1
        candidates[url] = (
            path,
            proof[0],
            novel_locations.chapter_name(entry, n),
            entry,
        )
    if policy["keep_latest"]:
        for url in list(candidates)[-policy["keep_latest"] :]:
            candidates.pop(url)
    kept_originals = cleaning_review.kept_ids(folder)
    for url, (_, _, _, entry) in list(candidates.items()):
        if (
            not url.startswith(("https://", "http://"))
            or cleaning_review.chapter_id(entry) in kept_originals
        ):
            candidates.pop(url)
    progress = read_progress_map(novels.BOOK_PROGRESS_FILE).get(key)
    if progress:
        cursor = novel_locations.resume_position(entries, progress)
        if not cursor.get("chapter_url") or cursor.get("needs_selection"):
            return [], total, "请先在目录中确认续读章节。"
        candidates.pop(cursor["chapter_url"], None)
    if not candidates:
        return [], total, ""
    complete, current = novel_recap.fully_displayed(folder, snapshot, candidates)
    selected = []
    for index, url in enumerate(urls, 1):
        if url in complete and url != current:
            _, stamp, name, _ = candidates[url]
            selected.append(
                ({"id": url, "name": name, "bytes": stamp[2]}, (index, stamp))
            )
    return selected, total - len(selected), ""


_PAGE = re.compile(r"\d+\.(?:jpe?g|png|gif|webp|bmp|avif)", re.IGNORECASE)


def manga_files(bases, cid):
    proof, size = [], 0
    for _, base in bases:
        path = Path(base) / cid
        if path.is_symlink():
            return None
        if path.exists():
            if not path.is_dir():
                return None
            for f in sorted(path.iterdir()):
                if not (_PAGE.fullmatch(f.name) or f.name == "_processed.json"):
                    return None
                stamp = receipt(f)
                if not stamp:
                    return None
                proof.append((str(f), stamp[0]))
                size += stamp[1]
        index = Path(base) / (cid + "_imgs.json")
        if os.path.lexists(index):
            stamp = receipt(index)
            if not stamp:
                return None
            proof.append((str(index), stamp[0]))
            size += stamp[1]
    return (size, proof) if proof else None


def manga_rows(work, policy):
    _, source, key = work
    if source.startswith("local_") or local_only_work(source, key):
        return [], 0, "本地导入或已停止提供在线阅读的作品保留全部章节。"
    state._load_manga_adapters()
    if adapter_class(source) is None:
        return [], 0, "当前设备缺少这部作品的漫画源，保留全部章节。"
    bases = state._manga_media_bases(source, key)
    if any(linked_book(root, Path(base).parent.name, key) for root, base in bases):
        return [], 0, "作品目录是链接，请核对存储位置。"
    manifests = state._manga_book_manifests(bases, strict=True)
    if any((Path(base) / "original.cbz").exists() for _, base in bases) or any(
        m.get("local_import") for m in manifests.values()
    ):
        return [], 0, "本地导入的漫画保留全部章节。"
    complete = set(manga._scan_downloaded_chapters(source, key))
    known = state._manga_local_chapter_rows(manifests)
    archived = {
        str(row["id"])
        for m in manifests.values()
        for row in state._manga_manifest_chapters(m)
        if row.get("local_archive")
    }
    rows = [row for cid, row in known.items() if cid in complete]
    vols = _sort_chapters([r for r in rows if _is_volume_only(r["name"])])
    sequence = vols + _sort_chapters(
        [r for r in rows if not _is_volume_only(r["name"])]
    )
    history = (
        manga._manga_identity_record(
            read_progress_map(manga.MANGA_HISTORY_FILE), source, key
        )
        or {}
    )
    read = set(history.get("read_chapter_ids") or ())
    read.update(
        str(r["id"])
        for r in history.get("read_chapters") or ()
        if isinstance(r, dict) and r.get("id")
    )
    current = history.get("chapter_id")
    if current is not None and not isinstance(current, (str, int)):
        return [], len(complete), "请先打开当前续读话，确认本地章节身份。"
    if current is not None:
        current = str(current)
    if (
        history
        and current not in known
        and (history.get("chapter_label") or history.get("idx") is not None)
    ):
        return [], len(complete), "请先打开当前续读话，确认本地章节身份。"
    protected = (
        {r["id"] for r in sequence[-policy["keep_latest"] :]}
        if policy["keep_latest"]
        else set()
    )
    protected.update(archived)
    protected.add(current)
    selected = []
    for row in sequence:
        cid = row["id"]
        if (
            cid in protected
            or cid not in read
            or cid.startswith(".")
            or "/" in cid
            or "\\" in cid
            or ".." in cid
            or "\x00" in cid
        ):
            continue
        media = manga_files(bases, cid)
        if media:
            selected.append(
                ({"id": cid, "name": row["name"], "bytes": media[0]}, media[1])
            )
    return selected, len(complete) - len(selected), ""


def plan(work, identity, snapshot, policy, generation):
    kind = work[0]
    if policy["enabled"]:
        rows, kept, reason = (
            novel_rows(work, snapshot, policy)
            if kind == "novel"
            else manga_rows(work, policy)
        )
    else:
        rows, kept, reason = [], 0, "本书已排除，所有本地章节都会保留。"
    result = {
        "policy": policy,
        "policy_revision": generation,
        "protected_reason": reason,
        "kept_count": kept,
        "revision": digest([work, identity, generation, rows, reason]),
        "chapters": [r for r, _ in rows],
        "candidate_bytes": sum(r["bytes"] for r, _ in rows),
    }
    return result


def apply(work, snapshot, ids):
    kind, source, key = work
    if kind == "manga":
        response = manga._delete_manga_chapters_reserved(source, key, ids, "disk")
        if isinstance(response, tuple):
            response, status = response
            data = response.get_json()
            if "failed_ids" in data and not data.get("missing"):
                failed = set(data["failed_ids"])
                data["removed"] = [cid for cid in ids if cid not in failed]
            return jsonify(data), status
        data = response.get_json()
        if data["missing"]:
            raise RetentionError("所选章节已变化，请刷新预览", 409)
        return jsonify(ok=True, removed=ids, freed_bytes=data["freed_bytes"])
    if key in storage._running_novel_book_keys():
        raise RetentionError("这本小说正在下载，请在任务结束后重试", 409)
    wanted = set(ids)
    indices = [
        n
        for n, url in enumerate(novel_locations.chapter_urls(snapshot["chapters"]), 1)
        if url in wanted
    ]
    kept, notes = [], []
    freed = storage._clear_chapter_caches(
        Path(novels.BOOKS_DIR) / key / "_state.json", None, indices, [], kept, notes
    )
    missing = [
        url
        for url in ids
        if not (Path(novels.BOOKS_DIR) / key / (cache_key_of(url) + ".cache")).exists()
    ]
    if kept or len(missing) != len(ids) or any("回写失败" in n for n in notes):
        return jsonify(
            ok=False,
            error="部分本地内容或目录未完成更新，请刷新后重试",
            removed=missing,
            freed_bytes=freed,
        ), 500
    return jsonify(ok=True, removed=ids, freed_bytes=freed)


def handle(action):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(ok=False, error="需要提供作品"), 400
    try:
        work = work_of(body.get("work"))
        root = Path(state.DATA_DIR)
        root.mkdir(parents=True, exist_ok=True)
        database = root / "cache_retention.sqlite3"
        if database.is_symlink():
            raise RetentionError("本地保留规则存储路径无效", 409)
        ids = body.get("chapter_ids")
        if action == "apply" and (
            not isinstance(ids, list)
            or not ids
            or not all(isinstance(v, str) and 0 < len(v) <= 8192 for v in ids)
            or len(set(ids)) != len(ids)
        ):
            raise RetentionError("请选择明确的本地章节")
        context = nullcontext(True)
        if action == "apply":
            if work[0] == "manga":
                context = manga._manga_dl.reserve_work_media_delete(
                    manga._manga_dl_key(work[1], work[2])
                )
            else:
                context = txt_catalog.catalog_change(Path(novels.BOOKS_DIR) / work[2])
        with (
            context as reserved,
            closing(sqlite3.connect(database, timeout=15)) as db,
            db,
            ExitStack() as guards,
        ):
            if action == "apply" and work[0] == "manga" and not reserved:
                raise RetentionError("该漫画仍有下载任务，请稍后重试", 409)
            db.execute(
                "CREATE TABLE IF NOT EXISTS policies(identity TEXT PRIMARY KEY,enabled INTEGER,keep_latest INTEGER,revision INTEGER)"
            )
            db.execute("BEGIN" if action == "preview" else "BEGIN IMMEDIATE")
            identity, snapshot = policy_work(work)
            policy, generation = policy_at(db, identity)
            if action == "policy":
                cfg = valid_policy(body.get("policy"))
                if body.get("revision") != generation:
                    raise RetentionError("保留规则已变化，请刷新后重试", 409)
                gen = int(generation) + 1
                db.execute(
                    "INSERT OR REPLACE INTO policies VALUES(?,?,?,?)",
                    (identity, cfg["enabled"], cfg["keep_latest"], gen),
                )
                return jsonify(ok=True, policy=cfg, policy_revision=str(gen))
            if action == "apply" and work[0] == "novel":
                folder = Path(novels.BOOKS_DIR) / work[2]
                # Writers use these same reentrant stripes for chapter downloads, cleaning and recovery.
                locks = {
                    text_write_lock(folder / (cache_key_of(url) + ".cache"))
                    for url in ids
                }
                for lock in sorted(locks, key=id):
                    guards.enter_context(lock)
            preview = plan(work, identity, snapshot, policy, generation)
            if action == "preview":
                return jsonify(ok=True, **preview)
            if not policy["enabled"] or body.get("revision") != preview["revision"]:
                raise RetentionError("候选章节或保留规则已变化，请重新预览", 409)
            if not set(ids).issubset(r["id"] for r in preview["chapters"]):
                raise RetentionError("只能回收本次预览中明确选中的章节")
            return apply(work, snapshot, ids)
    except RetentionError as exc:
        return jsonify(ok=False, error=str(exc)), exc.status
    except (
        OSError,
        sqlite3.Error,
        InvalidProgressStore,
        txt_catalog.CatalogConflict,
        ValueError,
    ):
        return jsonify(
            ok=False, error="当前本地书库或阅读记录无法核对，请刷新后重试"
        ), 409
