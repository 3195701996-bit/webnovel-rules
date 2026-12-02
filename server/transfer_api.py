"""Preview, export, stage and commit a single book across the two reader clients."""

import contextlib
import os
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

from flask import Blueprint, jsonify, render_template, request, send_file

from engine import book_transfer as pack
from engine import annotation_archive, import_tags
from engine.novel_annotations import edition_id
from engine.txt_catalog import CatalogConflict, catalog_change
from engine.app_utils import InvalidProgressStore, atomic_write
from engine.manga.download_manager import MangaLibraryWriteError, _read_library_list
from server import state, manga_api, transfer_data as data

bp = Blueprint("transfer", __name__)
_commit = threading.RLock()


@bp.errorhandler(pack.TransferError)
def invalid(exc):
    return jsonify(error=str(exc)), exc.status


@bp.errorhandler(InvalidProgressStore)
def broken(_exc):
    return jsonify(error="个人记录文件无法读取，请检查备份"), 409


@bp.errorhandler(MangaLibraryWriteError)
def library_error(_exc):
    return jsonify(error="书库索引无法写入，可在存储恢复后重试导入"), 503


@bp.errorhandler(OSError)
def disk_error(exc):
    if exc.errno == 28:
        return jsonify(error="存储空间不足，请释放空间后重试"), 507
    return jsonify(error="文件读写失败，请检查存储后重试转移"), 503


def _identity(raw):
    kind, key = raw.get("kind"), pack.segment(raw.get("key"))
    if kind == "novel":
        return dict(kind=kind, key=key)
    if kind == "manga":
        source = pack.segment(raw.get("source"))
        return dict(
            kind=kind,
            key=pack.segment(state._norm_comic_id(source, key)),
            source=source,
        )
    raise pack.TransferError("请选择一本小说或漫画")


def _export_snapshot():
    meta = _identity(request.args)
    originals = meta["kind"] == "novel" and request.args.get("originals") == "1"
    files, personal, version = data.snapshot(meta, originals)
    summary = data.details(meta, files)
    if len(files) > pack.MAX_ENTRIES or summary["bytes"] > pack.MAX_BYTES:
        raise pack.TransferError("作品超过单书转移容量限制")
    meta.update(title=summary["title"], personal=personal, originals=originals)
    data.validate_personal(meta)
    return (
        meta,
        files,
        dict(
            **summary, revision=version, records=[k for k, v in personal.items() if v]
        ),
    )


@bp.get("/api/transfer/preview")
def export_preview():
    _, _, summary = _export_snapshot()
    return jsonify(summary)


@bp.get("/api/transfer/export")
def export_file():
    meta, files, summary = _export_snapshot()
    if request.args.get("revision") != summary["revision"]:
        raise pack.TransferError("作品或阅读记录已变化，请重新预览", 409)
    out = tempfile.TemporaryFile()
    try:
        length = write_export(out, meta, files, summary)
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", meta["title"])[:80] or "作品"
        response = send_file(
            out,
            as_attachment=True,
            download_name=name + ".wnbook",
            mimetype="application/octet-stream",
            conditional=False,
        )
        response.content_length = length
        response.call_on_close(out.close)
        return response
    except BaseException:
        out.close()
        raise


def write_export(out, meta, files, summary):
    pack.create(out, meta, files)
    if data.snapshot(meta, meta["originals"])[2] != summary["revision"]:
        raise pack.TransferError("导出期间作品已变化，请重新预览", 409)
    length = out.tell()
    out.seek(0)
    return length


def _stage_root():
    return Path(state.DATA_DIR) / ".transfers"


def _stage(token):
    if not re.fullmatch("[a-f0-9]{32}", token):
        raise pack.TransferError("找不到这次转移预览", 404)
    directory = _stage_root() / token
    if not (directory / "manifest.json").is_file():
        raise pack.TransferError("预览已结束，请重新选择转移包", 404)
    return directory


def _valid_topics(values):
    return isinstance(values, list) and len(values) <= 128 and all(
        isinstance(item, dict) and set(item) == {"origin", "topic"}
        and item["origin"] in ("source", "community", "publisher")
        and isinstance(item["topic"], str) and 0 < len(item["topic"]) <= 80 and item["topic"].strip()
        and not any(unicodedata.category(c) in ("Cc", "Cs") for c in item["topic"])
        for item in values)


