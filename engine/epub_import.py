"""Read EPUB 2 and 3 from local archives into the native novel chapter cache."""

import base64
import binascii
import hashlib
import posixpath
import re
from collections import Counter, defaultdict
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

from lxml import etree

from .content_topics import content_topics
from .app_utils import cache_key_of
from .epub_assets import MEDIA_TYPES, raster_info
from .novel_locations import chapter_payload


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


def _add_link(links, base, ref, label, semantics=''):
    ref = ref.strip()
    if not ref or not label:
        return
    try:
        member, fragment = _link(base, ref)
    except ValueError:
        # A malformed optional shortcut must not invalidate a readable book.
        return
    if member:
        links.append(((member, fragment), label, semantics))


def _nav_volume(node, base, target, volumes, cache, *, ncx=False):
    from .epub_editions import digest
    from .novel_volumes import volume_heading

    group_tag = 'navpoint' if ncx else 'li'
    for group in node.iterancestors():
        if _name(group) != group_tag:
            continue
        if group in cache:
            if cache[group]:
                volumes.setdefault(target, cache[group])
                return
            continue
        cache[group] = None
        nested = group.xpath('./*[local-name()="navPoint"]' if ncx else './*[local-name()="ol"]')
        labels = group.xpath('./*[local-name()="navLabel"]' if ncx else
                             './*[local-name()="a" or local-name()="span"]')
        if not nested or not labels:
            continue
        label = _label(labels[0])
        semantics = set()
        for item in (group, labels[0]):
            kind = item.get('class', '') if ncx else (item.get('{http://www.idpf.org/2007/ops}type') or item.get('epub:type', ''))
            semantics.update(kind.lower().split())
        if not label or not (volume_heading(label) or semantics.intersection({'part', 'volume'})):
            continue
        refs = group.xpath('.//*[local-name()="content"]/@src' if ncx else './/*[local-name()="a"]/@href')
        for ref in refs:
            member, fragment = _link(base, ref)
            if member:
                cache[group] = (label, digest([member, fragment]))
                volumes.setdefault(target, cache[group])
                break
        return


def _add_ncx_navigation(archive, path, labels, pages, need_pages, volumes):
    need_toc = not labels
    try:
        if not path:
            raise ValueError('EPUB 导航需要本地目录文件')
        root = _xml(archive, path)
    except (ValueError, BadZipFile, NotImplementedError):
        if need_toc:
            raise
        return  # A broken optional NCX must not disable a valid EPUB 3 TOC.
    if need_toc:
        groups = {}
        for point in root.xpath('//*[local-name()="navPoint"]'):
            refs = point.xpath('./*[local-name()="content"]/@src')
            names = point.xpath('./*[local-name()="navLabel"]')
            if refs and names:
                target = _link(path, refs[0])
                labels.setdefault(target, _label(names[0]))
                if volumes is not None:
                    _nav_volume(names[0], path, target, volumes, groups, ncx=True)
    if need_pages:
        for point in root.xpath('//*[local-name()="pageList"]/*[local-name()="pageTarget"]'):
            refs = point.xpath('./*[local-name()="content"]/@src')
            names = point.xpath('./*[local-name()="navLabel"]')
            if refs and names:
                _add_link(pages, path, refs[0], _label(names[0]))


