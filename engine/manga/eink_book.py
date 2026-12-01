"""Write a rendered offline ComicInfo edition as a PNG CBZ or fixed-layout EPUB 3."""

import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from html import escape
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile

from lxml import etree

from engine.epub_export import _CONTAINER

from . import local_cbz
from .comicinfo_export import _archive, _field, _xml
from .image_validation import MAX_PAGE, page_info


@contextmanager
def _destination(target):
    if isinstance(target, (str, bytes, os.PathLike)):
        try:
            fd = os.open(target, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            with open(target, "r+b") as stream:
                yield stream
        else:
            with os.fdopen(fd, "w+b") as stream:
                try:
                    yield stream
                except BaseException:
                    # Remove only the path we created, even if it was replaced meanwhile.
                    if os.path.exists(target) and os.path.samestat(
                        os.fstat(stream.fileno()), os.lstat(target)
                    ):
                        os.unlink(target)
                    raise
    elif getattr(target, "seekable", lambda: False)():
        position = target.tell()
        try:
            yield target
        except BaseException:
            target.seek(position)
            raise
    else:
        # Roll back renderer/validation failures before writing to a forward-only sink.
        with TemporaryFile() as stream:
            yield stream
            while chunk := stream.read(256 << 10):
                pending = memoryview(chunk)
                while pending:
                    written = target.write(pending)
                    if not written or not 0 < written <= len(pending):
                        raise OSError("输出流未能写入完整漫画包")
                    pending = pending[written:]


def _edition(archive):
    _, catalog, _, _, meta = local_cbz._archive_catalog(archive)
    if meta is None:
        raise ValueError("漫画包缺少 ComicInfo.xml")
    root = local_cbz._metadata_xml(archive, meta)
    if root.getroottree().docinfo.doctype:
        raise ValueError("ComicInfo.xml 含 DTD，无法导出")
    # ComicInfo Image indexes refer to the natural order of the complete paths,
    # even when a subdirectory sorts between two leaves of its parent.
    images = sorted(
        (e for _, _, group in catalog for e in group), key=local_cbz._page_order
    )
    if any(e.file_size > MAX_PAGE for e in images):
        raise ValueError("原漫画页超过单页限制")
    _field(root, "PageCount", len(images))
    ns = etree.QName(root).namespace
    pages = root.find(etree.QName(ns, "Pages"))
    if pages is None:
        pages = etree.SubElement(root, etree.QName(ns, "Pages"))
        trailing = {
            etree.QName(ns, name)
            for name in ("CommunityRating", "MainCharacterOrTeam", "Review")
        }
        for child in root:
            if child.tag in trailing:
                child.addprevious(pages)
                break
    tag = etree.QName(ns, "Page")
    original_marks = {}
    for page in pages.findall(tag):
        index = int(page.get("Image", ""))
        if not 0 <= index < len(images) or images[index] in original_marks:
            raise ValueError("ComicInfo.xml 页号重复或超出范围")
        original_marks[images[index]] = page

    groups = [{"name": name, "entries": entries} for _, name, entries in catalog]
    # write_comicinfo_cbz encodes its caller-selected order in the folder and leaf
    # numbers. A generated folder such as "00002 卷" can itself resemble a volume.
    indexed = all(
        group["name"].partition(" ")[0] == f"{n:05d}"
        and all(
            PurePosixPath(e.filename).stem == f"{i:05d}"
            for i, e in enumerate(group["entries"], 1)
        )
        for n, group in enumerate(groups, 1)
    )
    if not indexed:
        volumes, episodes = local_cbz.split_chapters(groups)
        groups = volumes + episodes

    ordered = []
    for group in groups:
        label = group["name"]
        for i, entry in enumerate(group["entries"]):
            page = original_marks.get(entry)
            if page is None:
                page = etree.Element(tag)
            page.set("Image", str(len(ordered)))
            if (
                i == 0
                and label
                and not page.get("Bookmark", "").strip()
                and len(PurePosixPath(entry.filename.replace("\\", "/")).parts) > 1
            ):
                page.set("Bookmark", label)
            pages.append(page)  # moves existing nodes, preserving other attributes
            ordered.append((entry, page))
    return root, ordered


def _language(root):
    language = (root.findtext("{*}LanguageISO") or "").strip()
    return (
        language
        if re.fullmatch(r"[a-zA-Z]{1,8}(?:-[a-zA-Z0-9]{1,8})*", language)
        else "und"
    )


def _xhtml(language, title, body, head=""):
    return (
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'lang="{language}" xml:lang="{language}"><head><title>{escape(title)}</title>{head}</head>'
        f"<body>{body}</body></html>"
    )


def _epub_page(language, stem, label, width, height, suffix):
    viewport = f'<meta name="viewport" content="width={width}, height={height}"/>'
    style = "<style>html, body { margin: 0; padding: 0 } img { display: block }</style>"
    body = f'<img src="{stem}{suffix}" width="{width}" height="{height}" alt="{escape(label)}"/>'
    return _xhtml(language, label, body, viewport + style)


def _identifier(book_key, root, ordered):
    if book_key is not None:
        return uuid5(NAMESPACE_URL, "urn:webnovel-rules:eink:key:" + book_key)
    # Exclude ZIP timestamps, compression and rendering choices. JSON arrays
    # delimit arbitrary Unicode names without relying on a separator character.
    fields = [
        root.findtext("{*}" + field) or ""
        for field in ("Title", "Series", "Number", "Volume", "Writer")
    ]
    digest = hashlib.sha256(json.dumps(fields).encode("ascii"))
    for entry, _ in ordered:
        record = [entry.filename.replace("\\", "/"), entry.file_size, entry.CRC]
        digest.update(json.dumps(record).encode("ascii"))
    return uuid5(NAMESPACE_URL, "urn:webnovel-rules:eink:edition:" + digest.hexdigest())


def _epub_index(archive, root, ordered, language, book_key, formats):
    title = (
        (root.findtext("{*}Title") or "").strip()
        or (root.findtext("{*}Series") or "").strip()
        or "漫画"
    )
    direction = (
        "rtl"
        if (root.findtext("{*}Manga") or "").strip() == "YesAndRightToLeft"
        else "ltr"
    )
    author = (root.findtext("{*}Writer") or "").strip()
    creator = f"<dc:creator>{escape(author)}</dc:creator>" if author else ""
    cover = next(
        (
            i
            for i, (_, mark) in enumerate(ordered)
            if "FrontCover" in mark.get("Type", "").split()
        ),
        0,
    )
    items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    ]
    spine, toc, page_list = [], [], []
    for index, (_, mark) in enumerate(ordered):
        number = index + 1
        stem = f"p{number:05d}"
        prop = ' properties="cover-image"' if index == cover else ""
        suffix, mime = formats[index]
        items.append(
            f'<item id="{stem}-img" href="{stem}{suffix}" media-type="{mime}"{prop}/>'
        )
        items.append(
            f'<item id="{stem}" href="{stem}.xhtml" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="{stem}"/>')
        page_list.append(f'<li><a href="{stem}.xhtml">{number}</a></li>')
        bookmark = mark.get("Bookmark", "").strip()
        if bookmark or index == 0:
            toc.append(
                f'<li><a href="{stem}.xhtml">{escape(bookmark or title)}</a></li>'
            )
    nav = (
        f'<nav epub:type="toc"><h1>目录</h1><ol>{"".join(toc)}</ol></nav>'
        f'<nav epub:type="page-list"><h2>页码</h2><ol>{"".join(page_list)}</ol></nav>'
    )
    archive.writestr("EPUB/nav.xhtml", _xhtml(language, "目录", nav))
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    archive.writestr(
        "EPUB/package.opf",
        (
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="book-id">urn:uuid:{_identifier(book_key, root, ordered)}</dc:identifier>'
            f"<dc:title>{escape(title)}</dc:title><dc:language>{language}</dc:language>{creator}"
            f'<meta property="dcterms:modified">{modified}</meta>'
            '<meta property="rendition:layout">pre-paginated</meta>'
            '<meta property="rendition:spread">none</meta></metadata>'
            f'<manifest>{"".join(items)}</manifest><spine page-progression-direction="{direction}">'
            f"{''.join(spine)}</spine></package>"
        ),
    )


