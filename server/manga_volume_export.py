"""Plan and export volume/format combinations from one offline comic edition."""

import hashlib
import json
import os
import re
import shutil
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile
from threading import BoundedSemaphore
from zipfile import BadZipFile, ZipFile

from flask import Blueprint, request, send_file

from engine.book_transfer import MAX_BYTES
from engine.manga import local_cbz
from engine.manga.comicinfo_export import (
    _book_path,
    _named_volume,
    _page_files,
    _stamp,
    write_comicinfo_cbz,
    write_imported_comicinfo_cbz,
)
from engine.manga.download_manager import _CHAPTER_NUMERAL, _sort_chapters
from engine.manga.eink_book import write_color_epub
from server import manga_metadata, state
from server.imported_file import open_original
from server.manga_comicinfo import _local_manifest

bp = Blueprint("manga_volume_export", __name__)
_FORMATS = {"cbz": "原图 CBZ", "epub": "固定版式 EPUB"}
_slot = BoundedSemaphore(1)
_PREFIX = re.compile(
    rf"^(第\s*{_CHAPTER_NUMERAL}\s*[卷巻]|[卷巻]\s*{_CHAPTER_NUMERAL}|Vol\.?\s*\d+)"
    r"(?=\s*第|\s+Ch(?:apter)?\.?\s*\d)",
    re.IGNORECASE,
)


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _scope(row, source, whole):
    key, name = row["id"], row["name"]
    parts = name.split("/") if source == local_cbz.SOURCE else [name]
    number = _named_volume(parts[-1])
    if source == "komga":
        designation = str(row.get("number") or "")
        number = (
            int(designation) if re.fullmatch(r"[0-9]{1,9}", designation) else number
        )
        return (
            ("chapter", key),
            " · ".join(dict.fromkeys(filter(None, (row.get("group"), name)))),
            number,
        )
    if key in whole or number is not None:
        return ("chapter", key), name, number
    if source == local_cbz.SOURCE:
        for i in reversed(range(len(parts) - 1)):
            number = _named_volume(parts[i])
            if number is not None:
                folder = "/".join(parts[: i + 1])
                return ("folder", folder), folder, number
    group = row.get("group") or ""
    if not isinstance(group, str):
        raise TypeError("本地目录中的卷册分组无效")
    number = _named_volume(group)
    if number is not None:
        return ("group", group), group, number
    prefix = _PREFIX.match(parts[-1])
    if prefix and (number := _named_volume(prefix[1])) is not None:
        parent = parts[:-1]
        label = "/".join([*parent, f"第{number}卷"])
        return ("prefix", label), label, number
    return ("unassigned", ""), "未分卷章节", None


@dataclass
class VolumePlan:
    scopes: dict
    revision: str
    info: dict
    bases: list
    complete: dict
    original: Path | None
    imported_info: dict

    def options(self):
        options = []
        for scope in self.scopes.values():
            chapters = [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "available": bool(self.original or row["id"] in self.complete),
                }
                for row in scope["chapters"]
            ]
            options.append(
                {
                    **{k: scope[k] for k in ("id", "label", "pages", "missing")},
                    "chapters": chapters,
                }
            )
        return options

    def write_volume(self, archive, scope, formats, source_file):
        title = self.info["title"]
        label = scope["label"]
        # The same volume keeps its filename when exported alone or in a batch;
        # identical labels, long titles and path punctuation must not collide.
        name = f"{_filename(title, 96)} · {_filename(label, 96)} [{scope['id'][:16]}]"
        with TemporaryFile() as cbz:
            if source_file is not None:
                write_imported_comicinfo_cbz(
                    cbz,
                    original=source_file,
                    info=self.imported_info,
                    overrides={
                        "title": title,
                        "description": self.info.get("description"),
                    },
                    chapter_ids=[row["id"] for row in scope["chapters"]],
                    scope_label=label,
                    scope_volume=scope["volume"],
                )
            else:
                metadata = dict(
                    self.info, title=f"{title} · {label}", volume=scope["volume"]
                )
                write_comicinfo_cbz(
                    cbz,
                    metadata=metadata,
                    chapters=scope["chapters"],
                    book_dirs=[base for _, base in self.bases],
                    resolve_chapter_dirs=lambda key: self.complete[key].directories,
                )
            if "cbz" in formats:
                _append(archive, name + ".cbz", cbz)
            if "epub" in formats:
                with TemporaryFile() as epub:
                    write_color_epub(epub, cbz, book_key=scope["id"])
                    _append(archive, name + ".epub", epub)