def _navigation(archive, manifest, spine, volumes=None):
    labels = {}
    links = {'pages': [], 'landmarks': []}
    has_toc = False
    has_page_list = False
    nav = next((entry for entry in manifest.values() if 'nav' in entry[2].split()), None)
    if nav:
        path = nav[0]
        if not path:
            raise ValueError('EPUB 导航需要本地目录文件')
        root = _xml(archive, path, html=True)
        for part in root.xpath('//*[local-name()="nav"]'):
            kind = part.get('{http://www.idpf.org/2007/ops}type') or part.get('epub:type', '')
            kinds = kind.split()
            if not has_toc and ('toc' in kinds or part.get('role') == 'doc-toc'):
                has_toc = True
                groups = {}
                for anchor in part.xpath('.//*[local-name()="a"][@href]'):
                    target = _link(path, anchor.get('href'))
                    labels.setdefault(target, _label(anchor))
                    if volumes is not None:
                        _nav_volume(anchor, path, target, volumes, groups)
            if 'page-list' in kinds or 'doc-pagelist' in part.get('role', '').split():
                group = 'pages'
                has_page_list = True
            elif 'landmarks' in kinds:
                group = 'landmarks'
            else:
                continue
            # A nav marked hidden still declares navigation for reading systems.
            for anchor in part.xpath('.//*[local-name()="a"][@href]'):
                label = _label(anchor) or ' '.join((anchor.get('aria-label') or
                                                     ' '.join(anchor.xpath('.//@alt'))).split())
                semantics = anchor.get('{http://www.idpf.org/2007/ops}type') or anchor.get('epub:type', '')
                _add_link(links[group], path, anchor.get('href'), label, semantics)
    if not labels or not has_page_list:
        ncx_type = 'application/x-dtbncx+xml'
        ncx = manifest.get(spine.get('toc'))
        if not ncx or (labels and ncx[1] != ncx_type):
            ncx = next((entry for entry in manifest.values() if entry[1] == ncx_type), None)
        if ncx:
            _add_ncx_navigation(archive, ncx[0], labels, links['pages'], not has_page_list, volumes)
    by_file = {}
    for (member, fragment), title in labels.items():
        if member and title:
            by_file.setdefault(member, {})[fragment] = title
    return by_file, links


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
    if assets is None:
        return {}  # Only the marker in the original chapter cache is needed.
    # The containing XHTML already has a 16 MiB uncompressed limit.
    try:
        data = base64.b64decode(''.join(encoded.split()), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('内嵌插图编码损坏') from exc
    key = (mime, hashlib.sha256(data).digest())
    if key not in cached:
        cached[key] = _store_image(data, '内嵌插图', assets, mime)
    return cached[key]


_HIDDEN_STYLE = re.compile(r'(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse))'
                           r'\s*(?:!\s*important\s*)?(?:;|$)', re.I)


def _target_nodes(root, wanted):
    """Match fragments document-wide, including duplicates outside the readable body."""
    if not wanted:
        return {}
    matches = {}
    for node in root.xpath('//*[@id or @xml:id or @name]'):
        aliases = {node.get('id'), node.get('{http://www.w3.org/XML/1998/namespace}id')}
        if _name(node) == 'a':
            aliases.add(node.get('name'))
        for fragment in aliases & wanted:
            matches[fragment] = None if fragment in matches else node
    targets = defaultdict(list)
    for fragment, node in matches.items():
        if node is not None and not any(n.get('hidden') is not None or
                                        n.get('aria-hidden', '').strip().lower() == 'true' or
                                        _HIDDEN_STYLE.search(n.get('style', ''))
                                        for n in (node, *node.iterancestors())):
            targets[node].append(fragment)
    return targets


def _sections(root, labels, default, image_for, wanted, section_starts=None, speech=None, ranges=None):
    """Split at navigation anchors in document order, retaining text before the first anchor."""
    body = next(iter(root.xpath('//*[local-name()="body"]')), root)
    heading = next(iter(body.xpath('.//*[local-name()="h1" or local-name()="h2"]')), None)
    title = labels.get('') or (_label(heading) if heading is not None else '') or default
    sections, blocks, inline = [], [], []
    start_fragment = ''
    anchors = set()
    targets = _target_nodes(root, wanted - {''})
    pending, positions = {}, {}

    def bind_pending(line):
        for fragments in pending.values():
            for fragment in fragments:
                positions[fragment] = line
        pending.clear()

    def emit(block):
        if pending:
            bind_pending(len(blocks))
        blocks.append(block)
        if speech is not None:
            speech.emit(block)

    def flush():
        text = ' '.join(''.join(inline).split())
        if ranges is not None:
            ranges.flush(text)
        if text:
            emit(text)
        inline.clear()

    def visit(node, inherited="text"):
        nonlocal title, blocks, positions, pending, start_fragment
        tag = _name(node)
        if not tag or tag in {'script', 'style', 'head', 'nav', 'noscript'} or node.get('hidden') is not None:
            return
        fragment = node.get('id') or node.get('name')
        if fragment and fragment in labels and fragment not in anchors:
            anchors.add(fragment)
            flush()
            if blocks:
                sections.append((title, blocks, positions))
                if section_starts is not None:
                    section_starts.append(start_fragment)
                if speech is not None:
                    speech.finish_section()
                blocks, positions = [], {}
            if pending:
                # A wrapper can begin with the next TOC heading. An empty
                # sibling left at the end of the previous chapter cannot.
                pending = {n: pending[n] for n in node.iterancestors() if n in pending}
            title = labels[fragment]
            start_fragment = fragment
        if tag in _BLOCKS or tag in ('br', 'img', 'image'):
            flush()
        paragraph_start = (len(sections), len(blocks)) if tag == 'p' and targets else None
        if node in targets:
            pending[node] = targets[node]
        role = speech.enter(node, inherited) if speech is not None else inherited
        if tag in ('img', 'image'):
            ref = node.get('src') or node.get('href') or node.get('{http://www.w3.org/1999/xlink}href')
            if ref:
                alt = node.get('alt')
                picture = image_for(ref, ' '.join(alt.split()) if alt else '')
                if isinstance(picture, dict) and (alt == '' or node.get('role') in ('presentation', 'none')):
                    picture['decorative'] = True
                emit(picture)
                if ranges is not None:
                    ranges.rows.append(None)
            else:
                pending.pop(node, None)
        else:
            if node.text:
                inline.append(node.text)
                if ranges is not None:
                    ranges.append(node, False)
                if speech is not None:
                    speech.append(role, node.text)
            for child in node:
                visit(child, role)
                if child.tail:
                    inline.append(child.tail)
                    if ranges is not None:
                        ranges.append(child, True)
                    if speech is not None:
                        speech.append(role, child.tail)
        if tag in _BLOCKS:
            flush()
            if pending and paragraph_start is not None and blocks and paragraph_start < (len(sections), len(blocks)):
                # An inline marker can also follow the last image or line break.
                bind_pending(len(blocks) - 1)
            if pending and tag in ('article', 'section', 'aside'):
                # An unrendered marker inside a finished section has no line there.
                pending = {n: pending[n] for n in node.iterancestors() if n in pending}

    visit(body)
    flush()
    if blocks:
        sections.append((title, blocks, positions))
        if section_starts is not None:
            section_starts.append(start_fragment)
        if speech is not None:
            speech.finish_section()
    if sections:
        # The XHTML document and its root/body IDs address the chapter heading.
        for node in (root, body):
            for fragment in targets.get(node, ()):
                sections[0][2][fragment] = -1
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


def _publication_subjects(root):
    # Read only the package's own Dublin Core subject elements (EPUB 2/3).
    opf = '' if root.tag == 'package' else '{http://www.idpf.org/2007/opf}'
    subject = '{http://purl.org/dc/elements/1.1/}subject'
    if root.tag != opf + 'package':
        return []
    nodes = list(root.iterfind(f'{opf}metadata/{subject}'))
    # OPF 2 also allows the legacy dc-metadata wrapper.
    if root.get('version') == '2.0':
        nodes.extend(root.iterfind(f'{opf}metadata/{opf}dc-metadata/{subject}'))
    return content_topics((node.text for node in nodes if not len(node)), 'publisher')


@lru_cache(maxsize=32)
def _original_subjects(original, digest, stamp):
    with _verified_archive(original, digest, '原书主题') as archive:
        _, root, _ = _package(archive)
        return tuple(item['topic'] for item in _publication_subjects(root))


def original_subjects(original, digest):
    stamp = original.stat()
    labels = _original_subjects(original, digest, (stamp.st_ino, stamp.st_ctime_ns))
    return content_topics(labels, 'publisher')


def imported_content_topics(directory, book, imported):
    """Read subjects of this local EPUB edition, including unmodified pre-upgrade imports."""
    if not isinstance(imported, dict) or imported.get('format') != 'epub':
        return []
    digest = imported.get('sha256')
    folder = Path(directory)
    if (not isinstance(book, dict) or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)
            or folder.name != 'local_' + digest or book.get('source_uid') != 'local'
            or book.get('book_url') != 'urn:webnovel:local:' + digest):
        return []
    saved = book.get('content_topics')
    if isinstance(saved, list) and all(isinstance(item, dict) and item.get('origin') == 'publisher'
                                       and isinstance(item.get('topic'), str) for item in saved):
        return content_topics((item['topic'] for item in saved), 'publisher')
    original = folder / 'original.epub'
    try:
        if original.is_symlink() or not original.is_file():
            return []
        return original_subjects(original, digest)
    except (OSError, ValueError):
        return []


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


