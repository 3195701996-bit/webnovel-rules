"""Personal manga metadata. One atomic, portable record per canonical edition."""

import base64
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlsplit

from flask import Blueprint, Response, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from engine.app_utils import atomic_write
from engine.novel_metadata import edition_write_lock, valid_bulk_receipts
from engine.manga.image_validation import page_info
from engine.manga.local_cbz import SOURCE as CBZ_SOURCE
from engine.manga.manager import local_only_work
from engine.urlsec import url_is_public
from server import manga_inbox, state

bp = Blueprint("manga_metadata", __name__)
DIRECTORY = "_personal_metadata"
MAX_COVER = 4 << 20
TITLE_LIMIT = 256
DESCRIPTION_LIMIT = 8000
EMPTY = {"revision": 0, "title": "", "description": "", "cover": ""}


def identity(source, comic_id):
    return state.manga_identity_source(source), state._norm_comic_id(source, str(comic_id))


def record_path(source, comic_id):
    key = json.dumps(identity(source, comic_id), ensure_ascii=False, separators=(",", ":"))
    return Path(state.MANGA_DIR, DIRECTORY, hashlib.sha256(key.encode()).hexdigest() + ".json")


def _validate_text(value, field, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{field}最多 {limit} 个字符")
    if any(ord(c) < 32 and (field == "显示名" or c not in "\n\r\t") for c in value):
        raise ValueError(f"{field}包含无效字符")
    return value.strip()


def _image(data):
    if not data or len(data) > MAX_COVER:
        raise ValueError("封面应为 4 MiB 以内的 JPEG、PNG 或 WebP 图片")
    fmt, _, _ = page_info(data, "个人封面", ("JPEG", "PNG", "WEBP"))
    if fmt == "PNG" and not data.endswith(b"IEND\xaeB\x60\x82"):
        raise ValueError("PNG 封面不完整")
    return "image/" + fmt.lower()


def validate_record(record, source, comic_id):
    if not isinstance(record, dict) or (record.get("source"), record.get("comic_id")) != identity(
        source, comic_id
    ):
        raise ValueError("个人资料与作品版本不匹配")
    if set(record) - {"series", "bulk_receipts"} != {"source", "comic_id", "revision", "title", "description", "cover_b64"}:
        raise ValueError("个人资料字段无效")
    if type(record.get("revision")) is not int or not 0 < record["revision"] < 2**53:
        raise ValueError("个人资料版本无效")
    _validate_text(record.get("title"), "显示名", TITLE_LIMIT)
    _validate_text(record.get("description"), "简介", DESCRIPTION_LIMIT)
    if not valid_bulk_receipts(record.get("bulk_receipts", {})):
        raise ValueError("个人资料批次记录无效")
    _validate_text(record.get("series", ""), "系列", 300)
    cover = record.get("cover_b64")
    if not isinstance(cover, str) or len(cover) > 4 * ((MAX_COVER + 2) // 3):
        raise ValueError("个人封面数据无效")
    if not cover:
        return b"", ""
    data = base64.b64decode(cover, validate=True)
    return data, _image(data)


def read_record(source, comic_id):
    path = record_path(source, comic_id)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("个人资料文件路径异常")
    try:
        with path.open("rb") as stream:
            raw = stream.read(6 * 1024**2 + 1)
    except FileNotFoundError:
        return None
    if len(raw) > 6 * 1024**2:
        raise ValueError("个人资料文件过大")
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise ValueError("个人资料文件格式无效")  # noqa: TRY004 - malformed JSON data
    return record


def _public(record, data):
    cover = ""
    if data:
        source, key = (quote(record[k], safe="") for k in ("source", "comic_id"))
        digest = hashlib.sha256(data).hexdigest()
        cover = f"/api/manga/{source}/{key}/personal-metadata/cover?v={digest}"
    return {
        **({"series": record["series"]} if record.get("series") else {}),
        "title": record["title"],
        "description": record["description"],
        "revision": record["revision"],
        "cover": cover,
    }


@lru_cache(maxsize=2048)
def _projection(source, comic_id, path, stamp):
    # Cache only display strings, never keep a library of cover bytes in memory.
    record = read_record(source, comic_id)
    if record is None:
        return EMPTY
    data, _ = validate_record(record, source, comic_id)
    return _public(record, data)


def personal(source, comic_id):
    source, comic_id = identity(source, comic_id)
    path = record_path(source, comic_id)
    try:
        st = path.stat()
    except FileNotFoundError:
        return EMPTY
    return _projection(source, comic_id, path, (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))


def display_values(source, comic_id):
    try:
        return personal(source, comic_id)
    except (ValueError, OSError, RecursionError):
        # Keep the work readable. The editor reports damage and refuses to overwrite it.
        return EMPTY


@lru_cache(maxsize=8)
def _record_names(directory, stamp):
    return frozenset(path.name for path in directory.iterdir()) if stamp is not None else frozenset()


def collection_values():
    """Index personal record names once per directory revision, then read only edited editions."""
    directory = Path(state.MANGA_DIR, DIRECTORY)
    try:
        names = _record_names(directory, manga_inbox.file_revision(directory))
    except OSError:
        return display_values
    if not names:
        return lambda source, comic_id: EMPTY

    def lookup(source, comic_id):
        return display_values(source, comic_id) if record_path(source, comic_id).name in names else EMPTY

    return lookup


@lru_cache(maxsize=2048)
def _source_fields(path, stamp):
    try:
        with path.open(encoding="utf-8") as stream:
            info = json.load(stream)
        if path.name == "_info_full.json":
            updated = float(info.get("ts") or 0)
            info = info["data"]
        else:
            updated = 0
        return updated, {
            k: info[k] for k in ("title", "description", "cover", "series") if isinstance(info.get(k), str)
        }
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        return 0, {}


def source_fields(source, comic_id):
    """Latest available source description, without touching adapters or chapter media."""
    source, comic_id = identity(source, comic_id)
    if any(
        not state._SAFE_SEG_RE.fullmatch(s) or ".." in s or s == "." or "\x00" in s
        for s in (source, comic_id)
    ):
        return {}
    for root, name in (
        (state.MANGA_CACHE_DIR, "_info_full.json"),
        (state.MANGA_DOWNLOADS_DIR, "_info.json"),
        (state.MANGA_CACHE_DIR, "_info.json"),
    ):
        candidates = []
        for alias in state.manga_source_aliases(source):
            path = Path(root, alias, comic_id, name)
            try:
                stamp = manga_inbox.file_revision(path)
            except OSError:
                continue
            if stamp:
                updated, fields = _source_fields(path, stamp)
                if fields:
                    candidates.append((updated, stamp[2], fields))
        if candidates:
            return max(candidates, key=lambda row: row[:2])[2]
    return {}


def display_row(source, comic_id, row, *, values=None):
    """Project a personal library row in place; preserve its identity and membership."""
    if values is None:
        values = display_values(source, comic_id)
    if values["revision"]:
        original = source_fields(source, comic_id)
        if values.get("series"):
            row["series"] = values["series"]
        row["title"] = values["title"] or original.get("title") or row.get("title") or comic_id
        if values["description"] or "description" in row:
            row["description"] = values["description"] or original.get(
                "description", row.get("description", "")
            )
        if (
            "cover" in row
            and "cover" in original
            and source != CBZ_SOURCE
            and not local_only_work(source, comic_id)
        ):
            row["cover"] = original["cover"]
        if values["cover"]:
            row.update(
                cover_url=values["cover"], cover_view=values["cover"], local_cover_view=values["cover"]
            )
    return row


def source_cover_url(cover):
    if not isinstance(cover, str) or not url_is_public(cover):
        return ""
    # A client may have resolved the relative display URL against a public reverse proxy.
    path = urlsplit(cover).path
    if path.startswith("/api/manga/") and path.endswith("/personal-metadata/cover"):
        return ""
    return cover


def source_inputs(source, comic_id, title, cover=""):
    """Old readers may echo display fields when saving history, favorites or downloads."""
    values = display_values(source, comic_id)
    # Older adapters may store an opaque cover reference in favorites. Preserve it as
    # metadata; URL-based fetching still requires a public source URL.
    provider_key = isinstance(cover, str) and re.fullmatch(r"[\w-][\w.-]*", cover)
    local_cover = cover and not provider_key and not source_cover_url(cover)
    echoed_title = values["title"] and title == values["title"]
    if local_cover or echoed_title:
        original = source_fields(source, comic_id)
        if echoed_title:
            title = original.get("title") or ""
        if local_cover:
            cover = source_cover_url(original.get("cover", ""))
    return title, cover


def cover_response(source, comic_id):
    record = read_record(source, comic_id)
    if record is None:
        return None
    data, mime = validate_record(record, source, comic_id)
    if not data:
        return None
    response = Response(data, mimetype=mime, headers={"X-Content-Type-Options": "nosniff"})
    response.cache_control.no_store = True
    return response


@bp.get("/api/manga/<source>/<comic_id>/personal-metadata/cover")
def get_cover(source, comic_id):
    state._safe_seg(source)
    comic_id = state._safe_comic_id(source, comic_id)
    try:
        response = cover_response(source, comic_id)
    except (ValueError, OSError, RecursionError):
        return jsonify(error="个人封面无法读取，请检查备份"), 503
    return response if response is not None else (jsonify(error="未设置个人封面"), 404)


class RevisionConflict(Exception):
    pass


def _save(source, comic_id):
    if request.mimetype != "multipart/form-data" or (request.content_length or 0) > MAX_COVER + 128 * 1024:
        raise ValueError("请使用表单上传资料，封面最多 4 MiB")
    form = request.form
    if (
        set(form) - {"revision", "title", "description", "remove_cover"}
        or any(len(form.getlist(field)) != 1 for field in ("revision", "title", "description"))
        or form.getlist("remove_cover") not in ([], ["1"])
        or set(request.files) - {"cover_file"}
        or len(request.files.getlist("cover_file")) > 1
    ):
        raise ValueError("请提交完整的显示名、简介和版本")
    if not re.fullmatch("[0-9]{1,16}", form["revision"]):
        raise ValueError("个人资料版本无效")
    revision = int(form["revision"])
    title = _validate_text(form["title"], "显示名", TITLE_LIMIT)
    description = _validate_text(form["description"], "简介", DESCRIPTION_LIMIT)
    file = request.files.get("cover_file")
    new_cover = None
    if file is not None:
        if "remove_cover" in form:
            raise ValueError("更换和移除封面不能同时提交")
        new_cover = file.stream.read(MAX_COVER + 1)
        _image(new_cover)
    elif "remove_cover" in form:
        new_cover = b""

    path = record_path(source, comic_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with edition_write_lock(path):
        try:
            old = read_record(source, comic_id)
            data = validate_record(old, source, comic_id)[0] if old is not None else b""
        except (ValueError, RecursionError) as exc:
            raise OSError("个人资料文件损坏") from exc
        if revision != (old["revision"] if old is not None else 0):
            raise RevisionConflict()
        if revision + 1 >= 2**53:
            raise ValueError("个人资料版本已超出范围")
        if new_cover is not None:
            data = new_cover
        canonical, key = identity(source, comic_id)
        record = {
            "source": canonical,
            "comic_id": key,
            "revision": revision + 1,
            "title": title,
            "description": description,
            "cover_b64": base64.b64encode(data).decode("ascii"),
        }
        for extra in ("series", "bulk_receipts"):
            if old and extra in old:
                record[extra] = old[extra]
        # Keep even a cleared edition's revision, so a stale editor cannot resurrect it.
        atomic_write(path, record)
        return _public(record, data)


@bp.route("/api/manga/<source>/<comic_id>/personal-metadata", methods=["GET", "POST"])
def edit(source, comic_id):
    state._safe_seg(source)
    comic_id = state._safe_comic_id(source, comic_id)
    try:
        result = _save(source, comic_id) if request.method == "POST" else personal(source, comic_id)
    except RevisionConflict:
        return jsonify(error="个人资料已变化，请刷新后重试"), 409
    except (ValueError, RequestEntityTooLarge) as exc:
        if request.method == "POST":
            return jsonify(error=str(exc) if isinstance(exc, ValueError) else "上传的封面或字段过大"), 400
        return jsonify(error="个人资料无法读取，请检查备份"), 503
    except (OSError, RecursionError):
        return jsonify(error="个人资料读写失败，请检查存储或备份后重试"), 503
    response = jsonify(result)
    response.cache_control.no_store = True
    return response
