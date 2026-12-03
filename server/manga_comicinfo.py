"""Export a local reading copy with portable comic metadata."""
import json
import os
import re
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryFile
from threading import BoundedSemaphore
from zipfile import BadZipFile

from flask import Blueprint, request, send_file

from engine.manga.comicinfo_export import (
    write_comicinfo_cbz,
    write_imported_comicinfo_cbz,
)
from engine.manga.download_manager import _sort_chapters
from engine.manga.local_cbz import SOURCE, ComicArchiveLimitError, split_chapters
from server import manga_metadata, state
from server.imported_file import open_original

bp = Blueprint("manga_comicinfo", __name__)
# The embedded service shares the reader process's memory while converting scans.
_eink_slot = BoundedSemaphore(1)


def _local_manifest(manifests):
    fields = {}
    for payload in manifests.values():
        for key in ("title", "series", "description", "intro", "author", "page_direction", "volume", "series_group"):
            if key in payload and fields.get(key) in (None, "", []):
                fields[key] = payload[key]
    return fields, state._manga_local_chapter_rows(manifests)


def write_downloaded_copy(stream, bases, cid, personal, chapter_id=None, direction="auto"):
    """Write only complete chapters from this edition's local media roots."""
    manifests = state._manga_book_manifests(bases, strict=True)
    complete, _ = state._manga_download_copies(bases, chapter_id, manifests=manifests)
    if not complete:
        raise FileNotFoundError()
    info, catalog = _local_manifest(manifests)
    rows = [dict(catalog.get(key, {"id": key, "name": key}), download_page_count=complete[key].page_count)
            for key in sorted(complete)]
    volumes, episodes = split_chapters(rows)
    ordered = _sort_chapters(volumes) + _sort_chapters(episodes)
    series = personal.get("series") or info.get("series") or info.get("title")
    title = personal.get("title") or info.get("title") or cid
    info.update(series=series, title=title,
                description=personal.get("description") or info.get("description") or info.get("intro"))
    if chapter_id is not None:
        title = f"{title} · {ordered[0]['name']}"
        info["title"] = title
        if ordered[0]["name"] != chapter_id:
            from server.manga_api import _label_key
            kind, _, number = _label_key(ordered[0]["name"]).partition(":")
            if kind == "episode":
                info["number"] = number
    write_comicinfo_cbz(stream, metadata=info, chapters=ordered, direction=direction,
                        book_dirs=[base for _, base in bases],
                        resolve_chapter_dirs=lambda key: complete[key].directories)
    return title


@bp.get("/api/manga/<source>/<comic_id>/metadata-cbz")
def export_comicinfo(source, comic_id):
    return _export(source, comic_id)


@bp.get("/api/manga/<source>/<comic_id>/eink-export")
def export_eink(source, comic_id):
    from engine.manga.eink_image import PALETTES
    width = request.args.get("width", "1072")
    height = request.args.get("height", "1448")
    palette = request.args.get("palette", "gray16")
    fmt = request.args.get("format", "cbz")
    if not all(re.fullmatch(r"[0-9]{3,4}", n) and 320 <= int(n) <= 4096 for n in (width, height)):
        return state._err_json("屏幕宽度和高度应为 320 到 4096 像素", 400)
    if palette not in PALETTES or fmt not in ("cbz", "epub"):
        return state._err_json("请选择支持的色阶和输出格式", 400)
    if not _eink_slot.acquire(blocking=False):
        return state._err_json("另一份墨水屏副本正在转换，请稍后重试", 429)
    try:
        return _export(source, comic_id, eink=(int(width), int(height), palette, fmt))
    finally:
        _eink_slot.release()


def _export(source, comic_id, *, eink=None):
    source = state._safe_seg(source, "漫画源")
    cid = state._safe_comic_id(source, comic_id)
    chapter_id = request.args.get("chapter_id")
    if chapter_id is not None:
        chapter_id = state._safe_seg(chapter_id, "章节")
    direction = request.args.get("direction", "auto")
    if direction not in ("auto", "ltr", "rtl"):
        return state._err_json("请选择原书、从左向右或从右向左", 400)
    bases = state._manga_media_bases(source, cid)
    try:
        with ExitStack() as resources:
            stream = resources.enter_context(TemporaryFile())
            personal = manga_metadata.personal(source, cid)
            if source == SOURCE:
                folder = Path(state.MANGA_DOWNLOADS_DIR, source, cid)
                if folder.is_symlink() or folder.parent.is_symlink() or (folder / "_info.json").is_symlink():
                    raise ValueError("原漫画路径异常")
                try:
                    with open_original(folder / "original.cbz", cid) as original:
                        try:
                            info = json.loads((folder / "_info.json").read_bytes())
                        except (FileNotFoundError, ValueError):
                            info = {}
                        title = write_imported_comicinfo_cbz(
                            stream, original=original, info=info if isinstance(info, dict) else {}, overrides=personal,
                            direction=direction, chapter_id=chapter_id) or cid
                except FileNotFoundError:
                    return state._err_json("导入原漫画文件已缺失，请从原始文件或备份重新导入", 404)
                except KeyError:
                    return state._err_json("原漫画目录中没有所选章节，请重新选择", 404)
                except ComicArchiveLimitError:
                    raise
                except (ValueError, BadZipFile, NotImplementedError) as exc:
                    return state._err_response(exc, 409, "导入原漫画文件校验或解析失败，请从原始文件或备份重新导入")
            else:
                title = write_downloaded_copy(stream, bases, cid, personal, chapter_id, direction)
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", title)[:120] or cid
            fmt, mime = "cbz", "application/vnd.comicbook+zip"
            if eink:
                from engine.manga.eink_book import write_eink_book
                from engine.manga.eink_image import render_eink_page
                width, height, palette, fmt = eink
                rendered = resources.enter_context(TemporaryFile())
                book_key = json.dumps([state.manga_identity_source(source), cid, chapter_id], separators=(",", ":"))
                write_eink_book(rendered, stream, width=width, height=height, palette=palette,
                                output_format=fmt, render_page=render_eink_page, book_key=book_key)
                # Conversion is complete before publishing any bytes.
                stream.close()
                stream = rendered
                name += f"-墨水屏-{width}x{height}"
                if fmt == "epub":
                    mime = "application/epub+zip"
            stream.seek(0)
            response = send_file(stream, as_attachment=True, download_name=f"{name}.{fmt}",
                                 mimetype=mime, max_age=0)
            response.content_length = os.fstat(stream.fileno()).st_size
            response.cache_control.no_store = True
            response.call_on_close(resources.pop_all().close)
            return response
    except FileNotFoundError:
        return state._err_json("本地缺少完整章节或原漫画文件，请检查书库后重试", 404)
    except ComicArchiveLimitError:
        hint = "所选内容超过单个漫画包的容量或页数限制，请改为按章导出。"
        if eink:
            hint += "也可降低屏幕分辨率以减小转换后的文件。"
        return state._err_json(hint, 409)
    except (ValueError, BadZipFile, NotImplementedError) as exc:
        return state._err_response(exc, 409, "本地目录、图片或漫画资料不完整，请核对后导出")
    except OSError as exc:
        return state._err_response(exc, 503, "导出未完成，请检查可用空间后重试")
