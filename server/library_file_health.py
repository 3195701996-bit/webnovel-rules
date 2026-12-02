"""On-demand integrity checks and resumable, single-file repairs of the owner's manga."""

from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import uuid

from flask import Blueprint, jsonify, render_template, request, send_file

from engine.app_utils import atomic_write
from engine.book_transfer import segment
from engine.manga import local_cbz
from engine.manga.download_manager import _read_library_list
from engine.manga.image_validation import MAX_PAGE, page_info
from server import manga_api, manga_file_receipts as receipts, state

bp = Blueprint("library_file_health", __name__)
FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "AVIF")
EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif", "AVIF": ".avif"}
PAGE = re.compile(r"([0-9]{1,6})\.(jpg|jpeg|png|webp|gif|avif)\Z", re.I)
MAX_SLOTS = 20_000


class Changed(ValueError):
    pass


@bp.errorhandler(Changed)
def conflict(error):
    return jsonify(error=str(error)), 409


@bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400


@bp.errorhandler(OSError)
def io_error(error):
    return jsonify(error="无法访问本地文件，请检查存储空间和读写权限后重试"), 503


def _stamp(path):
    try:
        s = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(s.st_mode):
        raise ValueError("文件不是普通文件，请检查本地目录")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_page(path):
    stamp = _stamp(path)
    if not stamp or stamp[2] > MAX_PAGE:
        raise ValueError("图片缺失或过大")
    with path.open("rb") as stream:
        data = stream.read(stamp[2])
        if stream.read(1) or len(data) != stamp[2]:
            raise Changed("图片在核验期间发生变化")
    return page_info(data, path.name, FORMATS)[0]


def _books():
    try:
        rows = _read_library_list(state.MANGA_LIBRARY_FILE)
    except FileNotFoundError:
        return {}
    result = {}
    for row in rows:
        if not row.get("source") or not row.get("comic_id"):
            raise ValueError("下载书架索引缺少作品标识")
        source, cid = segment(row["source"]), segment(str(row["comic_id"]))
        source = state.manga_identity_source(source)
        result[source, cid] = {"source": source, "comic_id": cid, "title": row.get("title") or cid}
    return result


def _rooted(root, path):
    root, path = Path(root), Path(path)
    clean = root.resolve().joinpath(*(segment(p) for p in path.relative_to(root).parts))
    if clean.resolve() != clean:
        raise ValueError("媒体目录包含链接，无法安全检查")
    return clean