def _spine_sections(archive, entry, titles, next_index, wanted, assets, image_files, encrypted,
                    section_starts=None, speech=None):
    path, kind, _ = entry
    if path in encrypted:
        raise ValueError('此 EPUB 正文已加密，无法导入。本人获许可的 LCP 书可从书架的“打开本地授权书”选择')

    def image_for(ref, alt):
        if ref[:5].lower() == 'data:':
            image = _inline_image(ref, assets, image_files)
            if image is None:
                return {'unavailable': '内嵌插图格式暂未支持', 'alt': alt}
            return {**image, 'alt': alt}
        member, _ = _link(path, ref)
        if not member:
            return {'unavailable': '外部插图未收录', 'alt': alt}
        if member in encrypted:
            raise ValueError('此 EPUB 插图已加密，无法导入')
        image = _image(archive, member, assets, image_files) if assets is not None else {}
        return {**image, 'alt': alt}

    if kind in MEDIA_TYPES.values():
        if section_starts is not None:
            section_starts.append('')
        title = titles.get('') or f'第{next_index}页'
        image = _image(archive, path, assets, image_files) if assets is not None else {}
        if speech is not None:
            speech.emit({'alt': title})
            speech.finish_section()
        return [(title, [{**image, 'alt': title}], {})]
    if kind not in ('application/xhtml+xml', 'text/html', 'image/svg+xml'):
        raise ValueError(f'此 EPUB 的正文格式暂未支持：{kind}')
    sections = _sections(_xml(archive, path, html=True), titles, posixpath.basename(path).rsplit('.', 1)[0],
                         image_for, wanted, section_starts, speech)
    if not sections and kind == 'image/svg+xml':
        raise ValueError('暂不支持此 EPUB 的矢量排版页')
    return sections


