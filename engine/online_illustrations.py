"""Keep positively identified illustrations in reading order, using the book's local asset format."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

from .app_utils import atomic_write, atomic_write_text, cache_key_of, file_fingerprint, text_write_lock
from .txt_catalog import catalog_change
from .epub_assets import asset_path, raster_info
from . import novel_cover

IMAGE_FIELDS = ('images', 'unavailable_images', 'illustration_sources')
_SKIP = re.compile(r'广告|廣告|広告|推广|推廣|图标|圖標|二维码|二維碼|アイコン|adsbygoogle|(?:^|[\W_])(ad(?:s|vert(?:isement)?)?|banner|icon|logo|emoji|gaiji|avatar|tracking|pixel|promo|share)(?:[\W_]|$)', re.I)
_ART = {'illustration', 'illust', 'figure', 'sashie', '挿絵', '插图', '插圖'}


class IllustratedText(str):
    """A normal reader-visible string with the source references for its image lines."""
    def __new__(cls, text, pictures):
        instance = super().__new__(cls, text)
        instance.pictures = pictures
        return instance


class ChapterPictures:
    def __init__(self):
        self.tokens = {}
        self.prefix = 'WNFIG' + uuid4().hex

    def token(self, node, page):
        """Collect only semantic illustrations. The source's content rule must also retain the marker."""
        if not page or node.get('role') in ('presentation', 'none'):
            return ''
        src = node.get('data-src') or node.get('data-original') or node.get('src') or ''
        try:
            url = urljoin(page, src.strip())
            parts = urlsplit(url)
            if not src or len(url) > 4096 or parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
                return ''
        except ValueError:
            return ''
        alt = ' '.join((node.get('alt') or '').split())[:240]
        if parts.path.lower().endswith(('.ico', '.svg')) or _SKIP.search(parts.path) or _SKIP.search(alt):
            return ''
        identified = False
        for parent in (node, *node.iterancestors()):
            labels = (parent.get('class', '') + ' ' + parent.get('id', '')).lower()
            if (parent.tag in ('nav', 'aside', 'header', 'footer', 'button') or 'hidden' in parent.attrib
                    or parent.get('aria-hidden') == 'true' or _SKIP.search(labels)):
                return ''
            if parent.tag == 'figure' or _ART.intersection(re.split(r'[\s_-]+', labels)):
                identified = True
        if not identified and not alt.startswith(('插图', '插圖', '挿絵')):
            return ''
        for dimension in ('width', 'height'):
            value = node.get(dimension, '').removesuffix('px')
            if re.fullmatch(r'[0-9]{1,6}', value) and int(value) < 32:
                return ''
        key = self.prefix + str(len(self.tokens)) + 'END'
        self.tokens[key] = dict(url=url, alt=alt)
        return key

    def mark(self, doc, page):
        if not hasattr(doc, 'iter'):
            return
        for node in doc.iter('img'):
            key = self.token(node, page)
            if key:
                node.tag = 'span'
                node.text = '\n' + key + '\n'

    def finish(self, text):
        if not self.tokens:
            return text
        reserved = set(line.strip() for line in text.splitlines())
        pictures = {}
        serial = 0

        def label(match):
            nonlocal serial
            picture = self.tokens[match.group()]
            while True:
                serial += 1
                desc = '：' + picture['alt'] if picture['alt'] else ''
                marker = f'〔插图 {serial}{desc}〕'
                if marker not in reserved:
                    break
            pictures[marker] = picture
            left = '\n' if match.start() and text[match.start() - 1] != '\n' else ''
            right = '\n' if match.end() < len(text) and text[match.end()] != '\n' else ''
            return left + marker + right

        body = re.sub(self.prefix + r'\d+END', label, text).strip()
        return IllustratedText(body, pictures) if pictures else text


def _store(directory, data):
    name, width, height = raster_info(data, '正文插图')
    if min(width, height) < 32:
        raise ValueError('图片尺寸过小')
    path = asset_path(directory, name)
    path.parent.mkdir(exist_ok=True)
    if path.is_symlink():
        raise ValueError('本地插图路径异常')
    if not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
        temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with temp:
                temp.write(data)
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    return dict(file=name, width=width, height=height)


