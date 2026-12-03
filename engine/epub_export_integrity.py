"""Check the closed archive produced by our reflowable EPUB writer before delivery."""

import hashlib
import posixpath
import zlib
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from .epub_assets import ASSET_NAME, MEDIA_TYPES

_CONTAINER = '{urn:oasis:names:tc:opendocument:xmlns:container}'
_OPF = '{http://www.idpf.org/2007/opf}'
_HTML = '{http://www.w3.org/1999/xhtml}'
_EPUB_TYPE = '{http://www.idpf.org/2007/ops}type'
_XML_ID = '{http://www.w3.org/XML/1998/namespace}id'
_XHTML = 'application/xhtml+xml'


def _target(source, ref):
    """Resolve once, splitting URL components before decoding ZIP names and IDs."""
    try:
        url = urlsplit(ref)
        if url.scheme or url.netloc:
            return None, ''
        path = unquote(url.path, errors='strict')
        fragment = unquote(url.fragment, errors='strict')
    except ValueError as exc:
        raise ValueError(f'{source} 引用编码无效：{ref}') from exc
    member = posixpath.normpath(posixpath.join(posixpath.dirname(source), path)) if path else source
    if member.startswith(('/', '../')) or member == '..' or '\\' in member or '\0' in member:
        raise ValueError(f'{source} 引用路径异常：{ref}')
    return member, fragment


def _xml(archive, member, origin):
    try:
        with archive.open(member) as stream:
            return ET.parse(stream).getroot()
    except (KeyError, ET.ParseError, LookupError, BadZipFile, EOFError, zlib.error) as exc:
        raise ValueError(f'{origin} 无法读取文档 {member}（{exc}）') from exc


def _manifest(package, package_path):
    by_id, media, nav = {}, {}, []
    for item in package.findall(f'{_OPF}manifest/{_OPF}item'):
        key, href = item.get('id'), item.get('href')
        if not key or key in by_id or not href:
            raise ValueError(f'{package_path} 清单项标识或路径异常：{key} / {href}')
        path, fragment = _target(package_path, href)
        if path is None or fragment or path in media:
            raise ValueError(f'{package_path} 清单项路径异常：{href}')
        by_id[key] = path
        media[path] = item.get('media-type', '')
        properties = item.get('properties', '').split()
        if 'cover-image' in properties and not media[path].startswith('image/'):
            raise ValueError(f'{package_path} 封面引用了非图片资源：{href}')
        if 'nav' in properties:
            nav.append(path)
    if len(nav) != 1 or media[nav[0]] != _XHTML:
        raise ValueError(f'{package_path} 需要一份 XHTML 导航文档：{nav}')
    return by_id, media, nav[0]


def _check_binary(archive, path, mime):
    # Read each binary once, including shared cover/illustrations. ZipExtFile
    # checks CRC at EOF. Compare content-addressed assets without decoding pixels.
    name = posixpath.basename(path)
    digest = hashlib.sha256() if ASSET_NAME.fullmatch(name) else None
    if digest and mime != MEDIA_TYPES[name.rsplit('.', 1)[1]]:
        raise ValueError(f'插图清单类型不符：{path}（{mime}）')
    try:
        with archive.open(path) as stream:
            if not archive.getinfo(path).file_size:
                raise ValueError(f'引用空资源：{path}')
            while chunk := stream.read(128 * 1024):
                if digest:
                    digest.update(chunk)
    except (KeyError, BadZipFile, EOFError, zlib.error) as exc:
        raise ValueError(f'无法读取资源 {path}（{exc}）') from exc
    if digest and digest.hexdigest() != name.split('.')[0]:
        raise ValueError(f'插图内容与文件标识不符：{path}')


class _Report:
    def __init__(self, collect, accessibility=None):
        self.accessibility = accessibility
        self.collect = collect
        self.issues = []
        self.chapters = {}

    def problem(self, message, path='', resource='', chapter=None):
        if not self.collect:
            raise ValueError(message)
        row = {'message': message, 'resource': resource or path}
        chapter = chapter or self.chapters.get(path)
        if chapter:
            row['source_index'] = chapter['source_index']
        self.issues.append(row)


