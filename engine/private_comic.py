"""Read a CBZ index and one chosen page without staging the entire archive.

This engine contract is not yet a browse-page or reader entry. Providers supply
one version-bound random-access context; callers must retain that revision.
"""
from contextlib import contextmanager
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from .private_dav import DavError
from .remote_file import MAX_PAGE
from .manga.local_cbz import _archive_catalog, _metadata_xml, split_chapters
from .manga.image_validation import page_info

FORMATS = ("JPEG", "PNG", "WEBP", "GIF")


@contextmanager
def _archive(client, path, etag, size, monitor=None):
    try:
        with client.open_random(path, etag, size, monitor=monitor) as source:
            with ZipFile(source) as archive:
                fields, chapters, marks, bookmarks, meta = _archive_catalog(archive)
                if meta is not None:
                    root = _metadata_xml(archive, meta)
                    namespace = root.tag.removesuffix("ComicInfo")
                    if any((node.text or "").strip().casefold() == "early childhood"
                           for node in root.findall(namespace + "AgeRating")):
                        raise DavError("该漫画的出版分级标明面向低龄儿童，无法从在线书目导入", 422)
                yield source, archive, fields, chapters, marks, bookmarks
    except (BadZipFile, EOFError, NotImplementedError, RuntimeError, CompressionError) as exc:
        raise DavError("远端 CBZ 损坏、已加密或压缩方式不支持", 422) from exc
    except ValueError as exc:
        if isinstance(exc, DavError):
            raise
        raise DavError(str(exc), 422) from exc


def catalog(client, path, etag, size, monitor=None):
    with _archive(client, path, etag, size, monitor) as (_, _zip, fields, chapters, _marks, bookmarks):
        # No image member is opened to infer spreads or make thumbnails here.
        volumes, episodes = split_chapters([dict(id=ident, name=label, count=len(pages))
                                           for ident, label, pages in chapters])
        return dict(title=fields.get("Title") or PurePosixPath(path[-1]).stem,
                    author=fields.get("Writer", ""), revision=etag, size=size,
                    chapters=volumes + episodes,
                    bookmarks=bookmarks)


def page(client, path, etag, size, chapter_id, index, monitor=None):
    with _archive(client, path, etag, size, monitor) as (source, archive, _fields, chapters, _marks, _bookmarks):
        chapter = next((pages for ident, _, pages in chapters if ident == chapter_id), None)
        if chapter is None or type(index) is not int or not 0 <= index < len(chapter):
            raise DavError("远端画册章节或页号不存在", 404)
        member = chapter[index]
        if not 0 < member.file_size <= MAX_PAGE or member.compress_size > MAX_PAGE:
            raise DavError("远端漫画单页超过读取上限", 413)
        source.max_read = MAX_PAGE
        data = archive.read(member)  # ZipFile validates the selected member CRC.
        format, width, height = page_info(data, member.filename, FORMATS)
        mime = "image/" + ("jpeg" if format == "JPEG" else format.lower())
        return data, mime, width, height
