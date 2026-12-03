"""EPUB 3 packaging for locally cached novel chapters."""

import re
import uuid
from datetime import datetime, timezone
from html import escape
from io import TextIOWrapper
from zipfile import ZIP_STORED, ZipInfo

from .epub_assets import MEDIA_TYPES

_INVALID_XML = re.compile(r'[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')
# Same boundaries as str.splitlines(), without allocating every line of a long article.
_LINE = re.compile(r'[^\r\n\v\f\x1c-\x1e\x85\u2028\u2029]+')
# Keep identifiers and longer numbers intact. Short ASCII numbers in Japanese
# prose are read horizontally within a single character cell (tate-chu-yoko).
_SHORT_NUMBER = re.compile(r'(?<![0-9A-Za-z０-９])([0-9]{1,2})(?![0-9A-Za-z０-９])')
_VERTICAL_CSS = """html {
    -epub-writing-mode: vertical-rl;
    writing-mode: vertical-rl;
}
.tcy {
    -webkit-text-combine: horizontal;
    text-combine-upright: all;
}
img {
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
}
"""
_CONTAINER = ('<?xml version="1.0" encoding="utf-8"?>'
              '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
              '<rootfiles><rootfile full-path="EPUB/package.opf" '
              'media-type="application/oebps-package+xml"/></rootfiles></container>')


def _xml(value):
    return escape(_INVALID_XML.sub('\ufffd', value))


def _visible_text(value, vertical):
    if not vertical:
        return _xml(value)
    return ''.join(f'<span class="tcy">{piece}</span>' if index % 2 else _xml(piece)
                   for index, piece in enumerate(_SHORT_NUMBER.split(value)))


def _page_start(title, language, vertical):
    style = '<link rel="stylesheet" type="text/css" href="vertical.css"/>' if vertical else ''
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            f'lang="{language}" xml:lang="{language}" '
            'xmlns:epub="http://www.idpf.org/2007/ops"><head>'
            f'<title>{_xml(title)}</title>{style}</head><body>')


def _page(title, body, language, vertical):
    return _page_start(title, language, vertical) + body + '</body></html>'


def _chapter_markup(heading, text, images, language, vertical, byline, original_url):
    yield _page_start(heading, language, vertical)
    yield f'<h1>{_visible_text(heading, vertical)}</h1>'
    if byline:
        yield f'<p>{_xml(byline)}</p>'
    for match in _LINE.finditer(text):
        line = match.group()
        stripped = line.strip()
        picture = images.get(stripped)
        if picture:
            alt = '' if picture.get('decorative') else picture.get('alt') or '插图'
            yield f'<p><img src="assets/{picture["file"]}" alt="{_xml(alt)}"/></p>'
        elif stripped:
            yield f'<p>{_visible_text(line, vertical)}</p>'
    if original_url:
        yield f'<p><a href="{_xml(original_url)}">打开原文</a></p>'
    yield '</body></html>'


