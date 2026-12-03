"""Write a portable ComicInfo 2.0 edition to a fresh temporary stream, entirely offline."""

import os
import re
import shutil
import stat
from contextlib import contextmanager
from copy import copy
from pathlib import Path, PurePosixPath
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from lxml import etree

from engine.book_transfer import segment

from . import local_cbz
from .download_manager import _CHAPTER_NUMERAL, _is_volume_only, chapter_number
from .image_validation import MAX_PAGE, page_info

# ComicInfo uses an xs:sequence. Insert edits in schema order, even when original
# creator credits, publication fields or a trailing Review are present.
_FIELDS = """Title Series Number Count Volume AlternateSeries AlternateNumber AlternateCount
Summary Notes Year Month Day Writer Penciller Inker Colorist Letterer CoverArtist Editor
Publisher Imprint Genre Web PageCount LanguageISO Format BlackAndWhite Manga Characters
Teams Locations ScanInformation StoryArc SeriesGroup AgeRating Pages CommunityRating
MainCharacterOrTeam Review""".split()  # noqa: SIM905
_MAX_ENTRIES = 20_000
_MAX_XML = 2 << 20


def _field(root, name, value):
    if value is None or value == "":
        return
    namespace = etree.QName(root).namespace
    prefix = f"{{{namespace}}}" if namespace else ""
    tag = prefix + name
    element = root.find(tag)
    if element is None:
        element = etree.Element(tag)
        following = {prefix + key for key in _FIELDS[_FIELDS.index(name) + 1 :]}
        for child in root:
            if child.tag in following:
                child.addprevious(element)
                break
        else:
            root.append(element)
    element.text = str(value)


def _direction(root, choice, original=None):
    if choice not in ("auto", "rtl", "ltr"):
        raise ValueError("阅读方向必须是 auto、rtl 或 ltr")
    value = original if choice == "auto" else choice
    if value == "rtl":
        _field(root, "Manga", "YesAndRightToLeft")
    elif choice == "ltr" and root.findtext("{*}Manga") == "YesAndRightToLeft":
        _field(root, "Manga", "Yes")


def _named_volume(label):
    if _is_volume_only(label):
        n = chapter_number(re.search(_CHAPTER_NUMERAL, label).group())
        if 0 <= n <= 2147483647 and n.is_integer():
            return int(n)
    return None


def _volume(rows):
    # A volume must describe the entire selection. One numbered chapter among
    # other unlabelled chapters is insufficient evidence.
    volumes = set()
    for row in rows:
        known = {_named_volume(row.get(key) or "") for key in ("group", "name")} - {
            None
        }
        if len(known) != 1:
            return None
        volumes.update(known)
    return volumes.pop() if len(volumes) == 1 else None


def _volume_number(value):
    if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value.strip()):
        value = int(value)
    if type(value) is not int or not -(2**31) <= value < 2**31:
        raise ValueError("卷号必须是有效的 ComicInfo 册号")
    return None if value == -1 else value


def _metadata_root(metadata, rows, direction):
    root = etree.Element("ComicInfo")
    for tag, key in (
        ("Title", "title"),
        ("Series", "series"),
        ("Number", "number"),
        ("Summary", "description"),
        ("Writer", "author"),
        ("SeriesGroup", "series_group"),
    ):
        value = metadata.get(key)
        if isinstance(value, (list, tuple)) and key in ("author", "series_group"):
            value = ", ".join(value)
        if (
            value is not None
            and not isinstance(value, str)
            and not (key == "number" and type(value) is int)
        ):
            raise ValueError(f"漫画资料字段无效：{key}")
        _field(root, tag, value)
    volume = metadata.get("volume")
    if volume in (None, ""):
        volume = _volume(rows)
    else:
        volume = _volume_number(volume)
        if volume is not None and volume < 0:
            raise ValueError("已知卷号必须是非负整数")
    _field(root, "Volume", volume)
    _direction(root, direction, metadata.get("page_direction"))
    return root


