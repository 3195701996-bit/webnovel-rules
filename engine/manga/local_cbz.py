"""Import an image archive into the same offline chapter layout as a downloaded comic."""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from copy import copy
from collections import defaultdict
from contextlib import contextmanager
from functools import lru_cache
from io import BytesIO
from pathlib import Path, PurePosixPath
from statistics import median
from zipfile import BadZipFile, ZipFile

from ..adapters.content_evidence import content_topics
from . import acbf
from .image_validation import MAX_PAGE, oriented_size, page_info


SOURCE = 'local_cbz'
PAGE_TYPES = {'.jpg', '.jpeg', '.png', '.gif', '.webp'}
IMAGE_FORMATS = {'JPEG': '.jpg', 'PNG': '.png', 'GIF': '.gif', 'WEBP': '.webp'}
MAX_ARCHIVE = 1 << 30


class ComicArchiveLimitError(ValueError):
    """The selected pages exceed the capacity of one portable edition."""


def _natural(name):
    # Compare digit runs by magnitude, keeping ZIP insertion order irrelevant.
    def part(token):
        if token.isascii() and token.isdigit():
            value = token.lstrip('0') or '0'
            return 1, len(value), value
        return 0, token.casefold()
    return tuple(part(t) for t in re.split(r'([0-9]+)', name)), name


def _metadata_xml(archive, metadata):
    from lxml import etree

    if metadata.file_size > 2 << 20:
        raise ValueError('ComicInfo.xml 过大')
    try:
        root = etree.fromstring(archive.read(metadata), etree.XMLParser(resolve_entities=False,
                                load_dtd=False, no_network=True))
    except etree.XMLSyntaxError as exc:
        raise ValueError('ComicInfo.xml 无法解析') from exc
    if etree.QName(root).localname != 'ComicInfo':
        raise ValueError('ComicInfo.xml 缺少 ComicInfo 根节点')
    return root


def _metadata(archive, metadata):
    if metadata is None:
        return {}, {}
    root = _metadata_xml(archive, metadata)
    fields = {k: (root.findtext('{*}' + k) or '').strip()
              for k in ('Title', 'Series', 'Number', 'Volume', 'Year', 'Writer', 'Summary', 'Manga', 'Genre', 'Tags')}
    namespace = root.tag.removesuffix('ComicInfo')
    labels = (value for name in ('Genre', 'Tags')
              for value in (root.findtext(namespace + name) or '').split(','))
    fields['content_topics'] = content_topics(labels)
    pages = {}
    for page in root.findall('./{*}Pages/{*}Page'):
        try:
            index = int(page.get('Image', ''))
        except ValueError:
            continue
        flag = page.get('DoublePage', '').strip().casefold()
        role = page.get('Type', '').casefold()
        pages[index] = {'cover': role == 'frontcover', 'role': role,
                        'spread': flag in ('true', '1') if flag else None,
                        'bookmark': page.get('Bookmark', '').strip()[:300]}
    return fields, pages


def split_chapters(rows, *, label="name"):
    """Keep natural folder order within each section and read whole volumes first."""
    from engine.manga.download_manager import _is_volume_only
    volumes, episodes = [], []
    for row in rows:
        (volumes if _is_volume_only(row[label].rsplit("/", 1)[-1]) else episodes).append(row)
    return volumes, episodes


def _write_page(archive, entry, directory, index):
    if entry.file_size > MAX_PAGE:
        raise ValueError(f'单页文件过大：{entry.filename}')
    data = archive.read(entry)
    fmt, width, height = page_info(data, entry.filename, IMAGE_FORMATS, oriented=True)
    ext = IMAGE_FORMATS[fmt]
    destination = directory / f'{index:04d}{ext}'
    destination.write_bytes(data)
    return destination, (width, height)


def _spread_indexes(sizes, marks):
    """Infer intact two-leaf scans among portrait leaves of this chapter."""
    portraits = [w / h for (w, h), mark in zip(sizes, marks)
                 if 0 < w < h and 0.45 <= w / h <= 0.93 and not mark.get('spread')
                 and mark.get('role', '') in ('', 'story')]
    reference = median(portraits) if len(portraits) >= 2 else None
    result = []
    for index, ((w, h), mark) in enumerate(zip(sizes, marks)):
        flag = mark.get('spread')
        if flag is None and reference and w > h > 0 and mark.get('role', '') in ('', 'story'):
            # Compare shapes, not pixel resolutions, so differently scaled leaves
            # remain comparable. Uniform landscape albums have no portrait reference.
            flag = 1.7 <= w / h / reference <= 2.35
        if flag:
            result.append(index)
    return result


