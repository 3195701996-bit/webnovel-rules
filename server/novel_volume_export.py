"""Package selected volumes from the same local reading editions as TXT/EPUB export."""

import os
import re
import shutil
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile
from zipfile import ZipFile, ZipInfo

from flask import abort, request, send_file

from engine.book_transfer import MAX_BYTES
from engine.cleaning_review import ReviewError, kept_ids
from engine.epub_editions import digest, is_digest
from engine.epub_import import original_volume_catalog
from engine.novel_volumes import volume_catalog
from engine.reader_export import build_reader_export, reader_book_options
from server.state import _err_json, load_book_state


@dataclass(frozen=True)
class VolumeSelection:
    catalog: str
    volumes: list
    formats: list
    clean: bool
    omit_promotions: bool
    vertical: bool
    keep_missing: bool = False


class InvalidSelection(ValueError):
    pass


class CatalogChanged(ValueError):
    pass


def _load(directory, key):
    state = load_book_state(os.path.join(directory, "_state.json"))
    if not state:
        abort(404, "书籍不存在")
    imported = state.get("local_import") or {}
    recovered = None
    if imported.get("format") == "epub" and not state["book"].get(
        "epub_volume_catalog"
    ):
        path = Path(directory, "original.epub")
        if path.is_symlink():
            raise ValueError("导入原文件路径异常")
        if path.is_file():
            st = path.stat()
            recovered = original_volume_catalog(
                path,
                imported.get("sha256"),
                (st.st_ino, st.st_size, st.st_ctime_ns, st.st_mtime_ns),
            )
    volumes, revision = volume_catalog(key, state, recovered)
    return state, volumes, revision


def _selected(values, allowed):
    if (
        not isinstance(values, list)
        or not values
        or not all(isinstance(v, str) and v in allowed for v in values)
        or len(set(values)) != len(values)
    ):
        raise InvalidSelection("请选择有效且不重复的卷册和格式")
    return set(values)


def _filename(value):
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", value)
    return value.encode()[:92].decode(errors="ignore").strip(" .") or "小说"


def _editions(directory, key, selection, package=None):
    state, scopes, catalog = _load(directory, key)
    if selection.catalog != catalog:
        raise CatalogChanged("目录或作品身份已变化，请重新核对卷册")
    ids = _selected(selection.volumes, {s.key for s in scopes})
    formats = sorted(_selected(selection.formats, {"txt", "epub"}))
    clean, omit, vertical = selection.clean, selection.omit_promotions, selection.vertical
    if any(type(v) is not bool for v in (clean, omit, vertical, selection.keep_missing)) or (
        vertical and "epub" not in formats
    ):
        raise InvalidSelection("导出选项无效，竖排仅适用于 EPUB")
    options = reader_book_options(key, state)
    title = options["book_title"]
    preserve = kept_ids(directory)
    files = []
    revisions = []
    for scope in scopes:
        if scope.key not in ids:
            continue
        volume_title = f"{title} · {scope.label}"
        stem = f"{_filename(title)} · {_filename(scope.label)} [{scope.key[:16]}]"
        # A scoped EPUB must not pass the whole book's in-place update check.
        volume_options = dict(
            options, book_key="novel-volume:" + scope.key, book_title=volume_title
        )
        for fmt in formats:
            artifact, report = build_reader_export(
                directory,
                scope.chapters,
                **volume_options,
                preserve=preserve,
                start_index=scope.start,
                output_format=fmt,
                clean=clean,
                omit_promotions=omit,
                keep_missing=selection.keep_missing,
                vertical=vertical and fmt == "epub",
                preview=package is None,
                allow_empty_preview=True,
            )
            filename = stem + "." + fmt
            if artifact is not None:
                with artifact:
                    member = ZipInfo(filename)
                    member.file_size = artifact.seek(0, os.SEEK_END)
                    if package.fp.tell() + member.file_size > MAX_BYTES:
                        raise ValueError("组合包超过容量限制，请减少所选卷册或格式")
                    artifact.seek(0)
                    with package.open(member, "w") as output:
                        shutil.copyfileobj(artifact, output, 256 << 10)
            files.append(
                {
                    "volume": scope.key,
                    "label": scope.label,
                    "format": fmt,
                    "name": filename,
                    **{
                        k: report[k]
                        for k in (
                            "exported_count",
                            "placeholder_count",
                            "available_count",
                            "missing",
                            "omitted",
                            "kept_count",
                            "auto_retained",
                            "illustration_count",
                            "has_cover",
                            "cover_notice",
                            "unavailable_image_count",
                        )
                        if k in report
                    },
                }
            )
            revisions.append([scope.key, filename, fmt, report["revision"]])
    revision = digest(
        ["volume-package-v1", catalog, title, clean, omit, vertical, revisions]
    )
    return {
        "revision": revision,
        "files": files,
        "ready": all(f["available_count"] > 0 for f in files),
        "filename": _filename(title) + "-分卷.zip",
    }


def export_volumes(directory, key, selection, *, preview, expected):
    try:
        if request.method in ("GET", "HEAD"):
            _, scopes, catalog = _load(directory, key)
            return {"catalog": catalog, "volumes": [s.describe() for s in scopes]}
        if not is_digest(selection.catalog):
            return _err_json("请先读取本书卷册范围", 400)
        if preview:
            return _editions(directory, key, selection)
        if not is_digest(expected):
            return _err_json("请先预览分卷和格式组合", 400)
        with ExitStack() as resources:
            stream = resources.enter_context(TemporaryFile())
            with ZipFile(stream, "w") as package:
                report = _editions(directory, key, selection, package)
            if (
                report["revision"] != expected
                or _editions(directory, key, selection)["revision"] != expected
            ):
                raise CatalogChanged("所选卷的正文、目录或导出选项已变化，请重新预览")
            size = stream.tell()
            stream.seek(0)
            response = send_file(
                stream,
                as_attachment=True,
                mimetype="application/zip",
                download_name=report["filename"],
                max_age=0,
            )
            response.content_length = size
            response.cache_control.no_store = True
            response.headers["X-Export-Revision"] = expected
            response.call_on_close(resources.pop_all().close)
            return response
    except InvalidSelection as exc:
        return _err_json(str(exc), 400)
    except CatalogChanged as exc:
        return _err_json(str(exc), 409)
    except ReviewError as exc:
        return _err_json(str(exc), exc.status)
    except ValueError as exc:
        return _err_json(str(exc), 400 if preview or request.method != "POST" else 409)
    except OSError:
        return _err_json("无法读取本地目录或生成组合包，请检查文件和可用空间", 503)