@contextmanager
def _archive(out):
    if isinstance(out, (str, bytes, os.PathLike)) or out.seek(0, os.SEEK_END):
        raise ValueError("请使用新的空临时文件导出漫画")
    try:
        with ZipFile(out, "w", ZIP_STORED) as archive:
            yield archive
        if out.tell() > local_cbz.MAX_ARCHIVE:
            raise local_cbz.ComicArchiveLimitError("导出的漫画包超出 CBZ 容量限制")
        out.seek(0)
    except BaseException:
        out.seek(0)
        out.truncate()
        raise


def _xml(root):
    xml = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    if len(xml) > _MAX_XML:
        raise ValueError("ComicInfo.xml 过大")
    return xml


def _book_path(directory):
    directory = Path(directory)
    return (
        directory.parent.parent.resolve()
        / segment(directory.parent.name)
        / segment(directory.name)
    )


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _page_files(directories, books, used):
    pages = {}
    chapter_dirs = set()
    for item in directories:
        item = Path(item)
        book = _book_path(item.parent)
        directory = book / segment(item.name)
        if book not in books or directory.resolve(strict=True) != directory:
            raise ValueError("章节目录不属于本次导出的作品，或目录包含链接")
        if directory in used:
            raise ValueError("多个章节指向同一份本地媒体")
        chapter_dirs.add(directory)
        for path in sorted(directory.iterdir()):
            match = re.match(r"^([0-9]+)", path.name)
            if not match or path.suffix.lower() not in local_cbz.PAGE_TYPES | {".avif"}:
                continue
            index = int(match[1])
            if index not in pages:
                st = path.lstat()
                if not stat.S_ISREG(st.st_mode):
                    raise ValueError("漫画页不是普通文件")
                pages[index] = path, _stamp(st)
    used.update(chapter_dirs)
    return pages


def _open_local(name, flags):
    return os.open(
        name, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    )


def _read_page(path, stamp):
    with open(path, "rb", opener=_open_local) as file:
        before = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or _stamp(before) != stamp
            or path.resolve(strict=True) != path
        ):
            raise ValueError("导出期间漫画页已更改，请重试")
        if before.st_size > MAX_PAGE:
            raise ValueError("漫画页超过单页限制")
        data = file.read(before.st_size + 1)
        if len(data) != before.st_size or _stamp(os.fstat(file.fileno())) != stamp:
            raise ValueError("导出期间漫画页已更改，请重试")
    fmt, width, height = page_info(data, path.name, local_cbz.IMAGE_FORMATS)
    return data, local_cbz.IMAGE_FORMATS[fmt], width, height