def _header_size(data):
    from PIL import Image

    if len(data) >= 30 and data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        # Pillow's WebP decoder requires a complete RIFF. The canvas or first
        # key frame gives the dimensions without reading a whole archived page.
        chunk = data[12:16]
        if chunk == b'VP8X':
            if data[20] & 8:  # EXIF orientation may change the display axes
                return 0, 0
            return 1 + int.from_bytes(data[24:27], 'little'), 1 + int.from_bytes(data[27:30], 'little')
        if chunk == b'VP8L' and data[20] == 0x2f:
            packed = int.from_bytes(data[21:25], 'little')
            return 1 + (packed & 0x3fff), 1 + ((packed >> 14) & 0x3fff)
        if chunk == b'VP8 ' and data[23:26] == b'\x9d\x01\x2a':
            return int.from_bytes(data[26:28], 'little') & 0x3fff, int.from_bytes(data[28:30], 'little') & 0x3fff
    try:
        with Image.open(BytesIO(data), formats=('JPEG', 'PNG', 'GIF')) as image:
            return oriented_size(image)
    except (ValueError, OSError, EOFError, SyntaxError, Image.DecompressionBombError):
        return 0, 0


def _archived_spreads(archive, pages, marks):
    sizes = []
    for entry in pages:
        with archive.open(entry) as stream:
            sizes.append(_header_size(stream.read(64 * 1024)))
    return _spread_indexes(sizes, [marks.get(entry, {}) for entry in pages])


@lru_cache(maxsize=128)
def _legacy_spreads(original, revision, chapter_id):
    with ZipFile(original) as archive:
        _, chapters, marks, _, _ = _archive_catalog(archive)
        for identity, _, pages in chapters:
            if chapter_id == identity:
                return tuple(_archived_spreads(archive, pages, marks))
    return ()


def chapter_spreads(directory, info, chapter):
    recorded = chapter.get('double_pages', [])
    if info.get('spread_version') == 1:
        return recorded
    # For old imports, inspect only the requested chapter and retain its original
    # explicit flags if the source archive is missing or damaged.
    original = directory / 'original.cbz'
    try:
        revision = original.lstat()
        if not stat.S_ISREG(revision.st_mode):
            return recorded
        key = (revision.st_ino, revision.st_size, revision.st_mtime_ns, revision.st_ctime_ns)
        inferred = _legacy_spreads(original, key, chapter['id'])
    except (BadZipFile, OSError, EOFError, ValueError, NotImplementedError):
        return recorded
    return sorted(set(recorded).union(inferred))


def _page_order(entry):
    return _natural(entry.filename.replace("\\", "/"))


def _archive_members(archive):
    members = archive.infolist()
    if len(members) > 20000 or sum(i.file_size for i in members) > MAX_ARCHIVE:
        raise ComicArchiveLimitError('CBZ 展开体积或条目数量超过限制')
    grouped = defaultdict(list)
    seen = set()
    meta = None
    for entry in members:
        if entry.is_dir():
            continue
        path = PurePosixPath(entry.filename.replace('\\', '/'))
        if path.is_absolute() or '..' in path.parts:
            raise ValueError('CBZ 内的路径无效')
        if any(p.startswith('.') or p.casefold() == '__macosx' for p in path.parts):
            continue
        if path in seen:
            raise ValueError(f'压缩包包含同路径的文件：{path}')
        seen.add(path)
        if entry.flag_bits & 1:
            raise ValueError('无法读取已加密的 CBZ')
        if path.name.casefold() == 'comicinfo.xml':
            if meta is not None:
                raise ValueError('压缩包中有多份 ComicInfo.xml，请按册导入')
            meta = entry
        elif path.suffix.casefold() in PAGE_TYPES:
            grouped[path.parent.as_posix()].append(entry)
        elif path.suffix.casefold() in ('.avif', '.bmp', '.tif', '.tiff', '.jxl', '.heic', '.svg'):
            raise ValueError(f'漫画页格式暂未支持：{path.name}')
    if not grouped:
        raise ValueError('CBZ 中没有可阅读的漫画页')
    return grouped, meta


def require_available_catalog_cbz(stream):
    """Check the publisher's ComicInfo rating before opening any page or staging a book."""
    try:
        with ZipFile(stream) as archive:
            _, meta = _archive_members(archive)
            if meta is not None:
                root = _metadata_xml(archive, meta)
                namespace = root.tag.removesuffix('ComicInfo')
                if any((node.text or '').strip().casefold() == 'early childhood'
                       for node in root.findall(namespace + 'AgeRating')):
                    raise ValueError('该漫画的出版分级标明面向低龄儿童，无法从在线书目导入')
    except (BadZipFile, NotImplementedError) as exc:
        raise ValueError('CBZ 压缩包损坏或压缩方式暂未支持') from exc
    finally:
        stream.seek(0)


