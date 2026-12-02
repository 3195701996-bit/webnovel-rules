"""Build a portable, ordered EPUB from books already in this library."""
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

from lxml import etree, html

from . import epub_import as source
from . import publisher_layout as layout
from .app_utils import cache_key_of, text_write_lock
from .epub_assets import MEDIA_TYPES
from .epub_export import _chapter_markup, _CONTAINER, _page, _xml
from .reader_export import _asset_bytes

_OPS = 'http://www.idpf.org/2007/ops'


class Anthology:
    def __init__(self, archive):
        self.archive = archive
        self.manifest = etree.Element('manifest')
        self.spine = etree.Element('spine')
        self.toc = etree.Element('ol')
        self.images = set()
        archive.writestr('mimetype', 'application/epub+zip', compress_type=ZIP_STORED)
        archive.writestr('META-INF/container.xml', _CONTAINER)

    def image(self, directory, name):
        if name not in self.images:
            data = _asset_bytes(directory, name, '合订本')
            href = 'assets/' + name
            self.archive.writestr('EPUB/' + href, data, compress_type=ZIP_STORED)
            etree.SubElement(self.manifest, 'item', id='img-' + name.split('.')[0], href=href,
                             attrib={'media-type': MEDIA_TYPES[name.rsplit('.', 1)[1]]})
            self.images.add(name)
        return 'assets/' + name

    def document(self, cid, markup, linear=True):
        href = cid + '.xhtml'
        self.archive.writestr('EPUB/' + href, markup)
        etree.SubElement(self.manifest, 'item', id=cid, href=href, attrib={'media-type': 'application/xhtml+xml'})
        etree.SubElement(self.spine, 'itemref', idref=cid, attrib={} if linear else {'linear': 'no'})

    def finish(self, title):
        nav = '<nav epub:type="toc"><h1>目录</h1>' + etree.tostring(self.toc, encoding='unicode') + '</nav>'
        self.archive.writestr('EPUB/nav.xhtml', _page('目录', nav, 'zh', False))
        etree.SubElement(self.manifest, 'item', id='nav', href='nav.xhtml',
                         attrib={'media-type': 'application/xhtml+xml', 'properties': 'nav'})
        package = etree.Element('package', xmlns='http://www.idpf.org/2007/opf', version='3.0',
                                attrib={'unique-identifier': 'book-id'})
        dc = 'http://purl.org/dc/elements/1.1/'
        meta = etree.SubElement(package, 'metadata', nsmap={'dc': dc})
        etree.SubElement(meta, '{%s}identifier' % dc, id='book-id').text = 'urn:uuid:' + str(uuid4())
        etree.SubElement(meta, '{%s}title' % dc).text = title
        etree.SubElement(meta, '{%s}language' % dc).text = 'und'
        etree.SubElement(meta, 'meta', property='dcterms:modified').text = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        package.extend([self.manifest, self.spine])
        self.archive.writestr('EPUB/package.opf', etree.tostring(package, encoding='utf-8', xml_declaration=True))


def _link(toc, label, href):
    item = etree.SubElement(toc, 'li')
    etree.SubElement(item, 'a', href=href).text = label
    return item


def _cached(book, directory, state, prefix, toc):
    language = state['book'].get('language') or 'und'
    for index, chapter in enumerate(state['chapters'], 1):
        url, title = chapter['url'], chapter['name']
        path = directory / (cache_key_of(url) + '.cache')
        if path.is_symlink():
            raise ValueError('章节缓存路径异常')
        try:
            with text_write_lock(path):
                body = path.read_text(encoding='utf-8').strip()
        except FileNotFoundError:
            continue
        if not body:
            continue
        lines = body.splitlines()
        if lines and lines[0] == title:
            lines.pop(0)
        markers = set(line.strip() for line in lines)
        images = {k: v for k, v in (chapter.get('images') or {}).items() if k in markers}
        for picture in images.values():
            book.image(directory, picture['file'])
        cid = f'{prefix}-{index}'
        parts = _chapter_markup(title, '\n'.join(lines), images, _xml(language), False, '', '')
        book.document(cid, ''.join(parts))
        _link(toc, title, cid + '.xhtml')


def _original_toc(archive, manifest, spine, add, toc):
    nav = next((entry for entry in manifest.values() if 'nav' in entry[2].split()), None)
    if nav:
        member = nav[0]
        root = source._xml(archive, member, html=True)
        lists = [node for node in root.xpath('//*[local-name()="nav"]')
                 if 'toc' in node.get('{%s}type' % _OPS, '').split() or node.get('role') == 'doc-toc']
        parents = lists[0].findall('{*}ol') if lists else []
    else:
        ncx = manifest.get(spine.get('toc')) or next((v for v in manifest.values() if v[1] == 'application/x-dtbncx+xml'), None)
        if not ncx:
            return
        member = ncx[0]
        parents = source._xml(archive, member).xpath('//*[local-name()="navMap"]')

    def copy(parent, output):
        for node in parent:
            tag = source._name(node)
            if tag not in ('li', 'navpoint'):
                continue
            label = next((c for c in node if source._name(c) in ('a', 'span', 'navlabel')), None)
            if label is None:
                continue
            target = node.find('{*}content') if tag == 'navpoint' else label
            ref = (target.get('href') or target.get('src')) if target is not None else None
            href = add(*source._link(member, ref)) if ref else None
            item = etree.SubElement(output, 'li')
            link = etree.SubElement(item, 'a', href=href) if href else etree.SubElement(item, 'span')
            link.text = source._label(label)
            nested = etree.Element('ol')
            if tag == 'navpoint':
                copy(node, nested)
            else:
                for group in node.findall('{*}ol'):
                    copy(group, nested)
            if len(nested):
                item.append(nested)
            elif not href:
                output.remove(item)
    for parent in parents:
        copy(parent, toc)