def _scan(source, cid):
    if (source, cid) not in _books():
        raise Changed("作品已离开下载书架，请重新检查")
    bases = state._manga_media_bases(source, cid)
    for root, base in bases:
        _rooted(root, base)
    manifests = state._manga_book_manifests(bases, strict=True)
    chapters = state._manga_local_chapter_rows(manifests)
    candidates, expected = state._manga_download_candidates(bases, manifests, None)
    issues, notices = [], []

    def add(kind, target, *, chapter="", index=None, label="", context=(), **details):
        observed = _stamp(target)
        parent = target.parent.stat() if target.parent.is_dir() else None
        directory = (parent.st_dev, parent.st_ino) if parent else None
        token = receipts.key(source, cid, kind, chapter, index, str(target), directory, observed, context)
        issues.append(
            (
                {
                    "id": token,
                    "kind": kind,
                    "chapter_id": chapter,
                    "chapter": label,
                    "page": None if index is None else index + 1,
                    **details,
                },
                target,
            )
        )

    base = _rooted(*bases[0])
    if source == local_cbz.SOURCE:
        original = base / "original.cbz"
        if not re.fullmatch(r"[a-f0-9]{64}", cid):
            notices.append("旧书缺少可验证的原包摘要")
        elif (
            _stamp(original) is None
            or original.stat().st_size > local_cbz.MAX_ARCHIVE
            or _digest(original) != cid
        ):
            add("archive", original, reason="changed" if original.exists() else "missing")
        if not manifests.get((bases[0][1], "_info.json")):
            notices.append("章节目录缺失，请用原包重新导入以恢复本地阅读页")
        for chapter in chapters:
            if chapter not in candidates and expected.get(chapter):
                folder = _rooted(bases[0][0], Path(bases[0][1]) / segment(chapter))
                candidates[chapter] = [(str(folder), expected[chapter])]
    for chapter_id, copies in candidates.items():
        segment(chapter_id)
        names = {}
        counts = expected.get(chapter_id, set())
        label = chapters.get(chapter_id, {}).get("name") or chapter_id
        if len(counts) > 1:
            notices.append(f"{label} 的本地副本页数不一致，请核对版本")
            continue
        for directory, _ in copies:
            folder = Path(directory).parent.resolve() / segment(chapter_id)
            if folder.is_symlink():
                raise ValueError("章节目录包含链接")
            if not folder.is_dir():
                continue
            for leaf in sorted(folder.iterdir()):
                m = PAGE.fullmatch(leaf.name)
                if m:
                    idx = int(m[1])
                    names.setdefault(idx, []).append(leaf)
        total = next(iter(counts), max(names, default=-1) + 1)
        if total > MAX_SLOTS or max(names, default=0) >= MAX_SLOTS:
            notices.append(f"{label} 的页数超过本次可核验范围")
            continue
        if not counts:
            notices.append(f"{label} 缺少总页数记录，只核验已有页和中间缺口")
        for index in sorted(set(range(total)) | names.keys()):
            paths = names.get(index, [])
            if not paths:
                target = Path(copies[0][0]).resolve() / f"{index:04d}.png"
                add("missing_page", target, chapter=chapter_id, index=index, label=label, context=total)
            for path in paths:
                try:
                    _read_page(path)
                except Changed:
                    raise
                except ValueError:
                    if path.is_symlink():
                        raise
                    add("damaged_page", path, chapter=chapter_id, index=index, label=label, context=total)
    if not candidates:
        notices.append("当前没有可核验的已下载章节")
    ext, revision = receipts.cover_failure(source, cid)
    if ext:
        if ext not in EXTENSIONS.values():
            raise ValueError("封面写入记录无法核验")
        target = Path(state._manga_media_root(source, cid)).resolve() / ("cover" + ext)
        add("cover_write", target, context=revision, cover_only=not issues and not notices, format=ext)
    return issues, notices


@bp.get("/library/file-health")
def screen():
    return render_template("library_file_health.html")


def _job(job):
    if not re.fullmatch("[a-f0-9]{32}", job):
        raise ValueError("无效的修复记录")
    directory = receipts.area("pending") / job
    if directory.is_symlink():
        raise ValueError("修复记录目录包含链接")
    return directory


def _public(record):
    return {k: v for k, v in record.items() if k not in ("base", "leaf", "publishing")}


def _pending():
    root = receipts.area("pending")
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if re.fullmatch("[a-f0-9]{32}", path.name):
                try:
                    yield _record(path.name)
                except Changed:
                    continue
                except (ValueError, OSError):
                    yield {"job": path.name, "invalid": True}


def _record(job):
    path = _job(job) / "record.json"
    if not _stamp(path):
        raise Changed("这份修复记录已结束，请刷新")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        fields = ("source", "comic_id", "id", "kind", "chapter_id", "sha256", "leaf", "extension")
        if (
            not isinstance(record, dict)
            or record.get("job") != job
            or not all(isinstance(record.get(k), str) for k in fields)
            or type(record.get("base")) is not int
            or not 0 <= record["base"] < 4
        ):
            raise ValueError("修复记录无法核验，请取消并重新选择副本")
        return record
    except FileNotFoundError:
        raise Changed("这份修复记录已结束，请刷新") from None


@bp.get("/api/library/file-health")
def library():
    books = _books()
    return jsonify(books=list(books.values()), pending=[_public(item) for item in _pending()])


@bp.get("/api/library/file-health/<source>/<cid>")
def check(source, cid):
    manager = manga_api._manga_dl
    if any(
        manager.status(f"{alias}:{cid}").get("status") in ("queued", "running", "cancel")
        or manager.is_media_deleting(f"{alias}:{cid}")
        for alias in state.manga_source_aliases(source)
    ):
        return jsonify(issues=[], notices=["作品正在下载或整理，请完成后再核验"])
    issues, notices = _scan(source, cid)
    return jsonify(issues=[row for row, _ in issues], notices=notices)