def _inventory(source, cid):
    bases = state._manga_media_bases(source, cid)
    manifests = state._manga_book_manifests(bases, strict=True)
    info, rows = _local_manifest(manifests)
    personal = manga_metadata.personal(source, cid)
    info.update(
        series=personal.get("series") or info.get("series") or info.get("title"),
        title=personal.get("title") or info.get("title") or cid,
        description=personal.get("description")
        or info.get("description")
        or info.get("intro"),
    )
    complete = {}
    stamps = []
    imported = source == local_cbz.SOURCE
    whole = {
        str(row["id"])
        for payload in manifests.values()
        for row in state._manga_manifest_chapters(payload, ("volumes",))
    }
    original = None
    if imported:
        folder = Path(state.MANGA_DOWNLOADS_DIR, source, cid)
        original = folder / "original.cbz"
        if folder.is_symlink() or folder.parent.is_symlink() or original.is_symlink():
            raise ValueError("导入原文件路径异常")
        if not original.is_file():
            raise FileNotFoundError("本地原文件已缺失")
        with original.open("rb") as file, ZipFile(file) as archive:
            stamps.append(_stamp(os.fstat(file.fileno())))
            fields, catalog, _, _, _ = local_cbz._archive_catalog(archive)
        info["title"] = personal.get("title") or fields.get("Title") or info["title"]
        info["volume"] = fields.get("Volume")
        ordered = [
            {"id": key, "name": name, "download_page_count": len(entries)}
            for key, name, entries in catalog
        ]
        orig_info = manifests.get((str(folder), "_info.json"), {})
    else:
        orig_info = {}
        complete, partial = state._manga_download_copies(bases, manifests=manifests)
        for key in sorted(set(complete) | set(partial)):
            rows.setdefault(key, {"id": key, "name": key})
        books = {_book_path(base) for _, base in bases}
        used = set()
        for key, copy in sorted(complete.items()):
            pages = _page_files(copy.directories, books, used)
            stamps.append(
                [
                    key,
                    [
                        (i, str(path), stamp)
                        for i, (path, stamp) in sorted(pages.items())
                    ],
                ]
            )
        ordered = _sort_chapters(list(rows.values()))

    work = [state.manga_identity_source(source), cid]
    scopes = {}
    for row in ordered:
        identity, label, number = _scope(row, source, whole)
        key = _digest([work, identity])
        scope = scopes.setdefault(
            key,
            {
                "id": key,
                "label": label,
                "volume": number,
                "chapters": [],
                "pages": 0,
                "missing": 0,
            },
        )
        scope["chapters"].append(row)
        if imported:
            scope["pages"] += row["download_page_count"]
        elif row["id"] in complete:
            row["download_page_count"] = complete[row["id"]].page_count
            scope["pages"] += row["download_page_count"]
        else:
            scope["missing"] += 1
    if len(scopes) == 1:
        scope = next(iter(scopes.values()))
        meta_volume = str(info.get("volume")).strip()
        if (
            scope["label"] == "未分卷章节"
            and re.fullmatch(r"[0-9]{1,10}", meta_volume)
            and int(meta_volume) <= 2147483647
        ):
            scope.update(label=f"第{int(meta_volume)}卷", volume=int(meta_volume))
    revision = _digest(
        [
            work,
            info,
            scopes,
            stamps,
            orig_info.get("spread_version"),
            [
                (r.get("id"), r.get("double_pages"))
                for r in state._manga_manifest_chapters(orig_info, ("chapters",))
            ],
        ]
    )
    return VolumePlan(scopes, revision, info, bases, complete, original, orig_info)