def _publication(book, directory, state, prefix, toc):
    # Render verified, static publisher markup into scratch storage. Even images
    # referenced only from a note must never create files inside the source book.
    with layout.open_publication(directory, state) as (archive, digest, types, docs, mapping), TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        _, package, manifest = source._package(archive)
        spine = package.find('{*}spine')
        by_member = {path: doc for doc, path in docs.items()}
        ids, todo, linear, labels = {}, deque(), set(), {}
        required, anchors = set(), set()

        def enqueue(member, fragment='', *, hashed=False):
            if member not in by_member:
                raise ValueError('目录或章内链接引用了缺失的文档')
            if member not in ids:
                ids[member] = f'{prefix}-{len(ids) + 1}'
                todo.append(member)
            anchor = fragment if hashed else layout.anchor_id(fragment)
            if anchor:
                required.add((member, anchor))
            return ids[member] + '.xhtml' + ('#' + anchor if anchor else '')

        for ref in spine.findall('{*}itemref'):
            entry = manifest.get(ref.get('idref'))
            if not entry:
                raise ValueError('原书目录引用的正文缺失')
            enqueue(entry[0])
            if ref.get('linear') != 'no':
                linear.add(entry[0])
        _original_toc(archive, manifest, spine, enqueue, toc)
        if not len(toc):
            for i, chapter in enumerate(state['chapters']):
                rows = mapping.through(archive, index=i)
                if i >= len(rows):
                    raise ValueError('原书章节与目录不一致')
                member, anchor, label = rows[i]
                _link(toc, label, enqueue(member, anchor, hashed=True))
                labels.setdefault(member, label)
        while todo:
            member = todo.popleft()
            markup, css, found, _ = layout._render(archive, member, digest, types, docs, mapping.encrypted, scratch)
            anchors.update((member, anchor) for anchor in found)
            tree = html.fragment_fromstring(markup)
            for el in tree.iter():
                if el.tag == 'a' and 'data-document' in el.attrib:
                    target = docs[el.attrib.pop('data-document')]
                    el.set('href', enqueue(target, el.attrib.pop('data-anchor'), hashed=True))
                    el.attrib.pop('data-kind', None)
                if el.get('role') in ('doc-noteref', 'doc-footnote', 'doc-endnote', 'doc-backlink'):
                    # A separate notes page also has to work in readers that follow
                    # the link normally and hide inline footnote asides by default.
                    if member not in linear and el.tag == 'aside':
                        el.tag = 'div'
                    el.set('{%s}type' % _OPS, el.get('role')[4:])
                    if el.get('role') == 'doc-noteref' and not el.get('href'):
                        raise ValueError('原书脚注缺少可离线打开的目标')
                if el.tag == 'img':
                    if not el.get('src'):
                        raise ValueError('原书插图缺失或无法离线读取')
                    el.set('src', book.image(scratch, el.get('src').rsplit('/', 1)[-1]))
            body = etree.tostring(tree, encoding='unicode', method='xml')
            page = _page(labels.get(member) or state['book']['name'], body, 'und', False)
            if css:
                page = page.replace('</head>', '<style>' + _xml(css) + '</style></head>', 1)
            book.document(ids[member], page, member in linear)
        if required - anchors:
            raise ValueError('原书有缺失或重名的章内锚点，无法保留跳转')


def build_anthology(root, keys, title, load_book_state):
    output = TemporaryFile(mode='w+b')
    try:
        with ZipFile(output, 'w', compression=ZIP_DEFLATED) as archive:
            book = Anthology(archive)
            for number, key in enumerate(keys, 1):
                directory = Path(root) / key
                catalog = directory / '_state.json'
                if directory.is_symlink() or catalog.is_symlink():
                    raise ValueError('本地书库路径异常')
                state = load_book_state(str(catalog))
                if not state or not state.get('chapters'):
                    raise ValueError('所选小说已移除或没有本地目录')
                name = state['book'].get('name') or key
                group = etree.SubElement(book.toc, 'li')
                etree.SubElement(group, 'span').text = name
                toc = etree.SubElement(group, 'ol')
                export = _publication if (state.get('local_import') or {}).get('format') == 'epub' else _cached
                try:
                    export(book, directory, state, f'b{number}', toc)
                    if not len(toc):
                        raise ValueError('没有可收录的本地章节')
                except (ValueError, OSError) as exc:
                    raise ValueError(f'《{name}》：{exc}') from exc
            book.finish(title)
        output.seek(0)
        return output
    except BaseException:
        output.close()
        raise