def _valid_novel_metadata(book):
    from engine.publication_navigation import valid_target

    if not isinstance(book, dict):
        return False
    scalar_fields = {"name", "author", "intro", "cover", "toc_url", "book_url", "chapter_count",
                     "last_chapter", "update_time", "word_count", "source_uid", "language",
                     "page_direction", "epub_cover_notice"}
    for key, value in book.items():
        if key in scalar_fields:
            if isinstance(value, (list, dict)):
                return False
        elif key == "epub_volume_catalog":
            if type(value) is not int or value != 1:
                return False
        elif key == "epub_cover":
            if not isinstance(value, str) or (value and not pack.ASSET_NAME.fullmatch(value)):
                return False
        elif key == "tags":
            if not isinstance(value, list) or not all(isinstance(tag, str) for tag in value):
                return False
        elif key == "content_topics":
            if not _valid_topics(value):
                return False
        elif key == "publisher_accessibility":
            if not (isinstance(value, dict) and set(value) == {"summary", "features"}
                    and isinstance(value["summary"], str) and isinstance(value["features"], list)
                    and all(isinstance(feature, str) for feature in value["features"])):
                return False
        elif key == "publication_navigation":
            if not (isinstance(value, dict) and set(value) == {"pages", "landmarks"}
                    and all(isinstance(items, list) and all(map(valid_target, items)) for items in value.values())):
                return False
        else:
            return False
    return True


def _validate(meta, directory):
    identity = _identity(meta)
    if identity["key"] != meta["key"] or type(meta.get("originals")) is not bool:
        raise pack.TransferError("转移包作品身份无效")
    if (
        not isinstance(meta.get("title"), str)
        or not 0 < len(meta["title"]) <= 4096
        or any(ord(c) < 32 for c in meta["title"])
    ):
        raise pack.TransferError("书名无效")
    data.validate_personal(meta)
    manifest = {r["name"]: r for r in meta["files"]}
    novel = meta["kind"] == "novel"
    name = "_state.json" if novel else "_info.json"
    if name not in manifest:
        raise pack.TransferError("转移包缺少目录")
    catalog = data._json(directory / name)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("chapters"), list):
        raise pack.TransferError("作品目录无效")
    meta["chapters"] = len(catalog["chapters"])
    if novel:
        if not _valid_novel_metadata(catalog.get("book")):
            raise pack.TransferError("小说元数据包含不支持的字段")
        completed = catalog.get("completed", [])
        failed = catalog.get("failed", {})
        if (
            not isinstance(completed, list)
            or not all(isinstance(url, str) for url in completed)
            or not isinstance(failed, dict)
        ):
            raise pack.TransferError("小说下载记录无效")
        for ch in catalog["chapters"]:
            if (
                not isinstance(ch, dict)
                or not isinstance(ch.get("url"), str)
                or not isinstance(ch.get("name"), str)
            ):
                raise pack.TransferError("小说章节记录无效")
            pictures = ch.get("images", {})
            if not isinstance(pictures, dict) or any(
                not isinstance(v, dict)
                or not isinstance(v.get("file"), str)
                or not pack.ASSET_NAME.fullmatch(v["file"])
                for v in pictures.values()
            ):
                raise pack.TransferError("小说插图记录无效")
        local = catalog.get("local_import")
        has_volume_index = "epub_volume_catalog" in catalog["book"]
        if has_volume_index and (not isinstance(local, dict) or local.get("format") != "epub"):
            raise pack.TransferError("分卷目录需要原 EPUB 文件")
        if local is not None:
            if not isinstance(local, dict) or local.get("format") not in (
                "txt",
                "epub",
            ):
                raise pack.TransferError("本地小说格式无效")
            digest = local.get("sha256")
            if (
                not isinstance(digest, str)
                or not pack.HASH.fullmatch(digest)
                or meta["key"] != "local_" + digest
                or manifest.get("original." + local["format"], {}).get("sha256")
                != digest
            ):
                raise pack.TransferError("本地小说原件与作品身份不一致")
            if has_volume_index:
                from engine.epub_import import original_volume_catalog
                original = directory / "original.epub"
                stat = original.stat()
                try:
                    volumes = original_volume_catalog(original, digest,
                        (stat.st_ino, stat.st_size, stat.st_ctime_ns, stat.st_mtime_ns))
                except (ValueError, OSError) as exc:
                    raise pack.TransferError("无法核对原 EPUB 的分卷目录") from exc
                for chapter in catalog["chapters"]:
                    if (chapter.get("volume"), chapter.get("volume_id")) != volumes.get(chapter["url"], (None, None)):
                        raise pack.TransferError("分卷目录与所附原件不符")
            if "content_topics" in catalog["book"]:
                from engine.epub_import import original_subjects
                expected = []
                if local["format"] == "epub":
                    try:
                        expected = original_subjects(directory / "original.epub", digest)
                    except (ValueError, OSError) as exc:
                        raise pack.TransferError("无法核对原 EPUB 的出版主题") from exc
                if catalog["book"]["content_topics"] != expected:
                    raise pack.TransferError("题材标注与所附原件不符")
        if "annotations" in meta["personal"]:
            bundle = meta["personal"]["annotations"]
            annotation_archive.validate(bundle, key=meta["key"], edition=edition_id(meta["key"], catalog))
            annotation_archive.check_originals(directory, catalog, bundle)
    else:
        if (
            catalog.get("source") != meta["source"]
            or catalog.get("comic_id") != meta["key"]
        ):
            raise pack.TransferError("漫画目录与作品身份不一致")
        if (
            meta["source"] == "local_cbz"
            and manifest.get("original.cbz", {}).get("sha256") != meta["key"]
        ):
            raise pack.TransferError("原 CBZ 与作品身份不一致")
        for row in catalog["chapters"]:
            if not isinstance(row, dict):
                raise pack.TransferError("漫画章节记录无效")
            pack.segment(row.get("id"))