def _chapter_cache(title, url, blocks):
    chapter = {'name': title, 'url': url}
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
    if lines == [title]:
        chapter['title_only'] = True
    if unavailable:
        chapter['unavailable_images'] = unavailable
    if images:
        chapter['images'] = images
    return chapter, '\n'.join(lines)


def _publication_links(links, positions, chapters, toc):
    result = {'pages': [], 'landmarks': []}
    for kind, entries in links.items():
        seen = set()
        for target, label, semantics in entries:
            if target not in positions:
                continue
            index, paragraph, revision, at_start = positions[target]
            chapter = chapters[index - 1]
            if kind == 'landmarks' and at_start:
                member, fragment = target
                first_heading = index == 1 and (paragraph == -1 or fragment in toc.get(member, {}))
                if first_heading or label.casefold() == chapter['name'].casefold() or semantics.split() == ['chapter']:
                    continue
            key = (index, paragraph, label if kind == 'pages' else None)
            if key not in seen:
                seen.add(key)
                result[kind].append(dict(label=label, url=chapter['url'], index=index,
                                         paragraph=paragraph, revision=revision))
    return result


def _read_spine(archive, manifest, spine, identity, stage, volumes=None):
    toc, links = _navigation(archive, manifest, spine, volumes)
    entries = [manifest.get(item.get('idref')) for item in spine.findall('{*}itemref')]
    counts = Counter(entry[0] for entry in entries if entry)
    wanted = defaultdict(set)
    if stage is None and volumes is not None:
        # An old edition only needs volume targets, independent of other shortcuts.
        links = {}
    for group in links.values():
        for (member, fragment), _, _ in group:
            if counts[member] == 1:
                wanted[member].add(fragment)
    shortcuts = {(member, fragment) for member, parts in wanted.items() for fragment in parts}
    for member, fragment in volumes or ():
        if counts[member] == 1:
            wanted[member].add(fragment)
    if stage is None:
        # Preceding spine items can split into zero or more chapters, so count
        # them up to the last referenced document. No links means no body reads.
        stop = max((i for i, entry in enumerate(entries, 1) if entry and entry[0] in wanted), default=0)
        entries = entries[:stop]
    assets = stage / 'assets' if stage is not None else None
    encrypted = _encrypted_members(archive) if entries else set()
    chapters, positions, image_files = [], {}, {}
    for entry in entries:
        if not entry or not entry[0]:
            raise ValueError('EPUB 目录引用了缺失的正文')
        path = entry[0]
        fragments = wanted.get(path, set())
        sections = _spine_sections(archive, entry, toc.get(path, {}), len(chapters) + 1,
                                   fragments, assets, image_files, encrypted)
        for number, (title, blocks, offsets) in enumerate(sections):
            index = len(chapters) + 1
            url = f'urn:webnovel:local:{identity}:{index}'
            if number == 0 and '' in fragments:
                offsets[''] = -1
            if stage is None and not offsets:
                chapters.append({'name': title, 'url': url})
                continue
            chapter, content = _chapter_cache(title, url, blocks)
            if volumes:
                groups = {volumes[(path, fragment)] for fragment in offsets if (path, fragment) in volumes}
                if len(groups) == 1:
                    chapter['volume'], chapter['volume_id'] = groups.pop()
            chapters.append(chapter)
            if stage is not None:
                (stage / (cache_key_of(url) + '.cache')).write_text(content, encoding='utf-8')
            linked = [(fragment, line) for fragment, line in offsets.items() if (path, fragment) in shortcuts]
            if linked:
                payload = chapter_payload(chapters, index, content)
                for fragment, line in linked:
                    paragraph = max(-1, line - int(payload['skip_title']))
                    positions[path, fragment] = index, paragraph, payload['revision'], line <= 0
    return chapters, _publication_links(links, positions, chapters, toc), encrypted