def _check_archive(archive, chapters, report, chapter_ids):
    seen = set()
    entries = archive.infolist()
    for info in entries:
        if info.filename in seen:
            raise ValueError(f'EPUB 重复文件：{info.filename}')
        seen.add(info.filename)
    if (not entries or entries[0].filename != 'mimetype'
            or archive.getinfo('mimetype').compress_type != ZIP_STORED
            or archive.read('mimetype') != b'application/epub+zip'):
        raise ValueError('EPUB mimetype 无效')
    container = 'META-INF/container.xml'
    root = _xml(archive, container, 'EPUB')
    rootfile = root.find(f'{_CONTAINER}rootfiles/{_CONTAINER}rootfile')
    if rootfile is None or not rootfile.get('full-path'):
        raise ValueError(f'{container} 缺少 OPF 路径')
    opf = rootfile.get('full-path')
    package = _xml(archive, opf, container)
    by_id, media, nav = _manifest(package, opf)

    labels = _spine_labels(package, opf, by_id, media, nav, chapters, report, chapter_ids)
    if report.accessibility is not None:
        report.accessibility['documents_expected'] = sum(mime == _XHTML for mime in media.values())
    origins = _check_documents(archive, media, nav, labels, seen, report)
    for path, mime in media.items():
        if mime != _XHTML:
            sources = origins.get(path) or [opf]
            try:
                _check_binary(archive, path, mime)
            except ValueError as exc:
                for source in sources:
                    report.problem(f'{labels.get(source, source)} {exc}', source, path)


def _spine_labels(package, opf, by_id, media, nav, chapters, report, chapter_ids):
    labels = {}
    refs = package.findall(f'{_OPF}spine/{_OPF}itemref')
    if len(refs) != len(chapters):
        report.problem(f'{opf} 书脊有 {len(refs)} 项，预计导出 {len(chapters)} 章', opf)
    actual = [ref.get('idref') for ref in refs]
    # Keep source attribution independent of damaged/shifted spine positions.
    for index, (key, chapter) in enumerate(zip(chapter_ids or actual, chapters)):
        path = by_id.get(key)
        label = f'原目录第{chapter["source_index"]}项「{chapter["name"]}」'
        found = actual[index] if index < len(actual) else None
        if key != found:
            report.problem(f'{opf} 书脊 {label} 预期 {key}，实际 {found}', resource=opf, chapter=chapter)
        if media.get(path) != _XHTML or path == nav or path in labels:
            report.problem(f'{opf} 书脊 {label} 引用异常：{key} → {path}', resource=key, chapter=chapter)
            continue
        report.chapters[path] = chapter
        labels[path] = f'{label}（{path}）'

    return labels


def _inspect_image_alternatives(doc, path, report):
    """Review the XHTML actually delivered. Source metadata alone cannot establish accessibility."""
    images = list(doc.iter(_HTML + 'img'))
    audit = report.accessibility
    audit['documents_checked'] += 1
    if not images:
        return
    by_id = {node.get('id'): node for node in doc.iter() if node.get('id')}
    hidden = set()
    for node in doc.iter():
        if node in hidden or node.get('aria-hidden', '').lower() == 'true' or 'hidden' in node.attrib:
            hidden.add(node)
            hidden.update(node)
    chapter = report.chapters.get(path) or {}
    def finding(group, image, message):
        row = {'message': message, 'resource': image.get('src', ''), 'document': path}
        if chapter.get('source_index'):
            row['source_index'] = chapter['source_index']
        audit[group].append(row)
    for image in images:
        alt = image.get('alt')
        named_by = [' '.join(by_id[key].itertext()).strip() for key in image.get('aria-labelledby', '').split()
                    if key in by_id]
        name = ' '.join(filter(None, named_by)) or image.get('aria-label', '').strip() or (alt or '').strip()
        decorative = alt == '' or image.get('role') in ('none', 'presentation')
        if image in hidden or (decorative and not name and not image.get('title', '').strip()):
            continue
        name = name or image.get('title', '').strip()
        if not name:
            finding('warnings', image, '插图缺少文字说明')
        elif name.casefold() in {'插图', '图片', '图像', 'image', 'picture'}:
            finding('warnings', image, f'插图说明只有「{name}」，请补充图中信息')
        else:
            finding('review', image, f'核对说明是否传达图中信息：「{name}」')