def _archive_catalog(archive):
    grouped, meta = _archive_members(archive)
    fields, descriptions = _metadata(archive, meta)
    ordered_paths = sorted((e for entries in grouped.values() for e in entries), key=_page_order)
    page_marks = {e: descriptions[i] for i, e in enumerate(ordered_paths) if i in descriptions}

    chapters = []
    bookmarks = []
    for folder in sorted(grouped, key=_natural):
        chapter_id = 'ch_' + hashlib.sha256(folder.encode()).hexdigest()[:24]
        label = '正文' if folder == '.' else folder
        pages = sorted(grouped[folder], key=lambda entry: _natural(PurePosixPath(entry.filename.replace('\\', '/')).name))
        chapters.append((chapter_id, label, pages))
        for number, entry in enumerate(pages, start=1):
            name = page_marks.get(entry, {}).get('bookmark')
            if name:
                bookmarks.append(dict(id=f'{chapter_id}:{number}', chapter_id=chapter_id,
                                      label=label, page=number, name=name))
    volumes, episodes = split_chapters(bookmarks, label="label")
    return fields, chapters, page_marks, volumes + episodes, meta


def embedded_bookmarks(directory, info):
    if not isinstance(info, dict):
        raise ValueError('本地漫画元数据无法读取')
    if 'embedded_bookmarks' in info:
        rows = info['embedded_bookmarks']
        if not isinstance(rows, list) or any(not isinstance(row, dict)
                or not all(isinstance(row.get(field), str) for field in ('id', 'chapter_id', 'label', 'name'))
                or type(row.get('page')) is not int or row['page'] < 1 for row in rows):
            raise ValueError('本地漫画页标无法读取')
        return rows
    # Previously imported archives retain their original file. Read only the ZIP directory and metadata.
    with ZipFile(directory / 'original.cbz') as archive:
        return _archive_catalog(archive)[3]


def _unpack(original, stage, name):
    with ZipFile(original) as archive:
        fields, catalog, page_marks, bookmarks, _ = _archive_catalog(archive)
        title = fields.get('Title') or ' '.join(filter(None, (fields.get('Series'), fields.get('Number')))) or name
        publisher = acbf.read_document(archive)
        direction = (publisher[2] if publisher else "") or ('rtl' if fields.get('Manga') == 'YesAndRightToLeft' else 'ltr')
        chapters = []
        first = cover = None
        for chapter_id, label, pages in catalog:
            directory = stage / chapter_id
            directory.mkdir()
            sizes, marks = [], []
            guided = {}
            for index, entry in enumerate(pages):
                page, size = _write_page(archive, entry, directory, index)
                sizes.append(size)
                if publisher is not None:
                    data = acbf.page_data(publisher, entry, size)
                    if data:
                        guided[str(index + 1)] = data
                first = first or page
                mark = page_marks.get(entry, {})
                marks.append(mark)
                if mark.get('cover') and cover is None:
                    cover = page
            if publisher is not None:
                acbf.save_chapter(directory, publisher[1], guided)
            chapters.append({'id': chapter_id, 'name': label,
                             'download_page_count': len(pages), 'double_pages': _spread_indexes(sizes, marks)})
        cover = cover or first
        cover_path = stage / ('cover' + cover.suffix)
        try:
            os.link(cover, cover_path)
        except OSError:
            shutil.copyfile(cover, cover_path)
        tags = list(dict.fromkeys(t.strip() for name in ('Genre', 'Tags')
                                  for t in fields.get(name, '').split(',') if t.strip()))
        return {'title': title, 'author': fields.get('Writer', ''), 'intro': fields.get('Summary', ''),
                'series': fields.get('Series', ''), 'volume': fields.get('Volume', ''),
                'number': fields.get('Number', ''), 'year': fields.get('Year', ''),
                'tags': tags, 'content_topics': fields.get('content_topics', []),
                'page_direction': direction,
                'chapters': chapters, 'embedded_bookmarks': bookmarks, 'spread_version': 1}


def _marked_xml(root, count, spreads):
    from lxml import etree

    namespace = etree.QName(root).namespace
    prefix = '{' + namespace + '}' if namespace else ''
    pages = root.find(prefix + 'Pages')
    if pages is None:
        pages = etree.Element(prefix + 'Pages')
        # ComicInfo 2.x uses an ordered sequence. Insert before any trailing fields.
        following = next((c for c in root if isinstance(c.tag, str) and etree.QName(c).localname
                          in ('CommunityRating', 'MainCharacterOrTeam', 'Review', 'GTIN')), None)
        if following is None:
            root.append(pages)
        else:
            following.addprevious(pages)
    existing = {}
    for page in pages.findall(prefix + 'Page'):
        try:
            index = int(page.get('Image', ''))
        except ValueError:
            continue
        if index in existing:
            raise ValueError('原 ComicInfo.xml 中有重复页号，请校对后再导出标记版')
        existing[index] = page
    anchor = None
    for index in reversed(range(count)):
        page = existing.get(index)
        if page is None:
            page = etree.Element(prefix + 'Page', Image=str(index))
            if anchor is None:
                pages.append(page)
            else:
                anchor.addprevious(page)
        if index in spreads and not page.get('DoublePage', '').strip():
            page.set('DoublePage', 'true')
        anchor = page
    xml = etree.tostring(root, encoding='UTF-8', xml_declaration=True)
    if len(xml) > 2 << 20:
        raise ValueError('添加逐页标记后 ComicInfo.xml 超出导入上限')
    return xml