def write_eink_book(
    target, source, *, width, height, palette, output_format, render_page, book_key=None
) -> None:
    """Render a seekable ComicInfo CBZ. Pass the requested canvas and palette through to render_page.

    target may be a new/empty path or a binary output stream. Seekable targets must
    be empty and are rewound on success, emptied on failure. source stays open at
    its original position. A new path is removed on failure. The renderer may
    raise a cancellation exception at any page boundary to abort the edition.
    An optional string book_key identifies the logical scope across EPUB exports.
    """
    if output_format not in ("cbz", "epub"):
        raise ValueError("墨水屏漫画格式必须是 cbz 或 epub")
    if (
        type(width) is not int
        or type(height) is not int
        or min(width, height) < 1
        or width * height > 32_000_000
    ):
        raise ValueError("墨水屏页面尺寸无效或过大")
    def render(data):
        return render_page(data, width, height, palette)

    _write_book(target, source, output_format, book_key, render)


def write_color_epub(target, source, *, book_key):
    """Package original JPEG, PNG, GIF and WebP pages without rasterizing them."""
    _write_book(target, source, "epub", book_key)


def _write_book(target, source, output_format, book_key, render=None):
    position = source.tell()
    try:
        if source.seek(0, os.SEEK_END) > local_cbz.MAX_ARCHIVE:
            raise local_cbz.ComicArchiveLimitError("原漫画包超出容量限制")
        with ZipFile(source) as original:
            root, ordered = _edition(original)
            epub = output_format == "epub"
            language = _language(root)
            with _destination(target) as stream, _archive(stream) as archive:
                if epub:
                    archive.writestr("mimetype", b"application/epub+zip")
                    archive.writestr("META-INF/container.xml", _CONTAINER)
                formats = []
                for number, (entry, mark) in enumerate(ordered, 1):
                    data = original.read(entry)
                    if render:
                        data = render(data)
                        if not isinstance(data, bytes) or len(data) > MAX_PAGE:
                            raise ValueError("渲染结果无效或超过单页限制")
                    if stream.tell() + len(data) > local_cbz.MAX_ARCHIVE:
                        raise local_cbz.ComicArchiveLimitError("导出的漫画包超出容量限制")
                    fmt, w, h = page_info(data, entry.filename,
                                          ("PNG",) if render else local_cbz.IMAGE_FORMATS,
                                          oriented=not render)
                    if min(w, h) <= 0:
                        raise ValueError("无法确定漫画页的显示尺寸")
                    suffix = local_cbz.IMAGE_FORMATS[fmt]
                    stem = f"p{number:05d}"
                    if epub:
                        formats.append((suffix, "image/" + fmt.lower()))
                        archive.writestr(f"EPUB/{stem}{suffix}", data)
                        label = mark.get("Bookmark") or f"第 {number} 页"
                        archive.writestr(
                            f"EPUB/{stem}.xhtml",
                            _epub_page(language, stem, label, w, h, suffix),
                        )
                    else:
                        archive.writestr(f"{stem}.png", data)
                        mark.set("ImageWidth", str(w))
                        mark.set("ImageHeight", str(h))
                        mark.set("ImageSize", str(len(data)))
                    del data
                if epub:
                    _epub_index(archive, root, ordered, language, book_key, formats)
                else:
                    archive.writestr("ComicInfo.xml", _xml(root))
    finally:
        source.seek(position)