def _choice(values, allowed):
    return (
        isinstance(values, list)
        and bool(values)
        and all(isinstance(v, str) and v in allowed for v in values)
        and len(set(values)) == len(values)
    )


def _filename(value, max_bytes=180):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", value).strip(" .")
    return name.encode()[:max_bytes].decode(errors="ignore").strip(" .") or "漫画"


def _append(archive, name, file):
    size = file.seek(0, os.SEEK_END)
    if archive.fp.tell() + size > MAX_BYTES:
        raise local_cbz.ComicArchiveLimitError("组合包超过容量限制，请减少所选卷或格式")
    file.seek(0)
    with archive.open(name, "w") as target:
        shutil.copyfileobj(file, target, 256 << 10)


@bp.route("/api/manga/<source>/<comic_id>/volume-export", methods=["GET", "POST"])
def export_volumes(source, comic_id):
    source = state._safe_seg(source, "漫画源")
    cid = state._safe_comic_id(source, comic_id)
    try:
        plan = _inventory(source, cid)
        if request.method != "POST":
            return {
                "revision": plan.revision,
                "volumes": plan.options(),
                "formats": _FORMATS,
            }
        if request.is_json:
            selection = request.get_json()
        else:
            selection = {
                "revision": request.form.get("revision"),
                "volumes": request.form.getlist("volumes"),
                "formats": request.form.getlist("formats"),
            }
        if not isinstance(selection, dict):
            return state._err_json("请选择卷册和格式", 400)
        if plan.revision != selection.get("revision"):
            return state._err_json("本地目录、文件或作品资料已变动，请重新核对", 409)
        volumes, formats = selection.get("volumes"), selection.get("formats")
        if not _choice(volumes, plan.scopes) or not _choice(formats, _FORMATS):
            return state._err_json("所选卷册或格式无效，请重新选择", 400)
        if any(plan.scopes[key]["missing"] for key in volumes):
            return state._err_json("所选范围缺少完整章节，请补齐后导出", 409)
        with ExitStack() as resources:
            if not _slot.acquire(blocking=False):
                return state._err_json("另一份组合包正在生成，请稍后重试", 429)
            resources.callback(_slot.release)
            source_file = (
                resources.enter_context(open_original(plan.original, cid))
                if plan.original
                else None
            )
            with ExitStack() as delivery:
                package = delivery.enter_context(TemporaryFile())
                with ZipFile(package, "w") as archive:
                    selected = set(volumes)
                    for key, scope in plan.scopes.items():
                        if key in selected:
                            plan.write_volume(archive, scope, formats, source_file)
                if _inventory(source, cid).revision != plan.revision:
                    return state._err_json(
                        "导出期间本地目录或文件已变动，请重新核对", 409
                    )
                size = package.tell()
                package.seek(0)
                response = send_file(
                    package,
                    as_attachment=True,
                    download_name=_filename(plan.info["title"]) + "-分卷.zip",
                    mimetype="application/zip",
                    max_age=0,
                )
                response.content_length = size
                response.cache_control.no_store = True
                response.call_on_close(delivery.pop_all().close)
                return response
    except FileNotFoundError:
        return state._err_json("本地文件已缺失，请重新核对", 409)
    except local_cbz.ComicArchiveLimitError:
        return state._err_json("超过漫画包的页数或容量限制，请减少卷册或格式", 409)
    except (TypeError, ValueError, BadZipFile, KeyError, NotImplementedError) as exc:
        return state._err_response(exc, 409, "本地漫画校验失败，请重新核对")
    except OSError as exc:
        return state._err_response(exc, 503, "导出失败，请检查本地文件与可用空间")