@lru_cache(maxsize=8)
def original_volume_catalog(original, identity, stamp):
    """Recover old imports by original spine identity without altering their caches."""
    with _verified_archive(original, identity, '分卷目录') as archive:
        _, root, manifest = _package(archive)
        chapters, _, _ = _read_spine(archive, manifest, root.find('{*}spine'), identity, None, {})
    return {row['url']: (row['volume'], row['volume_id']) for row in chapters if 'volume' in row}


def read_publication_navigation(archive: ZipFile, identity: str):
    """Project a verified original EPUB onto its original reader cache coordinates."""
    _, root, manifest = _package(archive)
    _, navigation, _ = _read_spine(archive, manifest, root.find('{*}spine'), identity, None)
    return navigation


def read_epub(original, stage, identity):
    try:
        with ZipFile(original) as archive:
            package, root, manifest = _package(archive)
            meta = root.find('{*}metadata')
            spine = root.find('{*}spine')
            chapters, navigation, encrypted = _read_spine(archive, manifest, spine, identity, stage, {})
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
                              'publication_navigation': navigation, 'epub_volume_catalog': 1,
                              'content_topics': _publication_subjects(root),
                              'publisher_accessibility': _publisher_accessibility(root),
                              'tags': list(dict.fromkeys(_label(n) for n in meta.findall('{*}subject') if _label(n))),
                              'epub_cover': cover_file, 'epub_cover_notice': notice,
                              'language': (meta.findtext('{*}language') or '').strip(),
                              'page_direction': spine.get('page-progression-direction', '')}
    except (BadZipFile, NotImplementedError) as exc:
        raise ValueError('EPUB 压缩包损坏或压缩方式不受支持') from exc
