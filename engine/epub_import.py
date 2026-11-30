"""Read EPUB 2 and 3 from local archives into the native novel chapter cache."""

import base64
import binascii
import hashlib
import posixpath
import re
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

from lxml import etree

from .app_utils import cache_key_of
from .epub_assets import MEDIA_TYPES, raster_info


_BLOCKS = set('address article aside blockquote dd div dl dt figcaption figure footer h1 h2 h3 h4 h5 h6 '
              'header hr li main ol p pre section table td th tr ul'.split())


def _link(base, ref):
    parts = urlsplit(ref)
    if parts.scheme or parts.netloc:
        return None, ''
    path = unquote(parts.path)
    if path.startswith('/') or '\\' in path or '\x00' in path:
        raise ValueError('EPUB 资源路径无效')
    member = posixpath.normpath(posixpath.join(posixpath.dirname(base), path)) if path else base
    if member == '..' or member.startswith('../'):
        raise ValueError('EPUB 资源位于书包以外')
    return member, unquote(parts.fragment)


def _read(archive, member, limit):
    try:
        info = archive.getinfo(member)
    except KeyError:
        raise ValueError(f'EPUB 缺少资源：{member}') from None
    if info.file_size > limit:
        raise ValueError(f'EPUB 单个资源过大：{member}')
    if info.flag_bits & 1:
        raise ValueError('此 EPUB 的资源已经加密')
    return archive.read(info)


def _xml(archive, member, *, html=False):
    data = _read(archive, member, 16 << 20)
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError:
        if not html or b"<" not in data or b"\x00" in data:
            raise ValueError(f'EPUB 文档格式异常：{member}') from None
        root = etree.HTML(data, parser=etree.HTMLParser(no_network=True, encoding='utf-8'))
    if root is None:
        raise ValueError(f'EPUB 文档为空：{member}')
    if html and _name(root) not in {'html', 'svg'}:
        raise ValueError(f'EPUB 正文缺少页面结构：{member}')
    return root


def _encrypted_members(archive):
    if 'META-INF/encryption.xml' not in archive.namelist():
        return set()
    encryption = _xml(archive, 'META-INF/encryption.xml')
    return {_link('', ref)[0]
            for ref in encryption.xpath('//*[local-name()="CipherReference"]/@URI')}


def _name(node):
    return etree.QName(node).localname.lower() if isinstance(node.tag, str) else ''


def _label(node):
    return ' '.join(''.join(node.itertext()).split())


def _navigation(archive, manifest, spine):
    labels = {}
    nav = next((entry for entry in manifest.values() if 'nav' in entry[2].split()), None)
    if nav:
        path = nav[0]
        if not path:
            raise ValueError('EPUB 导航需要本地目录文件')
        root = _xml(archive, path, html=True)
        for part in root.xpath('//*[local-name()="nav"]'):
            kind = part.get('{http://www.idpf.org/2007/ops}type') or part.get('epub:type', '')
            if 'toc' in kind.split() or part.get('role') == 'doc-toc':
                for anchor in part.xpath('.//*[local-name()="a"][@href]'):
                    labels.setdefault(_link(path, anchor.get('href')), _label(anchor))
                break
    if not labels:
        ncx = manifest.get(spine.get('toc')) or next(
            (entry for entry in manifest.values() if entry[1] == 'application/x-dtbncx+xml'), None)
        if ncx:
            path = ncx[0]
            if not path:
                raise ValueError('EPUB 导航需要本地目录文件')
            for point in _xml(archive, path).xpath('//*[local-name()="navPoint"]'):
                refs = point.xpath('./*[local-name()="content"]/@src')
                names = point.xpath('./*[local-name()="navLabel"]')
                if refs and names:
                    labels.setdefault(_link(path, refs[0]), _label(names[0]))
    by_file = {}
    for (member, fragment), title in labels.items():
        if member and title:
            by_file.setdefault(member, {})[fragment] = title
    return by_file


def _image(archive, member, assets, cached):
    if member not in cached:
        data = _read(archive, member, 48 << 20)
        cached[member] = _store_image(data, member, assets)
    return cached[member]


def _store_image(data, label, assets, mime=None):
    filename, width, height = raster_info(data, label)
    if mime and MEDIA_TYPES[filename.rsplit('.', 1)[1]] != mime:
        raise ValueError('内嵌插图类型与文件内容不符')
    assets.mkdir(exist_ok=True)
    path = assets / filename
    if not path.exists():
        path.write_bytes(data)
    return {'file': filename, 'width': width, 'height': height}


