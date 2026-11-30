"""Import an image archive into the same offline chapter layout as a downloaded comic."""
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import defaultdict
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile


SOURCE = 'local_cbz'
PAGE_TYPES = {'.jpg', '.jpeg', '.png', '.gif', '.webp'}
IMAGE_FORMATS = {'JPEG': '.jpg', 'PNG': '.png', 'GIF': '.gif', 'WEBP': '.webp'}
MAX_ARCHIVE = 1 << 30
MAX_PAGE = 48 << 20


def _natural(name):
    # Compare digit runs by magnitude, keeping ZIP insertion order irrelevant.
    def part(token):
        if token.isascii() and token.isdigit():
            value = token.lstrip('0') or '0'
            return 1, len(value), value
        return 0, token.casefold()
    return tuple(part(t) for t in re.split(r'([0-9]+)', name)), name


def _metadata(archive, metadata):
    from lxml import etree

    if metadata is None:
        return {}, {}
    if metadata.file_size > 2 << 20:
        raise ValueError('ComicInfo.xml 过大')
    try:
        root = etree.fromstring(archive.read(metadata), etree.XMLParser(resolve_entities=False,
                                load_dtd=False, no_network=True))
    except etree.XMLSyntaxError as exc:
        raise ValueError('ComicInfo.xml 无法解析') from exc
    if etree.QName(root).localname != 'ComicInfo':
        raise ValueError('ComicInfo.xml 缺少 ComicInfo 根节点')
    fields = {k: (root.findtext('{*}' + k) or '').strip()
              for k in ('Title', 'Series', 'Number', 'Writer', 'Summary', 'Manga', 'Genre', 'Tags')}
    pages = {}
    for page in root.findall('./{*}Pages/{*}Page'):
        try:
            index = int(page.get('Image', ''))
        except ValueError:
            continue
        pages[index] = {'cover': page.get('Type', '').casefold() == 'frontcover',
                        'spread': page.get('DoublePage', '').casefold() in ('true', '1'),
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
    from PIL import Image

    if entry.file_size > MAX_PAGE:
        raise ValueError(f'单页文件过大：{entry.filename}')
    data = archive.read(entry)
    try:
        with Image.open(BytesIO(data), formats=tuple(IMAGE_FORMATS)) as image:
            if image.width * image.height > 32_000_000:
                raise ValueError(f'单页分辨率过大：{entry.filename}')
            ext = IMAGE_FORMATS[image.format]
            image.verify()
        with Image.open(BytesIO(data)) as image:
            image.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f'无法读取漫画页：{entry.filename}') from exc
    destination = directory / f'{index:04d}{ext}'
    destination.write_bytes(data)
    return destination


def _archive_catalog(archive):
    members = archive.infolist()
    if len(members) > 20000 or sum(i.file_size for i in members) > MAX_ARCHIVE:
        raise ValueError('CBZ 展开体积或条目数量超过限制')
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
    fields, descriptions = _metadata(archive, meta)
    ordered_paths = sorted((e for entries in grouped.values() for e in entries),
                           key=lambda e: _natural(e.filename.replace("\\", "/")))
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
    return fields, chapters, page_marks, volumes + episodes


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
        fields, catalog, page_marks, bookmarks = _archive_catalog(archive)
        title = fields.get('Title') or ' '.join(filter(None, (fields.get('Series'), fields.get('Number')))) or name
        chapters = []
        first = cover = None
        for chapter_id, label, pages in catalog:
            directory = stage / chapter_id
            directory.mkdir()
            double_pages = []
            for index, entry in enumerate(pages):
                page = _write_page(archive, entry, directory, index)
                first = first or page
                marks = page_marks.get(entry, {})
                if marks.get('cover') and cover is None:
                    cover = page
                if marks.get('spread'):
                    double_pages.append(index)
            chapters.append({'id': chapter_id, 'name': label,
                             'download_page_count': len(pages), 'double_pages': double_pages})
        cover = cover or first
        cover_path = stage / ('cover' + cover.suffix)
        try:
            os.link(cover, cover_path)
        except OSError:
            shutil.copyfile(cover, cover_path)
        return {'title': title, 'author': fields.get('Writer', ''), 'intro': fields.get('Summary', ''),
                'tags': list(dict.fromkeys(t.strip() for name in ('Genre', 'Tags')
                                           for t in fields.get(name, '').split(',') if t.strip())),
                'page_direction': 'rtl' if fields.get('Manga') == 'YesAndRightToLeft' else 'ltr',
                'chapters': chapters, 'embedded_bookmarks': bookmarks}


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