def write_comicinfo_cbz(
    out, *, metadata, chapters, book_dirs, resolve_chapter_dirs, direction="auto"
):
    """Export one work (or one selected chapter) into an empty seekable binary stream.

    chapters: ordered complete local catalog rows (id, name, group, optional
    download_page_count and zero-based double_pages). Use the reader's selected
    order, including whole-volume entries. book_dirs: trusted storage/source/id
    directories for this same edition and known transport aliases only.
    resolve_chapter_dirs(id): the server's downloaded_only=True resolver, in
    reader precedence order. Neither paths nor chapter lists come from the client.
    metadata: optional title, series, number, volume, description, author,
    series_group and page_direction fields. direction: auto/ltr/rtl.
    Success rewinds out; failure leaves a new stream empty. No source file is written.
    """
    rows = list(chapters)
    if not rows:
        raise ValueError("没有可导出的已下载章节")
    ids = [segment(row["id"]) for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("本地导出目录包含重复章节")
    root = _metadata_root(metadata, rows, direction)
    marks = etree.SubElement(root, "Pages")
    seen_directories = set()
    books = {_book_path(book) for book in book_dirs}
    with _archive(out) as archive:
        total_bytes = total_pages = 0
        for chapter_no, row in enumerate(rows, 1):
            directories = list(resolve_chapter_dirs(row["id"]))
            pages = _page_files(directories, books, seen_directories)
            count = len(pages)
            expected = row.get("download_page_count")
            if (
                not count
                or (expected not in (None, "", 0, "0") and int(expected) != count)
                or min(pages) != 0
                or max(pages) != count - 1
            ):
                raise ValueError("选中的章节缺页，请补齐后导出")
            if total_pages + count + 1 > _MAX_ENTRIES:
                raise local_cbz.ComicArchiveLimitError("导出页数超出 CBZ 限制")
            spreads = set(row.get("double_pages") or ())
            name = row.get("name") or ""
            group = row.get("group") or ""
            label = " · ".join(dict.fromkeys(v for v in (group, name) if v))
            # Fixed-width prefixes make ZIP, lexical and natural order agree.
            safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")[:48]
            folder = f"{chapter_no:05d}" + (" " + safe if safe else "")
            for index in range(count):
                data, ext, width, height = _read_page(*pages[index])
                total_bytes += len(data)
                if total_bytes > local_cbz.MAX_ARCHIVE:
                    raise local_cbz.ComicArchiveLimitError("导出的漫画包超出 CBZ 容量限制")
                mark = etree.SubElement(
                    marks,
                    "Page",
                    Image=str(total_pages),
                    ImageSize=str(len(data)),
                    ImageWidth=str(width),
                    ImageHeight=str(height),
                )
                if index in spreads:
                    mark.set("DoublePage", "true")
                if not index and label:
                    mark.set("Bookmark", label)
                archive.writestr(ZipInfo(f"{folder}/{index + 1:05d}{ext}"), data)
                total_pages += 1
        _field(root, "PageCount", total_pages)
        # A content-addressed local import must keep its identity across retries.
        archive.writestr(ZipInfo("ComicInfo.xml"), _xml(root))


def _chapter_xml_pages(root, images, entries):
    """Remap original Page elements (including extensions) to the selected leaves."""
    namespace = etree.QName(root).namespace
    pages = root.find(etree.QName(namespace, "Pages").text)
    if pages is None:
        return
    positions = {entry: i for i, entry in enumerate(entries)}
    selected = {}
    for page in pages.findall(etree.QName(namespace, "Page").text):
        index = int(page.get("Image", ""))
        if not 0 <= index < len(images):
            raise ValueError("原漫画逐页标记超出页数")
        pages.remove(page)
        local = positions.get(images[index])
        if local is not None:
            if local in selected:
                raise ValueError("原漫画中有重复页号")
            page.set("Image", str(local))
            selected[local] = page
    pages.extend(selected[i] for i in sorted(selected))


def _imported_spreads(src, info, chapters, marks):
    saved = {
        row["id"]: row["double_pages"]
        for row in info.get("chapters") or ()
        if isinstance(row, dict)
        and isinstance(row.get("id"), str)
        and isinstance(row.get("double_pages"), list)
    }
    spreads = set()
    for cid, _, entries in chapters:
        indexes = {i for i in saved.get(cid, ()) if type(i) is int}
        if info.get("spread_version") != 1 or cid not in saved:
            indexes.update(local_cbz._archived_spreads(src, entries, marks))
        spreads.update(entries[i] for i in indexes if 0 <= i < len(entries))
    return spreads


def write_imported_comicinfo_cbz(
    out, *, original, info, overrides=None, direction="auto", chapter_id=None,
    chapter_ids=None, scope_label=None, scope_volume=None,
):
    """Write a complete imported edition or one original catalog chapter; return its title.

    The caller owns original: pass the read-only descriptor returned by
    server.imported_file.open_original(path, cid) after SHA-256 verification.
    chapter_id is the importer's opaque folder ID. An unknown ID raises KeyError.
    A volume selection supplies ordered chapter_ids, scope_label and scope_volume.
    Whole editions retain their original members. Chapter editions carry the
    selected image bytes in reader order with the original folder and padded
    page names. Their ComicInfo page indexes are local to the new archive.
    """
    if isinstance(original, (str, bytes, os.PathLike)) or original.writable():
        raise ValueError("请传入已校验的只读原漫画文件流")
    st = os.fstat(original.fileno())
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("原漫画包不是普通文件")
    original_stamp = _stamp(st)
    with ZipFile(original) as src:
        _, catalog, marks, _, meta = local_cbz._archive_catalog(src)
        images = sorted(
            (entry for _, _, entries in catalog for entry in entries),
            key=local_cbz._page_order,
        )
        selected = catalog
        if chapter_id is not None:
            selected = [chapter for chapter in catalog if chapter[0] == chapter_id]
            if not selected:
                raise KeyError(chapter_id)
        scoped = chapter_ids is not None
        paths = {}
        if scoped:
            if chapter_id is not None or not chapter_ids or len(set(chapter_ids)) != len(chapter_ids):
                raise ValueError("分卷章节选择无效")
            by_id = {chapter[0]: chapter for chapter in catalog}
            selected = [by_id[key] for key in chapter_ids]
            for number, (_, name, leaves) in enumerate(selected, 1):
                label = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name.rsplit("/", 1)[-1])[:48]
                for index, entry in enumerate(leaves, 1):
                    suffix = PurePosixPath(entry.filename).suffix.lower()
                    paths[entry] = f"{number:05d} {label}/{index:05d}{suffix}"
        if meta is not None:
            root = local_cbz._metadata_xml(src, meta)
            if root.getroottree().docinfo.doctype:
                raise ValueError("ComicInfo.xml 含 DTD，无法导出")
            _direction(root, direction)
        else:
            root = _metadata_root(
                dict(info, description=info.get("description") or info.get("intro")),
                [],
                direction,
            )
        for key, tag in (("title", "Title"), ("description", "Summary"), ("series", "Series")):
            _field(root, tag, (overrides or {}).get(key))
        namespace = etree.QName(root).namespace
        title = (
            root.findtext(etree.QName(namespace, "Title").text)
            or info.get("title")
            or ""
        )
        spread_entries = _imported_spreads(src, info, selected, marks)

        if chapter_id is None and not scoped:
            members = src.infolist()
        else:
            if scoped:
                label, entries = scope_label, list(paths)
            else:
                _, label, entries = selected[0]
            _chapter_xml_pages(root, images, entries)
            if not title:
                title = label
            elif title != label and not title.endswith(f" · {label}"):
                title = f"{title} · {label}"
            _field(root, "Title", title)
            volume = root.find(etree.QName(namespace, "Volume").text)
            if scoped:
                if volume is not None:
                    root.remove(volume)
                _field(root, "Volume", scope_volume)
            elif volume is None:
                _field(root, "Volume", _named_volume(label.rsplit("/", 1)[-1]))
            else:
                number = _volume_number((volume.text or "").strip() or "-1")
                if number is None:
                    root.remove(volume)
                else:
                    volume.text = str(number)
            images = members = entries
        count = len(images)
        _field(root, "PageCount", count)
        spreads = {i for i, entry in enumerate(images) if entry in spread_entries}
        xml = (
            local_cbz._marked_xml(root, count, spreads)
            if spreads or chapter_id is not None or scoped
            else _xml(root)
        )
        append_xml = meta not in members
        if (
            len(members) + append_xml > _MAX_ENTRIES
            or sum(e.file_size for e in members if e is not meta) + len(xml)
            > local_cbz.MAX_ARCHIVE
        ):
            raise local_cbz.ComicArchiveLimitError("导出的漫画包超出 CBZ 限制")
        with _archive(out) as dest:
            dest.comment = src.comment
            for index, entry in enumerate(members):
                path = PurePosixPath(entry.filename.replace("\\", "/"))
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or stat.S_ISLNK(entry.external_attr >> 16)
                ):
                    raise ValueError("原漫画包含无效文件路径")
                if entry is meta:
                    dest.writestr("ComicInfo.xml", xml)
                else:
                    member = copy(entry)
                    if scoped:
                        member.filename = paths[entry]
                    elif chapter_id is not None:
                        member.filename = str(
                            path.with_name(f"{index + 1:05d}{path.suffix.lower()}")
                        )
                    with src.open(entry) as reader, dest.open(member, "w") as writer:
                        shutil.copyfileobj(reader, writer, 256 * 1024)
            if append_xml:
                dest.writestr("ComicInfo.xml", xml)
            if _stamp(os.fstat(original.fileno())) != original_stamp:
                raise ValueError("导出期间原漫画包已更改，请重试")
    return title