def _inline_image(ref, assets, cached):
    header, comma, encoded = ref.partition(',')
    mime, _, encoding = header[5:].lower().partition(';')
    if not comma or mime not in MEDIA_TYPES.values() or encoding != 'base64':
        return None
    # The containing XHTML already has a 16 MiB uncompressed limit.
    try:
        data = base64.b64decode(''.join(encoded.split()), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('内嵌插图编码损坏') from exc
    key = (mime, hashlib.sha256(data).digest())
    if key not in cached:
        cached[key] = _store_image(data, '内嵌插图', assets, mime)
    return cached[key]


def _sections(root, labels, default, image_for):
    """Split at navigation anchors in document order, retaining text before the first anchor."""
    body = next(iter(root.xpath('//*[local-name()="body"]')), root)
    heading = next(iter(body.xpath('.//*[local-name()="h1" or local-name()="h2"]')), None)
    title = labels.get('') or (_label(heading) if heading is not None else '') or default
    sections, blocks, inline = [], [], []
    anchors = set()

    def flush():
        text = ' '.join(''.join(inline).split())
        if text:
            blocks.append(text)
        inline.clear()

    def visit(node):
        nonlocal title, blocks
        tag = _name(node)
        if not tag or tag in {'script', 'style', 'head', 'nav', 'noscript'} or node.get('hidden') is not None:
            return
        fragment = node.get('id') or node.get('name')
        if fragment and fragment in labels and fragment not in anchors:
            anchors.add(fragment)
            flush()
            if blocks:
                sections.append((title, blocks))
                blocks = []
            title = labels[fragment]
        if tag in _BLOCKS or tag == 'br':
            flush()
        if tag in ('img', 'image'):
            flush()
            ref = node.get('src') or node.get('href') or node.get('{http://www.w3.org/1999/xlink}href')
            if ref:
                alt = node.get('alt')
                picture = image_for(ref, ' '.join(alt.split()) if alt else '')
                if isinstance(picture, dict) and (alt == '' or node.get('role') in ('presentation', 'none')):
                    picture['decorative'] = True
                blocks.append(picture)
        else:
            if node.text:
                inline.append(node.text)
            for child in node:
                visit(child)
                if child.tail:
                    inline.append(child.tail)
        if tag in _BLOCKS:
            flush()

    visit(body)
    flush()
    if blocks:
        sections.append((title, blocks))
    return sections


def _package(archive):
    members = archive.infolist()
    if (len(members) > 20000 or sum(item.file_size for item in members) > 1 << 30
            or len({item.filename for item in members}) != len(members)):
        raise ValueError('EPUB 文件过大或存在重名资源')
    container = _xml(archive, 'META-INF/container.xml')
    paths = container.xpath('//*[local-name()="rootfile"]/@full-path')
    if not paths:
        raise ValueError('EPUB 缺少书籍描述文件')
    package, _ = _link('', paths[0])
    if not package:
        raise ValueError('EPUB 书籍描述文件路径无效')
    root = _xml(archive, package)
    meta = root.find('{*}metadata')
    spine = root.find('{*}spine')
    if meta is None or spine is None:
        raise ValueError('EPUB 缺少元数据或阅读顺序')
    manifest = {n.get('id'): (_link(package, n.get('href'))[0], n.get('media-type', ''),
                              n.get('properties', ''))
                for n in root.findall('./{*}manifest/{*}item') if n.get('id') and n.get('href')}
    return package, root, manifest


def _cover(archive, package, root, manifest, encrypted):
    # EPUB 3 identifies the asset by property. EPUB 2 commonly uses an idref.
    entry = next((v for v in manifest.values() if 'cover-image' in v[2].split()), None)
    if entry is None:
        legacy = next((m.get('content') for m in root.findall('./{*}metadata/{*}meta')
                       if m.get('name', '').casefold() == 'cover' and m.get('content')), None)
        if legacy:
            entry = manifest.get(legacy)
        else:
            refs = root.xpath('./*[local-name()="guide"]/*[local-name()="reference" and @type="cover"]/@href')
            if not refs:
                return '', b'', '原书未标注封面'
            cover_path, _ = _link(package, refs[0])
            entry = next((v for v in manifest.values() if v[0] == cover_path), None)
    if entry is None or not entry[0]:
        return '', b'', '原书封面缺少本地资源'
    member, mime, _ = entry
    if member in encrypted:
        return '', b'', '原书封面已加密'
    try:
        if mime in ('application/xhtml+xml', 'text/html'):
            document = _xml(archive, member, html=True)
            pictures = document.xpath('//*[local-name()="img"]/@src | //*[local-name()="image"]/@*[local-name()="href"]')
            if len(pictures) != 1:
                return '', b'', '封面页未标注唯一的封面图'
            member, _ = _link(member, pictures[0])
            image = next((v for v in manifest.values() if v[0] == member), None)
            if not member or not image:
                return '', b'', '封面页缺少本地图片'
            mime = image[1]
            if member in encrypted:
                return '', b'', '原书封面已加密'
        if mime not in MEDIA_TYPES.values():
            return '', b'', '原书封面格式暂未支持'
        data = _read(archive, member, 48 << 20)
        filename, _, _ = raster_info(data, member)
    except ValueError as exc:
        return '', b'', '封面未收录，' + str(exc)
    return filename, data, ''


def _publisher_accessibility(root):
    metadata = root.find('{*}metadata')
    namespace = etree.QName(metadata).namespace
    meta_tag = f'{{{namespace}}}meta' if namespace else 'meta'
    prefixes = {'schema': 'http://schema.org/'}
    prefixes.update(re.findall(r'(\S+):\s+(\S+)', root.get('prefix', '')))
    summaries, features = {}, {}
    for meta in metadata.iterfind(meta_tag):
        if 'refines' in meta.attrib:
            continue
        prop = meta.get('property') or meta.get('name', '')
        prefix, _, term = prop.strip().partition(':')
        if prefixes.get(prefix) not in ('http://schema.org/', 'https://schema.org/'):
            continue
        if term not in ('accessibilitySummary', 'accessibilityFeature'):
            continue
        value = _label(meta) if 'property' in meta.attrib else ' '.join(meta.get('content', '').split())
        if value:
            target = summaries if term == 'accessibilitySummary' else features
            target[value] = None
    return {'summary': '\n'.join(summaries), 'features': list(features)}


@contextmanager
def _verified_archive(original, expected_sha256, purpose):
    with original.open('rb') as stream:
        digest = hashlib.sha256()
        while chunk := stream.read(256 * 1024):
            digest.update(chunk)
        if digest.hexdigest() != expected_sha256:
            raise ValueError(f'导入原文件已改变，无法确认{purpose}')
        stream.seek(0)
        try:
            with ZipFile(stream) as archive:
                yield archive
        except (BadZipFile, NotImplementedError) as exc:
            raise ValueError(f'无法读取导入原文件的{purpose}') from exc


def original_cover(original, expected_sha256):
    """Recover a pre-upgrade import's cover from its own unmodified original."""
    with _verified_archive(original, expected_sha256, '封面') as archive:
        package, root, manifest = _package(archive)
        return _cover(archive, package, root, manifest, _encrypted_members(archive))


@lru_cache(maxsize=32)
def _original_accessibility(original, expected_sha256, file_stamp):
    # Reuse a verified result across detail requests while the original is unchanged.
    with _verified_archive(original, expected_sha256, '无障碍声明') as archive:
        _, root, _ = _package(archive)
        return _publisher_accessibility(root)


_FEATURE_LABELS = {
    'alternativeText': '替代文本', 'extendedDescriptions': '详细描述',
    'audioDescription': '音频描述', 'captions': '字幕', 'closedCaptions': '可选字幕',
    'transcript': '文字记录', 'tableOfContents': '目录', 'structuralNavigation': '按结构导航',
    'readingOrder': '阅读顺序', 'pageNavigation': '按页导航', 'index': '索引',
    'displayTransformability': '可调整显示样式', 'largePrint': '大字版',
    'synchronizedAudioText': '音文同步', 'ttsMarkup': '语音合成标记',
    'none': '未包含无障碍特性', 'unknown': '特性未知',
}


def detail_accessibility(directory, book, imported):
    if not isinstance(imported, dict) or imported.get('format') != 'epub':
        return None
    declaration = book.get('publisher_accessibility')
    if not (isinstance(declaration, dict) and isinstance(declaration.get('summary'), str)
            and isinstance(declaration.get('features'), list)
            and all(isinstance(code, str) for code in declaration['features'])):
        original = Path(directory) / 'original.epub'
        try:
            if original.is_symlink() or not original.is_file():
                return {'unavailable': True}
            stamp = original.stat()
            declaration = _original_accessibility(original, imported.get('sha256'), (stamp.st_ino, stamp.st_ctime_ns))
        except (OSError, ValueError):
            return {'unavailable': True}
    return {'summary': declaration['summary'],
            'features': [{'code': code, 'label': _FEATURE_LABELS.get(code, code)} for code in declaration['features']]}


def read_epub(original, stage, identity):
    try:
        with ZipFile(original) as archive:
            package, root, manifest = _package(archive)
            meta = root.find('{*}metadata')
            spine = root.find('{*}spine')
            labels = _navigation(archive, manifest, spine)
            encrypted = _encrypted_members(archive)
            chapters, image_files = [], {}
            for item in spine.findall('{*}itemref'):
                entry = manifest.get(item.get('idref'))
                if not entry or not entry[0]:
                    raise ValueError('EPUB 目录引用了缺失的正文')
                path, kind, _ = entry
                if path in encrypted:
                    raise ValueError('此 EPUB 正文已加密，无法导入')
                def image_for(ref, alt):
                    if ref[:5].lower() == 'data:':
                        image = _inline_image(ref, stage / 'assets', image_files)
                        if image is None:
                            return {'unavailable': '内嵌插图格式暂未支持', 'alt': alt}
                        return {**image, 'alt': alt}
                    member, _ = _link(path, ref)
                    if not member:
                        return {'unavailable': '外部插图未收录', 'alt': alt}
                    if member in encrypted:
                        raise ValueError('此 EPUB 插图已加密，无法导入')
                    return {**_image(archive, member, stage / 'assets', image_files), 'alt': alt}

                titles = labels.get(path, {})
                if kind in MEDIA_TYPES.values():
                    title = titles.get('') or f'第{len(chapters) + 1}页'
                    picture = {**_image(archive, path, stage / 'assets', image_files), 'alt': title}
                    sections = [(title, [picture])]
                elif kind in ('application/xhtml+xml', 'text/html', 'image/svg+xml'):
                    sections = _sections(_xml(archive, path, html=True), titles,
                                         posixpath.basename(path).rsplit('.', 1)[0], image_for)
                    if not sections and kind == 'image/svg+xml':
                        raise ValueError('暂不支持此 EPUB 的矢量排版页')
                else:
                    raise ValueError(f'此 EPUB 的正文格式暂未支持：{kind}')
                for title, blocks in sections:
                    url = f'urn:webnovel:local:{identity}:{len(chapters) + 1}'
                    images, lines, unavailable = {}, [], []
                    reserved = {block for block in blocks if isinstance(block, str)}
                    serial = 0
                    for block in blocks:
                        if isinstance(block, str):
                            lines.append(block)
                        elif 'unavailable' in block:
                            label = block['unavailable'] + ('：' + block['alt'] if block['alt'] else '')
                            note = '〔' + label + '〕'
                            unavailable.append(note)
                            lines.append(note)
                        else:
                            while True:
                                serial += 1
                                marker = f'〔插图 {serial}〕'
                                if marker not in reserved:
                                    break
                            images[marker] = block
                            lines.append(marker)
                    (stage / (cache_key_of(url) + '.cache')).write_text('\n'.join(lines), encoding='utf-8')
                    chapter = {'name': title, 'url': url}
                    if lines == [title]:
                        chapter['title_only'] = True
                    if unavailable:
                        chapter['unavailable_images'] = unavailable
                    if images:
                        chapter['images'] = images
                    chapters.append(chapter)
            if not chapters:
                raise ValueError('EPUB 没有可阅读的章节')
            title = meta.findtext('{*}title') or ''
            author = '、'.join(_label(n) for n in meta.findall('{*}creator') if _label(n))
            cover_file, data, notice = _cover(archive, package, root, manifest, encrypted)
            if cover_file:
                assets = stage / 'assets'
                assets.mkdir(exist_ok=True)
                target = assets / cover_file
                if not target.exists():
                    target.write_bytes(data)
            return chapters, {'name': title.strip(), 'author': author,
                              'publisher_accessibility': _publisher_accessibility(root),
                              'tags': list(dict.fromkeys(_label(n) for n in meta.findall('{*}subject') if _label(n))),
                              'epub_cover': cover_file, 'epub_cover_notice': notice,
                              'language': (meta.findtext('{*}language') or '').strip(),
                              'page_direction': spine.get('page-progression-direction', '')}
    except (BadZipFile, NotImplementedError) as exc:
        raise ValueError('EPUB 压缩包损坏或压缩方式不受支持') from exc