def _upload(stream, path, limit):
    digest = hashlib.sha256()
    with path.open("xb") as out:
        while block := stream.read(128 * 1024):
            if out.tell() + len(block) > limit:
                raise ValueError("所选文件超过允许的大小")
            out.write(block)
            digest.update(block)
        out.flush()
        os.fsync(out.fileno())
    return digest.hexdigest()


def _validate_copy(source, cid, row, upload, digest):
    if row["kind"] == "archive":
        if digest != cid:
            raise ValueError("所选 CBZ 与这本书导入时的摘要不符，原文件已保留")
        # An exact match is byte-identical to the archive validated by the original importer.
        return ".cbz"
    fmt = _read_page(upload)
    if source == local_cbz.SOURCE and row["kind"] != "cover_write":
        from server.imported_file import open_original
        from zipfile import ZipFile

        original = Path(state.MANGA_DOWNLOADS_DIR, source, cid, "original.cbz")
        with open_original(original, cid) as stream, ZipFile(stream) as archive:
            _, catalog, _, _, _ = local_cbz._archive_catalog(archive)
            for chapter, _, pages in catalog:
                if chapter == row["chapter_id"] and row["page"] <= len(pages):
                    with archive.open(pages[row["page"] - 1]) as page:
                        if hashlib.file_digest(page, "sha256").hexdigest() == digest:
                            break
                    raise ValueError("图片内容与本册原页不符")
            else:
                raise ValueError("本册原包无法确认该页，请先修复原包")
    return EXTENSIONS[fmt]


@bp.post("/api/library/file-health/<source>/<cid>/stage")
def stage(source, cid):
    issues, _ = _scan(source, cid)
    match = next(((row, path) for row, path in issues if row["id"] == request.args.get("issue")), None)
    if not match:
        raise Changed("检查结果已变化，请重新检查")
    row, target = match
    job = uuid.uuid4().hex
    destination = _job(job)
    root = destination.parent
    root.mkdir(parents=True, exist_ok=True)
    with manga_api._repair_txn_lock(str(root / ".staging")):
        # Only this writer owns incomplete uploads. A previous process may have died
        # before it could publish the verified copy and record together.
        for orphan in root.glob(".upload-*"):
            if not orphan.is_symlink() and orphan.is_dir():
                shutil.rmtree(orphan)
        with tempfile.TemporaryDirectory(dir=root, prefix=".upload-") as tmp:
            prepared = Path(tmp) / "ready"
            prepared.mkdir()
            payload = prepared / "copy"
            filename = Path(request.args.get("filename", "").replace("\\", "/")).name[:200]
            filename = filename if filename.isprintable() else ""
            if row["kind"] == "archive" and filename.casefold().endswith(".cbr"):
                from engine.manga.cbr import reading_copy

                incoming = reading_copy(request.stream)
            else:
                incoming = nullcontext(request.stream)
            with incoming as stream:
                digest = _upload(
                    stream, payload, local_cbz.MAX_ARCHIVE if row["kind"] == "archive" else MAX_PAGE
                )
            ext = _validate_copy(source, cid, row, payload, digest)
            for existing in _pending():
                if existing.get("id") == row["id"] and existing["sha256"] == digest:
                    return jsonify(_public(existing))
            if row["kind"] == "missing_page":
                target = target.with_suffix(ext)
            if row["kind"] == "cover_write" and target.suffix != ext:
                raise ValueError("请选择与原封面相同格式的图片（" + target.suffix + "）")
            bases = [_rooted(r, b) for r, b in state._manga_media_bases(source, cid)]
            book = target.parent.parent if row["chapter_id"] else target.parent
            if book not in bases:
                raise Changed("作品存储位置已变化")
            book_row = _books().get((source, cid))
            if book_row is None:
                raise Changed("作品已离开下载书架")
            record = dict(
                row,
                **book_row,
                job=job,
                sha256=digest,
                filename=filename,
                extension=ext,
                base=bases.index(book),
                leaf=target.name,
            )
            atomic_write(str(prepared / "record.json"), record)
            os.replace(prepared, destination)
    return jsonify(_public(record)), 201


