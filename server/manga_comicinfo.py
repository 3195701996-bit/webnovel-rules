"""Export a local reading copy with portable comic metadata."""
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryFile
from zipfile import BadZipFile, ZipFile

from flask import Blueprint, request, send_file

from engine.manga.comicinfo_export import write_comicinfo_cbz, write_imported_comicinfo_cbz
from engine.manga.download_manager import _sort_chapters
from engine.manga.local_cbz import SOURCE, _archive_catalog, _metadata_xml, split_chapters
from server import manga_metadata, state
from server.imported_file import open_original


bp = Blueprint("manga_comicinfo", __name__)


def _local_manifest(bases):
    fields, chapters = {}, {}
    for _, location in bases:
        base = Path(location)
        if base.is_symlink() or base.parent.is_symlink():
            continue
        for name in ("_info.json", "_info_full.json"):
            path = base / name
            if path.is_symlink() or not path.is_file():
                continue
            payload = json.loads(path.read_bytes())
            if name == "_info_full.json":
                payload = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(payload, dict):
                raise ValueError("本地漫画资料无法读取")
            for key in ("title", "series", "description", "intro", "author", "page_direction", "volume", "series_group"):
                if key in payload and fields.get(key) in (None, "", []):
                    fields[key] = payload[key]
            for group in ("volumes", "chapters"):
                for row in payload.get(group) or ():
                    if isinstance(row, dict) and row.get("id"):
                        key = str(row["id"])
                        chapters.setdefault(key, dict(row, id=key, name=str(row.get("name") or key)))
    return fields, chapters


def _publication_fields(directory, cid):
    # Older import manifests contain the display title but omit the series and
    # volume. A one-chapter copy should still belong to its original series.
    with open_original(directory / "original.cbz", cid) as original, ZipFile(original) as archive:
        _, _, _, _, metadata = _archive_catalog(archive)
        if metadata is None:
            return {}
        root = _metadata_xml(archive, metadata)
        return {key: text for key, tag in (("series", "Series"), ("volume", "Volume"), ("author", "Writer"))
                if (text := (root.findtext("{*}" + tag) or "").strip())}


@bp.get("/api/manga/<source>/<comic_id>/metadata-cbz")
def export_comicinfo(source, comic_id):
    source = state._safe_seg(source, "漫画源")
    cid = state._safe_comic_id(source, comic_id)
    chapter_id = request.args.get("chapter_id")
    if chapter_id is not None:
        chapter_id = state._safe_seg(chapter_id, "章节")
    direction = request.args.get("direction", "auto")
    if direction not in ("auto", "ltr", "rtl"):
        return state._err_json("请选择原书、从左向右或从右向左", 400)
    bases = state._manga_media_bases(source, cid)
    stream = TemporaryFile()
    try:
        personal = manga_metadata.personal(source, cid)
        if source == SOURCE and chapter_id is None:
            folder = Path(state.MANGA_DOWNLOADS_DIR, source, cid)
            if folder.is_symlink() or folder.parent.is_symlink() or (folder / "_info.json").is_symlink():
                raise ValueError("原漫画路径异常")
            info = json.loads((folder / "_info.json").read_bytes())
            if not isinstance(info, dict):
                raise ValueError("本地漫画资料无法读取")
            with open_original(folder / "original.cbz", cid) as original:
                write_imported_comicinfo_cbz(stream, original=original, info=info, overrides=personal,
                                             direction=direction)
            title = personal.get("title") or info.get("title") or cid
        else:
            complete = set(state._scan_downloaded_chapters(source, cid))
            if not complete or (chapter_id is not None and chapter_id not in complete):
                raise FileNotFoundError()
            info, catalog = _local_manifest(bases)
            if source == SOURCE and ("series" not in info or "volume" not in info):
                folder = Path(state.MANGA_DOWNLOADS_DIR, source, cid)
                if folder.is_symlink() or folder.parent.is_symlink():
                    raise ValueError("原漫画路径异常")
                if (folder / "original.cbz").is_file():
                    info.update(_publication_fields(folder, cid))
            selected = [chapter_id] if chapter_id is not None else sorted(complete)
            rows = [catalog.get(key, {"id": key, "name": key}) for key in selected]
            volumes, episodes = split_chapters(rows)
            ordered = _sort_chapters(volumes) + _sort_chapters(episodes)
            series = info.get("series") or (info.get("title") if source != SOURCE else "")
            title = personal.get("title") or info.get("title") or cid
            info.update(series=series, title=title,
                        description=personal.get("description") or info.get("description") or info.get("intro"))
            if chapter_id is not None:
                title = f"{title} · {ordered[0]['name']}"
                info["title"] = title
                if source != SOURCE:
                    from server.manga_api import _label_key
                    kind, _, number = _label_key(ordered[0]["name"]).partition(":")
                    if kind == "episode":
                        info["number"] = number
            write_comicinfo_cbz(stream, metadata=info, chapters=ordered, direction=direction,
                                book_dirs=[base for _, base in bases],
                                resolve_chapter_dirs=lambda key: state._manga_local_media_dirs(
                                    source, cid, key, downloaded_only=True))
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", title)[:120] or cid
        response = send_file(stream, as_attachment=True, download_name=f"{name}.cbz",
                             mimetype="application/vnd.comicbook+zip", max_age=0)
        response.content_length = os.fstat(stream.fileno()).st_size
        response.cache_control.no_store = True
        response.call_on_close(stream.close)
        return response
    except FileNotFoundError:
        stream.close()
        return state._err_json("本地缺少完整章节或原漫画文件，请检查书库后重试", 404)
    except (ValueError, BadZipFile, NotImplementedError) as exc:
        stream.close()
        return state._err_response(exc, 409, "本地目录、图片或漫画资料不完整，请核对后导出")
    except OSError as exc:
        stream.close()
        return state._err_response(exc, 503, "导出未完成，请检查可用空间后重试")
    except BaseException:
        stream.close()
        raise