def _check_documents(archive, media, nav, labels, members, report):
    anchors, fragments, origins = {}, [], {}
    for path, mime in media.items():
        if mime != _XHTML:
            continue
        origin = labels.get(path, path)
        try:
            doc = _xml(archive, path, origin)
        except ValueError as exc:
            report.problem(str(exc), path)
            continue
        if doc.tag != _HTML + 'html':
            report.problem(f'{origin} 缺少 XHTML 根元素', path)
            continue
        if report.accessibility is not None:
            _inspect_image_alternatives(doc, path, report)
        ids = anchors[path] = set()
        invalid_toc_links = _check_toc(doc, nav, labels, report) if path == nav else set()
        for node in doc.iter():
            if node.attrib:
                for anchor in {node.get('id'), node.get(_XML_ID)}:
                    if anchor:
                        if anchor in ids:
                            report.problem(f'{origin} 章节锚点重复：#{anchor}', path, '#' + anchor)
                        ids.add(anchor)
            if node in invalid_toc_links:
                continue
            is_image = node.tag == _HTML + 'img'
            is_style = node.tag == _HTML + 'link' and 'stylesheet' in node.get('rel', '').split()
            if is_image or is_style:
                ref = node.get('src' if is_image else 'href')
                if not ref:
                    report.problem(f'{origin} 缺少{"插图" if is_image else "样式表"}引用', path)
                    continue
            elif node.tag in (_HTML + 'a', _HTML + 'link') and 'href' in node.attrib:
                ref = node.get('href')
            else:
                continue
            try:
                target, fragment = _target(path, ref)
            except ValueError as exc:
                report.problem(str(exc), path, ref)
                continue
            if target is None and not (is_image or is_style):
                continue
            if target not in media or target not in members:
                report.problem(f'{origin} 引用的资源缺失或未登记：{ref}', target if path == nav else path, ref)
                continue
            if is_style and media[target] != 'text/css':
                report.problem(f'{origin} 样式表类型异常：{ref}', path, ref)
            if is_image and not media[target].startswith('image/'):
                report.problem(f'{origin} 插图引用了非图片资源：{ref}', path, ref)
            if fragment and media[target] == _XHTML:
                fragments.append((path, ref, target, fragment))
            if media[target] != _XHTML and (report.collect or target not in origins):
                origins.setdefault(target, {})[path] = None

    for path, ref, target, fragment in fragments:
        if target in anchors and fragment not in anchors[target]:
            origin = labels.get(path, path)
            report.problem(f'{origin} 引用的章节锚点不存在：{ref}，目标 {labels.get(target, target)}',
                           target if path == nav else path, ref)
    return origins


def _check_toc(doc, nav, labels, report):
    invalid = set()
    sections = [section for section in doc.iter(_HTML + 'nav')
                if 'toc' in section.get(_EPUB_TYPE, '').split()]
    if len(sections) != 1:
        report.problem(f'{nav} 需要一个 epub:type="toc" 目录', nav)
        return invalid
    # Multiple anchors into one chapter are valid. The sequence of chapter
    # documents must still agree with the reading order of this export.
    order = iter(labels)
    expected = next(order, None)
    previous = None
    for link in sections[0].iter(_HTML + 'a'):
        ref = link.get('href', '')
        try:
            target, _ = _target(nav, ref)
        except ValueError as exc:
            report.problem(str(exc), expected, ref)
            invalid.add(link)
            expected = next(order, None)
            continue
        if target not in labels:
            invalid.add(link)
            report.problem(f'{nav} 目录项「{"".join(link.itertext())}」未指向书脊章节：{ref}', expected, ref)
        elif target == previous:
            continue
        elif target != expected:
            report.problem(f'{nav} 目录顺序异常：{ref}，预期 {labels.get(expected, "目录结束")}', expected, ref)
        previous = target
        expected = next(order, None)
    while expected:
        report.problem(f'{nav} 缺少目录项：{labels[expected]}', expected, nav)
        expected = next(order, None)
    return invalid


def check_export_integrity(output, chapters, *, collect=False, chapter_ids=None, accessibility=None):
    """Downloads fail fast. A requested inspection records issues on the same checks."""
    report = _Report(collect, accessibility)
    try:
        with ZipFile(output) as archive:
            _check_archive(archive, chapters, report, chapter_ids)
    except (BadZipFile, EOFError, zlib.error) as exc:
        report.problem(f'EPUB ZIP 包损坏：{exc}')
    except ValueError as exc:
        if not collect:
            raise
        report.problem(str(exc))
    return report.issues