@bp.get("/api/library/file-health/pending/<job>/image")
def preview(job):
    from server.imported_file import open_original

    rec = _record(job)
    fmt = next((fmt for fmt, ext in EXTENSIONS.items() if ext == rec["extension"]), None)
    if not fmt or rec["kind"] == "archive":
        return jsonify(error="这份副本没有页图预览"), 404
    stream = open_original(_job(job) / "copy", rec["sha256"])
    response = send_file(stream, mimetype="image/" + fmt.lower(), conditional=False)
    response.headers["Cache-Control"] = "private, no-store"
    response.call_on_close(stream.close)
    return response


def _publish(payload, target, digest, job, record):
    temp = target.parent / (".repair-" + job + ".tmp")
    temp.unlink(missing_ok=True)
    try:
        with payload.open("rb") as inp, temp.open("xb") as out:
            shutil.copyfileobj(inp, out, 128 * 1024)
            out.flush()
            os.fsync(out.fileno())
        if _digest(temp) != digest:
            raise ValueError("暂存副本校验失败，请重选文件")
        record["publishing"] = list(_stamp(temp)[:2])
        atomic_write(str(_job(job) / "record.json"), record)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


@bp.post("/api/library/file-health/pending/<job>/apply")
def apply(job):
    folder = _job(job)
    with manga_api._repair_txn_lock(str(folder)):
        rec = _record(job)
        source, cid = rec["source"], rec["comic_id"]
        bases = state._manga_media_bases(source, cid)
        root, base = bases[rec["base"]]
        parent = Path(base)
        if rec["chapter_id"]:
            parent = parent / segment(rec["chapter_id"])
        target = _rooted(root, parent / segment(rec["leaf"]))
        # Share the online chapter repair lock across writers/processes for this chapter.
        scope = Path(manga_api._repair_staging_base(str(parent)), source, cid, rec["chapter_id"] or ".book")
        with manga_api._manga_dl.reserve_work_media_delete(f"{source}:{cid}") as lease:
            if not lease:
                raise Changed("作品正在下载或整理，请稍后重试")
            with manga_api._repair_txn_lock(str(scope)):
                issues, _ = _scan(source, cid)
                slot = next(((row, path) for row, path in issues if row["id"] == rec["id"]), None)
                # The process may have stopped after the atomic rename but before cleanup.
                stamp = _stamp(target)
                installed = (
                    stamp and list(stamp[:2]) == rec.get("publishing") and _digest(target) == rec["sha256"]
                )
                if not installed:
                    if not slot:
                        raise Changed("目标文件已变化，请重新检查后选择副本")
                    row, path = slot
                    payload = folder / "copy"
                    if not _stamp(payload) or _digest(payload) != rec["sha256"]:
                        raise ValueError("暂存副本校验失败，请重新选择")
                    ext = _validate_copy(source, cid, row, payload, rec["sha256"])
                    expected_path = path.with_suffix(ext) if row["kind"] == "missing_page" else path
                    if expected_path != target:
                        raise Changed("作品存储位置已变化，请重新检查")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    _publish(payload, target, rec["sha256"], job, rec)
                if rec["kind"] == "cover_write":
                    receipts.cover_result(source, cid, None)
                elif rec["chapter_id"]:
                    receipts.mark_repaired(source, cid, rec["chapter_id"], job)
                state._manga_stats_note_change(source, cid)
                state._manga_catalog_invalidate(source, cid)
                shutil.rmtree(folder)
    return jsonify(ok=True, status="already_healthy" if installed else "replaced")


@bp.delete("/api/library/file-health/pending/<job>")
def discard(job):
    directory = _job(job)
    with manga_api._repair_txn_lock(str(directory)):
        if directory.exists():
            shutil.rmtree(directory)
    return jsonify(ok=True)