def _compare(meta):
    files, personal, version = data.snapshot(meta, meta["originals"])
    destination, _ = next(data.roots(meta))
    if not files:
        status = "conflict" if destination.exists() else "new"
    else:
        incoming = {r["name"]: r for r in meta["files"]}
        status = "identical" if files.keys() == incoming.keys() else "conflict"
        if status == "identical":
            import hashlib

            for name, value in files.items():
                row = incoming[name]
                if isinstance(value, bytes):
                    digest = hashlib.sha256(value).hexdigest()
                else:
                    if value[1][2] != row["size"]:
                        status = "conflict"
                        break
                    with value[0].open("rb") as stream:
                        digest = pack.copy_hash(stream, expected=row["size"])
                if digest != row["sha256"]:
                    status = "conflict"
                    break
    fields = [k for k, v in meta["personal"].items() if v]
    conflicts = [
        k for k in fields if personal.get(k) and personal[k] != meta["personal"][k]
    ]
    return dict(
        status=status,
        revision=version,
        records=fields,
        conflicts=conflicts,
        title=meta["title"],
        files=len(meta["files"]),
        bytes=sum(r["size"] for r in meta["files"]),
    )


def _prune(root):
    cutoff = time.time() - 86400
    for path in root.iterdir():
        if re.fullmatch("[a-f0-9]{32}", path.name) and path.stat().st_mtime < cutoff:
            shutil.rmtree(path, ignore_errors=True)


@bp.post("/api/transfer/import")
def preview_import():
    root = _stage_root()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=root) as upload:
        pack.copy_hash(request.stream, upload)
        upload.seek(0)
        return jsonify(stage_package(upload))


def stage_package(upload):
    root = _stage_root()
    root.mkdir(parents=True, exist_ok=True)
    token = uuid4().hex
    with _commit:
        _prune(root)
        directory = root / token
        payload = directory / "book"
        payload.mkdir(parents=True)
    try:
        meta = pack.unpack(upload, payload)
        _validate(meta, payload)
        summary = _compare(meta)
        atomic_write(str(directory / "manifest.json"), meta)
        atomic_write(str(directory / "review.json"), summary)
        return dict(**summary, token=token)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise


@bp.delete("/api/transfer/import/<token>")
def cancel_import(token):
    discard_package(token)
    return jsonify(ok=True)


def discard_package(token):
    with _commit:
        shutil.rmtree(_stage(token))


