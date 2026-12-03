"""Explicit online replacement of one stale chapter from the downloaded reader."""
from collections import OrderedDict
from pathlib import Path
from threading import Lock, Thread
from uuid import uuid4

from flask import Blueprint, copy_current_request_context, current_app, jsonify, request

from engine.app_utils import update_json
from engine.manga.downloader import ImageDownloader, is_processed_dir_current
from engine.manga.image_validation import page_info
from server import manga_file_receipts, state

bp = Blueprint("chapter_refetch", __name__)
_lock = Lock()
_jobs = OrderedDict()


class RefetchError(ValueError):
    pass


def _fingerprint(directories):
    entries = []
    for directory in directories:
        for path in sorted(Path(directory).iterdir()):
            st = path.stat()
            entries.append((path, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size))
    return entries


def _record_page_count(target, manifests, saved, cid, chapter, count):
    # When the old copy lives in the legacy cache, the downloaded reader needs
    # a count in the permanent manifest to prefer the newly published replica.
    permanent = manifests.get((str(target.parent), "_info.json"), {})
    own = next((row for row in permanent.get("chapters", []) if str(row.get("id")) == chapter), {})
    if own.get("download_page_count") == count:
        return

    def record(info):
        chapters = info.setdefault("chapters", [])
        row = next((r for r in chapters if str(r.get("id")) == chapter), None)
        if row is None:
            row = dict(saved, id=chapter)
            chapters.append(row)
        row["download_page_count"] = count
        return info

    old_info = next((info for (_, name), info in manifests.items() if name == "_info.json"), {})
    default = dict(old_info, source="jm", comic_id=cid, chapters=[])
    update_json(str(target.parent / "_info.json"), record, default=default, require_mapping=True)


def _fetch(cid, chapter, job):
    from server import manga_api as api

    source = "jm"
    root = Path(api.MANGA_DOWNLOADS_DIR).resolve()
    target = root / source / cid / chapter
    if target.resolve() != target or target.parent.joinpath("_info.json").is_symlink():
        raise RefetchError("本地章节位置已变化，请重新打开书架")
    directories = api._manga_read_local_dirs(source, cid, chapter, downloaded_only=True)
    indices = api._manga_local_page_indexes(directories)
    if not indices:
        raise RefetchError("本地章节已移除")
    if api._manga_dl.status(api._manga_dl_key(source, cid)).get("status") in ("running", "queued"):
        raise RefetchError("本书有下载任务，请等待完成后重试")
    original = _fingerprint(directories)
    adapter = state._manga_adapter(source)
    if adapter is None:
        raise RefetchError("此来源暂不可用")
    # Fetch a fresh manifest through the normal adapter, never the reader URL cache.
    urls = adapter.images(cid, chapter)
    bases = state._manga_media_bases(source, cid)
    manifests = state._manga_book_manifests(bases, strict=True)
    rows = state._manga_local_chapter_rows(manifests)
    saved = rows.get(chapter, {})
    minimum = max(max(indices) + 1, int(saved.get("download_page_count") or 0),
                  state._known_chapter_pages(source, cid, chapter) or 0)
    if (not isinstance(urls, (list, tuple)) or len(urls) < minimum
            or any(not isinstance(u, str) or not u.strip() for u in urls)):
        raise RefetchError("原站未返回完整的本章页目，已保留旧图")

    def stage(images, directory, indexes, *, source):
        # ImageDownloader appends the actual chapter id and writes its processing
        # marker there. Its cache and any stale-image cleanup are confined to staging.
        staged = Path(directory)
        dl = ImageDownloader(adapter, str(staged.parent), concurrency=1)
        done = []
        try:
            for i in indexes:
                path = Path(dl.get(images[i], cid, chapter, i, priority="download")[1])
                if path.parent != staged:
                    raise RefetchError("写入章节不一致")
                page_info(path.read_bytes(), "暂存页", ("JPEG", "PNG", "WEBP", "GIF", "AVIF"))
                done.append(i)
            if not is_processed_dir_current(directory, adapter, chapter, cid):
                raise RefetchError("无法验证本章图片处理版本")
            if (_fingerprint(directories) != original or
                    api._manga_dl.status(api._manga_dl_key(source, cid)).get("status") in ("running", "queued")):
                raise RefetchError("本章在获取期间已变更")
            _record_page_count(target, manifests, saved, cid, chapter, len(images))
            manga_file_receipts.mark_repaired(source, cid, chapter, job)
        except Exception:
            current_app.logger.exception("Local chapter refetch stopped before publication")
            return done, [(len(done), "获取或校验失败")]
        return done, []

    response, status = api._repair_overwrite_staged(source, cid, chapter, str(target), urls, fetch_pages=stage)
    if status != 200:
        raise RefetchError(response.get_json().get("error", "本章重新获取失败"))
    return len(urls)


@bp.route("/api/manga/<source>/<comic_id>/chapter/<chapter_id>/refetch", methods=["GET", "POST"])
def refetch(source, comic_id, chapter_id):
    cid = state._safe_comic_id(source, comic_id)
    chapter = state._safe_seg(chapter_id, "章节")
    if source != "jm" or not all(s.isascii() and s.isdecimal() for s in (cid, chapter)):
        return jsonify(error="此章节不支持联网重新获取"), 404
    key = (source, cid, chapter)
    with _lock:
        previous = _jobs.get(key)
        if request.method == "GET":
            if not previous or request.args.get("job") != previous["job"]:
                return jsonify(error="获取任务已结束或中断，请重新打开本章后重试"), 409
            return jsonify(previous)
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("confirmed") is not True:
            return jsonify(error="请先确认联网重新获取本章"), 400
        if previous and previous["state"] == "running":
            return jsonify(previous), 202
        if state.device_offline_hint():
            return jsonify(error="当前设备离线，请联网后重试"), 503
        if sum(row["state"] == "running" for row in _jobs.values()) >= 4:
            return jsonify(error="正在获取其他章节，请稍后重试"), 409
        if len(_jobs) >= 64:
            oldest = next(k for k, row in _jobs.items() if row["state"] != "running")
            del _jobs[oldest]
        job = uuid4().hex
        _jobs[key] = {"job": job, "state": "running"}
        _jobs.move_to_end(key)

        @copy_current_request_context
        def run():
            try:
                count = _fetch(cid, chapter, job)
                result = {"state": "ready", "pages": count}
            except RefetchError as exc:
                result = {"state": "failed", "error": str(exc)}
            except Exception:
                current_app.logger.exception("Local chapter refetch failed")
                result = {"state": "failed", "error": "未能从原站取得完整章节，请检查网络后重试"}
            with _lock:
                _jobs[key].update(result)

        try:
            Thread(target=run, daemon=True, name="local-chapter-refetch").start()
        except RuntimeError:
            del _jobs[key]
            return jsonify(error="获取任务未能启动，请重试"), 503
        return jsonify(_jobs[key]), 202
