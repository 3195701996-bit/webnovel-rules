"""EPUB 3 packaging for locally cached novel chapters."""

from datetime import datetime, timezone
from html import escape
import re
import uuid
from zipfile import ZIP_STORED

from .epub_assets import MEDIA_TYPES


_INVALID_XML = re.compile(r'[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')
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


def _page(title, body, language, vertical):
    style = '<link rel="stylesheet" type="text/css" href="vertical.css"/>' if vertical else ''
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            f'lang="{language}" xml:lang="{language}" '
            'xmlns:epub="http://www.idpf.org/2007/ops"><head>'
            f'<title>{_xml(title)}</title>{style}</head><body>{body}</body></html>')


class EpubWriter:
    """Write each chapter immediately and keep only its navigation entry in memory."""

    def __init__(self, archive, language='', page_direction='', vertical=False):
        self.vertical = vertical
        self.language = language if re.fullmatch(r'[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*', language) else 'und'
        self.page_direction = page_direction if page_direction in ('rtl', 'ltr') else ''
        if vertical:
            self.page_direction = 'rtl'
        self.archive = archive
        self.archive.writestr('mimetype', 'application/epub+zip', compress_type=ZIP_STORED)
        self.archive.writestr('META-INF/container.xml', _CONTAINER)
        if vertical:
            self.archive.writestr('EPUB/vertical.css', _VERTICAL_CSS)
        self.chapters = []
        self.images = {}

    def image(self, filename, data):
        self.archive.writestr('EPUB/assets/' + filename, data, compress_type=ZIP_STORED)
        self.images[filename] = MEDIA_TYPES[filename.rsplit('.', 1)[1]]

    def chapter(self, heading, text, images):
        cid = f'chapter-{len(self.chapters) + 1}'
        self.chapters.append((cid, heading))
        parts = []
        for line in text.splitlines():
            picture = images.get(line.strip())
            if picture:
                alt = '' if picture.get('decorative') else picture.get('alt') or '插图'
                parts.append(f'<p><img src="assets/{picture["file"]}" alt="{_xml(alt)}"/></p>')
            elif line.strip():
                parts.append(f'<p>{_visible_text(line, self.vertical)}</p>')
        paragraphs = ''.join(parts)
        self.archive.writestr(f'EPUB/{cid}.xhtml', _page(heading, f'<h1>{_visible_text(heading, self.vertical)}</h1>{paragraphs}', self.language, self.vertical))

    def finish(self, book_key, title, author, cover_file):
        toc = ''.join(f'<li><a href="{cid}.xhtml">{_visible_text(heading, self.vertical)}</a></li>'
                      for cid, heading in self.chapters)
        self.archive.writestr('EPUB/nav.xhtml',
                              _page('目录', f'<nav epub:type="toc"><h1>目录</h1><ol>{toc}</ol></nav>', self.language, self.vertical))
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
        modified = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        creator = f'<dc:creator>{_xml(author)}</dc:creator>' if author else ''
        self.archive.writestr('EPUB/package.opf', (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="book-id">urn:uuid:{identifier}</dc:identifier>'
            f'<dc:title>{_xml(title)}</dc:title><dc:language>{self.language}</dc:language>{creator}'
            f'<meta property="dcterms:modified">{modified}</meta></metadata>'
            '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
            f'{items}</manifest><spine{direction}>{spine}</spine></package>'))