def collect_assets(directory, body, previous=None, *, missing_only=False):
    pictures = getattr(body, 'pictures', {})
    if not pictures:
        return {}
    previous = previous or {}
    images, missing, fetched = {}, [], {}
    verified = {}
    deadline = time.monotonic() + 20
    remaining = 32 << 20
    for marker, picture in pictures.items():
        url = picture['url']
        old = (previous.get('images') or {}).get(marker)
        if (previous.get('illustration_sources') or {}).get(marker) != picture:
            old = None
        if old:
            filename = old['file']
            if filename not in verified:
                path = asset_path(directory, filename)
                verified[filename] = False
                if path.is_file() and path.stat().st_size <= novel_cover.MAX_BYTES:
                    with path.open('rb') as stream:
                        verified[filename] = hashlib.file_digest(stream, 'sha256').hexdigest() == filename.split('.')[0]
            if not verified[filename]:
                old = None
        if missing_only and old:
            images[marker] = old
            continue
        if url not in fetched and len(fetched) < 32 and remaining > 0 and time.monotonic() < deadline:
            try:
                data = novel_cover.fetch_public_image(url, deadline=deadline, max_bytes=remaining)
                remaining -= len(data)
                fetched[url] = _store(directory, data)
            except (ValueError, OSError):
                fetched[url] = None
        asset = fetched.get(url)
        if asset:
            images[marker] = dict(asset, alt=picture['alt'])
        elif old:
            images[marker] = old
        else:
            missing.append(marker)
    return dict(images=images, unavailable_images=missing, illustration_sources=pictures)


class EditionChanged(ValueError):
    pass


def _insert_markers(original, fresh, title):
    """Anchor inserts to characters in the old cache; keep its other text and line endings."""
    from .novel_locations import is_chapter_heading
    start = 0
    if is_chapter_heading(original.splitlines()[0], title):
        start = len(original.splitlines(keepends=True)[0])
    local = original[start:]
    marks = []
    plain = []
    offset = 0
    for line in fresh.splitlines():
        if line.strip() in fresh.pictures:
            marks.append((offset, line.strip()))
        else:
            stripped = ''.join(line.split())
            offset += len(stripped)
            plain.append(stripped)
    if ''.join(local.split()) != ''.join(plain):
        raise EditionChanged('来源正文与本地版本不同，已保留本地正文')
    index = count = 0
    pieces = [original[:start]]
    for offset, marker in marks:
        begin = index
        while count < offset:
            count += not local[index].isspace()
            index += 1
        pieces.extend((local[begin:index], '\n', marker, '\n'))
    return ''.join(pieces) + local[index:]


def repair(directory, index, expected_url, load_source):
    from .crawler import SourceCrawler

    directory = Path(directory)
    catalog = directory / '_state.json'
    if directory.is_symlink() or catalog.is_symlink():
        raise ValueError('本地目录异常')
    stamp = file_fingerprint(catalog.stat())
    state = json.loads(catalog.read_bytes())
    chapters = state['chapters']
    if state.get('local_import') or not 1 <= index <= len(chapters):
        raise ValueError('请选择在线作品中已下载的章节')
    chapter = chapters[index - 1]
    url = chapter['url']
    if url != expected_url or sum(cache_key_of(c['url']) == cache_key_of(url) for c in chapters) != 1:
        raise EditionChanged('目录已更改或章节地址不唯一，请重新打开目录')
    cache = directory / (cache_key_of(url) + '.cache')
    if cache.is_symlink() or not cache.is_file():
        raise ValueError('请先下载本章正文')
    before = cache.read_bytes()
    original = before.decode('utf-8')
    if not original.strip():
        raise ValueError('请先下载本章正文')
    body = original
    lines = set(original.splitlines())
    if chapter.get('illustration_sources') and all(k in lines for k in chapter['illustration_sources']):
        candidates = chapter['illustration_sources']
        fresh = IllustratedText(original, candidates)
    else:
        src = load_source(state['book'].get('source_uid') or directory.name.rpartition('_')[0])
        if not src:
            raise ValueError('本书原书源不可用')
        fresh = SourceCrawler(src).get_content(url, timeout=10, deadline=15)
        if not fresh.strip():
            raise ValueError('暂时无法读取书源正文')
        if not isinstance(fresh, IllustratedText):
            return dict(saved=0, missing=0)
        body = _insert_markers(original, fresh, chapter['name'])
    fields = collect_assets(directory, fresh, chapter, missing_only=True)
    with catalog_change(directory), text_write_lock(cache):
        if file_fingerprint(catalog.stat()) != stamp or cache.read_bytes() != before:
            raise EditionChanged('本地版本已变化，请重新打开作品')
        if fields and (body != original or any(chapter.get(k) != v for k, v in fields.items())):
            prior = chapter.copy()
            chapter.update(fields)
            # A mapped marker only affects rendering once it occurs in the cached text.
            atomic_write(str(catalog), state)
            if body != original:
                try:
                    atomic_write_text(str(cache), body, newline='')
                except OSError:
                    # On retry, a cache without markers must be eligible for rediscovery.
                    chapters[index - 1] = prior
                    atomic_write(str(catalog), state)
                    raise
    return dict(saved=len(fields.get('images', {})), missing=len(fields.get('unavailable_images', [])))