class EpubWriter:
    """Write each chapter immediately and keep only its navigation entry in memory."""

    def __init__(self, archive, language='', page_direction='', vertical=False, *, reproducible=False, describe_accessibility=True):
        self.describe_accessibility = describe_accessibility
        self.reproducible = reproducible
        self.vertical = vertical
        self.language = language if re.fullmatch(r'[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*', language) else 'und'
        self.page_direction = page_direction if page_direction in ('rtl', 'ltr') else ''
        if vertical:
            self.page_direction = 'rtl'
        self.archive = archive
        self._write('mimetype', 'application/epub+zip', compress_type=ZIP_STORED)
        self._write('META-INF/container.xml', _CONTAINER)
        if vertical:
            self._write('EPUB/vertical.css', _VERTICAL_CSS)
        self.chapters = []
        self.images = {}

    def _entry(self, path):
        if not self.reproducible:
            return path
        entry = ZipInfo(path)  # Fixed ZIP epoch for content-addressed personal imports.
        entry.create_system = 3
        entry.compress_type = self.archive.compression
        return entry

    def _write(self, path, data, **options):
        self.archive.writestr(self._entry(path), data, **options)

    def image(self, filename, data):
        self._write('EPUB/assets/' + filename, data, compress_type=ZIP_STORED)
        self.images[filename] = MEDIA_TYPES[filename.rsplit('.', 1)[1]]

    def chapter(self, heading, text, images, *, cid=None, byline='', original_url=''):
        cid = cid or f'chapter-{len(self.chapters) + 1}'
        self.chapters.append((cid, heading))
        path = f'EPUB/{cid}.xhtml'
        parts = _chapter_markup(heading, text, images, self.language, self.vertical, byline, original_url)
        # A single ZIP write is cheaper for ordinary chapters. Stream large bulletins
        # to avoid keeping both the expanded paragraph list and its joined XHTML in RAM.
        if len(text) <= 65536:
            self._write(path, ''.join(parts))
        else:
            with self.archive.open(self._entry(path), 'w') as member, TextIOWrapper(member, encoding='utf-8', newline='') as page:
                page.writelines(parts)

    def appendix(self, title, body):
        self.chapters.append(('revisions', title))
        self._write('EPUB/revisions.xhtml',
                              _page(title, '<h1>' + _xml(title) + '</h1>' + body, self.language, self.vertical))

    def finish(self, book_key, title, author, cover_file, *, sections=()):
        entries = [f'<li><a href="{cid}.xhtml">{_visible_text(heading, self.vertical)}</a></li>'
                   for cid, heading in self.chapters]
        if sections:
            offset = 0
            groups = []
            for name, count in sections:
                if count <= 0:
                    raise ValueError('目录分组缺少章节')
                links = ''.join(entries[offset:offset + count])
                groups.append(f'<li><span>{_xml(name)}</span><ol>{links}</ol></li>')
                offset += count
            if offset != len(entries):
                raise ValueError('目录分组与章节数量不一致')
            toc = ''.join(groups)
        else:
            toc = ''.join(entries)
        toc_role = ' role="doc-toc"' if self.describe_accessibility else ''
        self._write('EPUB/nav.xhtml', _page('目录',
                    f'<nav epub:type="toc"{toc_role}><h1>目录</h1><ol>{toc}</ol></nav>', self.language, self.vertical))
        items = ''.join(f'<item id="{cid}" href="{cid}.xhtml" media-type="application/xhtml+xml"/>'
                        for cid, _ in self.chapters)
        if self.vertical:
            items += '<item id="vertical-css" href="vertical.css" media-type="text/css"/>'
        for i, (filename, mime) in enumerate(self.images.items()):
            prop = ' properties="cover-image"' if filename == cover_file else ''
            items += f'<item id="img-{i}" href="assets/{filename}" media-type="{mime}"{prop}/>'
        spine = ''.join(f'<itemref idref="{cid}"/>' for cid, _ in self.chapters)
        direction = f' page-progression-direction="{self.page_direction}"' if self.page_direction else ''
        identifier = uuid.uuid5(uuid.NAMESPACE_URL, 'urn:webnovel-rules:book:' + book_key)
        modified = ('1980-01-01T00:00:00Z' if self.reproducible else
                    datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
        creator = f'<dc:creator>{_xml(author)}</dc:creator>' if author else ''
        package_lang = f' xml:lang="{self.language}"' if self.describe_accessibility else ''
        access = ''
        if self.describe_accessibility:
            modes = ['textual', 'visual'] if self.images else ['textual']
            summary = ('本书含文字与图片，可从目录进入各章。插图说明是否完整，需结合原图核对。'
                       if self.images else '正文由文字组成，可从目录进入各章。')
            access = (''.join(f'<meta property="schema:accessMode">{mode}</meta>' for mode in modes)
                      + f'<meta property="schema:accessModeSufficient">{",".join(modes)}</meta>'
                      + '<meta property="schema:accessibilityFeature">tableOfContents</meta>'
                      + '<meta property="schema:accessibilityHazard">unknown</meta>'
                      + f'<meta property="schema:accessibilitySummary" xml:lang="zh">{summary}</meta>')
        self._write('EPUB/package.opf', (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id"{package_lang}>'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="book-id">urn:uuid:{identifier}</dc:identifier>'
            f'<dc:title>{_xml(title)}</dc:title><dc:language>{self.language}</dc:language>{creator}'
            f'<meta property="dcterms:modified">{modified}</meta>{access}</metadata>'
            '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
            f'{items}</manifest><spine{direction}>{spine}</spine></package>'))