def write_spread_cbz(original, out, info, directory=None):
    """Create a portable edition, keeping the publisher's image bytes, names and other metadata."""
    from lxml import etree

    with ZipFile(original) as src:
        _, catalog, marks, _, meta = _archive_catalog(src)
        saved = {c['id']: c.get('double_pages', []) for c in info.get('chapters', [])}
        images = sorted((p for _, _, pages in catalog for p in pages), key=_page_order)
        global_index = {entry: i for i, entry in enumerate(images)}
        spreads = set()
        for chapter_id, _, entries in catalog:
            indices = (saved[chapter_id] if chapter_id in saved and info.get('spread_version') == 1
                       else _archived_spreads(src, entries, marks))
            spreads.update(global_index[entries[i]] for i in indices if type(i) is int and 0 <= i < len(entries))
        root = _metadata_xml(src, meta) if meta else etree.Element('ComicInfo')
        if root.getroottree().docinfo.doctype:
            raise ValueError('标记版导出暂不支持带 DTD 的 ComicInfo.xml')
        if meta is None and info.get('title'):
            etree.SubElement(root, 'Title').text = info['title']
        xml = _marked_xml(root, len(images), spreads)
        names, replacements, removed = {}, {}, set()
        if directory is not None:
            from .half_spreads import portable_leaves
            # _marked_xml populated the source page indices on this root.
            names, replacements, removed = portable_leaves(images, catalog, directory, root)
            if removed:
                xml = etree.tostring(root, encoding='UTF-8', xml_declaration=True)
        members = [e for e in src.infolist() if e not in removed]
        if (len(members) + (meta is None) > 20000
                or sum(replacements[e].stat().st_size if e in replacements else e.file_size
                       for e in members if e is not meta) + len(xml) > MAX_ARCHIVE):
            raise ValueError('添加跨页标记后超出漫画包导入上限')
        with ZipFile(out, 'w') as dest:
            dest.comment = src.comment
            for entry in members:
                if entry.flag_bits & 1:
                    raise ValueError('无法复制 CBZ 中已加密的项目')
                if entry is meta:
                    dest.writestr(copy(entry), xml)
                else:
                    source = replacements[entry].open('rb') if entry in replacements else src.open(entry)
                    with source as reader, dest.open(copy(names.get(entry, entry)), 'w') as writer:
                        shutil.copyfileobj(reader, writer, 256 * 1024)
            if meta is None:
                dest.writestr('ComicInfo.xml', xml)


@contextmanager
def prepare_archive(downloads, filename, stream):
    name = Path(filename.replace('\\', '/')).name
    if Path(name).suffix.casefold() != '.cbz':
        raise ValueError('请选择 CBZ 漫画文件')
    downloads = Path(downloads)
    downloads.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix='.cbz-', dir=downloads.parent) as temp:
        stage = Path(temp) / 'book'
        stage.mkdir()
        original = stage / 'original.cbz'
        digest = hashlib.sha256()
        with original.open('wb') as output:
            while chunk := stream.read(256 * 1024):
                if output.tell() + len(chunk) > MAX_ARCHIVE:
                    raise ValueError('CBZ 文件过大')
                output.write(chunk)
                digest.update(chunk)
        try:
            info = _unpack(original, stage, Path(name).stem)
        except (BadZipFile, NotImplementedError) as exc:
            raise ValueError('CBZ 压缩包损坏或压缩方式暂未支持') from exc
        identity = digest.hexdigest()
        info.update(source=SOURCE, comic_id=identity, filename=name)
        (stage / '_info.json').write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
        yield stage, downloads / SOURCE / identity, info


def publish_archive(stage, destination):
    """Only publish after every page is decoded. Reimport can restore deleted chapters."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        stage.rename(destination)
        return
    for entry in stage.iterdir():
        target = destination / entry.name
        if entry.is_dir():
            if not target.exists():
                entry.rename(target)
                continue
            for page in entry.iterdir():
                os.replace(page, target / page.name)
        else:
            os.replace(entry, target)