@contextlib.contextmanager
def _guard(meta):
    if meta["kind"] != "manga":
        directory, _ = next(data.roots(meta))
        try:
            with catalog_change(directory) if directory.is_dir() else contextlib.nullcontext():
                yield
        except CatalogConflict as exc:
            raise pack.TransferError("目标作品已变化，请重新预览", 409) from exc
        return
    keys = []
    try:
        for source in state.manga_source_aliases(meta["source"]):
            key = manga_api._manga_dl_key(source, meta["key"])
            if not manga_api._manga_dl.begin_media_delete(key):
                raise pack.TransferError("这部漫画有下载任务正在处理，请稍后再试", 409)
            keys.append(key)
        yield
    finally:
        for key in keys:
            manga_api._manga_dl.end_media_delete(key)


@bp.route("/api/transfer/import/<token>", methods=["POST"])
def commit_import(token):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise pack.TransferError("缺少导入预览")
    return jsonify(commit_package(token, body.get("revision")))


def commit_package(token, revision):
    with _commit:
        directory = _stage(token)
        meta = data._json(directory / "manifest.json")
        with _guard(meta):
            review = data._json(directory / "review.json")
            _, _, current_revision = data.snapshot(meta, meta["originals"])
            delivery = directory / "delivering.json"
            interrupted = delivery.exists()
            if (
                revision != review["revision"]
                or review["status"] == "conflict"
            ):
                raise pack.TransferError("请选择最新的可导入预览", 409)
            if current_revision == review["revision"]:
                status = review["status"]
            elif interrupted:
                status = _compare(meta)["status"]
                if status != "identical":
                    raise pack.TransferError("中断后目标内容已变化，请重新预览", 409)
            else:
                raise pack.TransferError(
                    "目标书库有变化，请重新预览。已有作品已保留。", 409
                )
            dest, _ = next(data.roots(meta))
            listed = False
            if meta["kind"] == "manga":
                try:
                    library = _read_library_list(manga_api.MANGA_LIBRARY_FILE)
                except FileNotFoundError:
                    library = []
                except (TypeError, ValueError) as exc:
                    raise pack.TransferError(
                        "漫画书库索引损坏，已保留原文件", 409
                    ) from exc
                listed = any(
                    row.get("source") in state.manga_source_aliases(meta["source"])
                    and row.get("comic_id") == meta["key"]
                    for row in library
                )
            if not interrupted:
                atomic_write(str(delivery), {"revision": review["revision"]})
            annotations = meta["personal"].get("annotations")
            if annotations:
                target = directory / "book" if status == "new" else dest
                annotation_archive.merge_transfer(target, dest, annotations)
            if status == "new":
                staged = directory / "book"
                if meta["kind"] == "novel":
                    catalog = data._json(staged / "_state.json")
                    fmt = (catalog.get("local_import") or {}).get("format", "download")
                else:
                    fmt = "cbz" if meta["source"] == "local_cbz" else "download"
                import_tags.record_intake(staged, "transfer", fmt)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.rename(staged, dest)
            origin = import_tags.read_intake(dest)
            if meta["kind"] == "manga":
                source, key = meta["source"], meta["key"]
                if not listed:
                    count = sum(
                        bool(pack.PAGE.fullmatch(x["name"].split("/")[-1]))
                        for x in meta["files"]
                    )
                    manga_api._manga_dl._write_library(
                        SimpleNamespace(name=state._manga_adapter_name(source)),
                        manga_api._manga_dl_key(source, key),
                        meta["title"],
                        f"/api/manga/{source}/{key}/cover?catalog=local",
                        meta["chapters"],
                        count,
                        tag_directory=state.DATA_DIR, tag_origin=origin, tag_created=False,
                    )
                state._invalidate_manga_download_scan(source, key)
                state._manga_catalog_invalidate(source, key)
                if source == "local_cbz":
                    (dest / ".registered").touch()
            ident = import_tags.work_id(meta["kind"], meta["key"], meta.get("source", ""))
            import_tags.intake(state.DATA_DIR, ident, origin)
            data.restore_records(meta)
            shutil.rmtree(directory)
            return dict(ok=True, **_identity(meta))


@bp.get("/transfer")
def transfer_page():
    return render_template("transfer.html")
