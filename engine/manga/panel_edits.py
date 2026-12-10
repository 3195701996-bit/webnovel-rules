"""Personal panel order for imported comics. Only exported copies contain the new ACBF."""
import base64
import hashlib
import json
import shutil
from copy import copy
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from PIL import Image, ImageOps

from engine.app_utils import atomic_write
from engine.txt_catalog import catalog_change
from . import acbf, guided_panels
from .half_spreads import _original
from .image_validation import MAX_PAGE, oriented_size
from .local_cbz import MAX_ARCHIVE, _archive_catalog

DRAFT = '.panel-edits.json'
NS = 'http://www.acbf.info/xml/acbf/1.1'


def _records(book):
    path = book / DRAFT
    if not path.exists():
        return {}
    if path.stat().st_size > acbf.MAX_SIDECAR:
        raise ValueError('分镜校订记录过大')
    record = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(record, dict) or record.get('edition') != book.name or not isinstance(record.get('pages'), dict):
        raise ValueError('分镜校订与本版漫画不符，请重新绑定原书')
    for row in record['pages'].values():
        if (not isinstance(row, dict) or not isinstance(row.get('sha256'), str)
                or type(row.get('width')) is not int or type(row.get('height')) is not int):
            raise ValueError('本地分镜记录不完整，请检查本书的备份')
        _validate(row.get('frames'), row['width'], row['height'])
    return record['pages']


def _publisher(archive):
    docs = [i for i in archive.infolist() if i.filename.lower().endswith('.acbf')]
    if not docs:
        return None
    if len(docs) != 1 or docs[0].file_size > acbf.MAX_XML:
        raise ValueError('已有多份或过大的出版文档，请核对原书')
    parser = etree.XMLParser(load_dtd=False, resolve_entities=False, no_network=True)
    try:
        root = etree.fromstring(archive.read(docs[0]), parser)
    except etree.XMLSyntaxError as exc:
        raise ValueError('已有出版文档不可读取，请核对原书') from exc
    ns = etree.QName(root).namespace
    if (ns not in acbf.NAMESPACES or root.tag != f'{{{ns}}}ACBF' or root.getroottree().docinfo.doctype
            or sum(1 for _ in root.iter()) > 16000):
        raise ValueError('已有出版文档格式不可核对，请保留原书')
    if next(root.iter(f'{{{ns}}}frame'), None) is not None:
        raise ValueError('本版已有出版者分镜，请选择无分镜的原版进行校订')
    return docs[0], root


def _publisher_pages(publisher):
    descriptor, root = publisher
    prefix = '{' + etree.QName(root).namespace + '}'
    folder = PurePosixPath(descriptor.filename).parent
    nodes = root.findall(f'{prefix}meta-data/{prefix}book-info/{prefix}coverpage')
    nodes.extend(root.findall(f'{prefix}body/{prefix}page'))
    mapped = {}
    for node in nodes:
        image = node.find(prefix + 'image')
        if image is not None:
            path = acbf._image_path(folder, image.get('href', ''))
            mapped[path] = node if path not in mapped else None
    return mapped


def _layout(raw, direction):
    with Image.open(BytesIO(raw)) as image:
        if image.width * image.height > 32_000_000 or getattr(image, 'is_animated', False):
            raise ValueError('请选择静态原页进行校订')
        preview = ImageOps.exif_transpose(image)
        width, height = preview.size
        preview.thumbnail((guided_panels.MAX_SIDE, guided_panels.MAX_SIDE))
        thumb = BytesIO()
        preview.convert('RGBA').save(thumb, 'PNG')
        if thumb.tell() > guided_panels.MAX_BYTES:
            thumb = BytesIO()
            preview.convert('RGB').save(thumb, 'JPEG', quality=90)
    boxes = guided_panels.detect(thumb.getvalue(), direction)
    frames = [[round(b['x'] * width), round(b['y'] * height),
               round((b['x'] + b['w']) * width), round((b['y'] + b['h']) * height)] for b in boxes]
    return width, height, frames or [[0, 0, width, height]]


def _validate(frames, width, height):
    if not isinstance(frames, list) or not 1 <= len(frames) <= 64:
        raise ValueError('每页应有 1 至 64 格')
    seen = set()
    for box in frames:
        if not isinstance(box, list) or len(box) != 4 or any(type(x) is not int for x in box):
            raise ValueError('画格坐标须为四个整数')
        l, t, r, b = box
        if not (0 <= l < r <= width and 0 <= t < b <= height) or tuple(box) in seen:
            raise ValueError('画格越界、为空或与另一格重复')
        seen.add(tuple(box))


def inspect_page(directory, page, direction='ltr', edit=None):
    directory = Path(directory)
    book = directory.parent
    if type(page) is not int or page < 1:
        raise ValueError('原页号码无效')
    source = _original(directory, page)
    if not source or source.stat().st_size > MAX_PAGE:
        raise ValueError('本地原页不可用，请检查下载')
    with ZipFile(book / 'original.cbz') as archive:
        publisher = _publisher(archive)
        if publisher:
            _, chapters, *_ = _archive_catalog(archive)
            pages = next((pages for key, _, pages in chapters if key == directory.name), [])
            if page > len(pages) or _publisher_pages(publisher).get(pages[page - 1].filename) is None:
                raise ValueError('出版文档与本页无法唯一对应，请重新绑定')
    raw = source.read_bytes()
    width, height, inferred = _layout(raw, direction)
    digest = hashlib.sha256(raw).hexdigest()
    key = f'{directory.name}/{page}'
    def revision(frames):
        content = json.dumps([book.name, key, digest, frames], separators=(',', ':')).encode()
        return hashlib.sha256(content).hexdigest()
    with catalog_change(book):
        rows = _records(book)
        row = rows.get(key)
        if row is not None and row['sha256'] != digest:
            raise ValueError('原页已变化，请重新绑定原书')
        frames = row['frames'] if row else inferred
        _validate(frames, width, height)
        if edit is not None:
            if not isinstance(edit, dict) or edit.get('revision') != revision(frames):
                raise ValueError('版本、原页或分镜顺序已变化，请重新打开此页核对')
            frames = edit.get('frames')
            _validate(frames, width, height)
            rows[key] = dict(sha256=digest, width=width, height=height, frames=frames)
            document = dict(edition=book.name, pages=rows)
            if len(json.dumps(document, ensure_ascii=False, indent=1).encode()) > acbf.MAX_SIDECAR:
                raise ValueError('本书分镜校订记录过大')
            atomic_write(book / DRAFT, document)
        return dict(width=width, height=height, frames=frames, revision=revision(frames),
                    saved=key in rows, has_edits=bool(rows))


def _write_frames(archive, entry, page, row, tag='frame'):
    if entry.file_size > MAX_PAGE:
        raise ValueError('原页过大')
    pixels = archive.read(entry)
    if hashlib.sha256(pixels).hexdigest() != row['sha256']:
        raise ValueError('校订所用的原图与原书不一致，请重新绑定')
    with Image.open(BytesIO(pixels)) as picture:
        width, height = oriented_size(picture)
    _validate(row['frames'], width, height)
    for left, top, right, bottom in row['frames']:
        etree.SubElement(page, tag, points=f'{left},{top} {right},{top} {right},{bottom} {left},{bottom}')


def _xml(root):
    xml = etree.tostring(root.getroottree(), encoding='UTF-8', xml_declaration=True)
    if len(xml) > acbf.MAX_XML or sum(1 for _ in root.iter()) > 16000:
        raise ValueError('校订文档超过 ACBF 导入上限')
    return xml


def _document(archive, catalog, fields, rows, publisher):
    entries = [(f'{chapter}/{n}', member) for chapter, _, pages in catalog
               for n, member in enumerate(pages, 1)]
    if rows.keys() - {key for key, _ in entries}:
        raise ValueError('原目录已变化，请重新绑定分镜')
    if publisher:
        _, root = publisher
        prefix = '{' + etree.QName(root).namespace + '}'
        mapped = _publisher_pages(publisher)
        for key, entry in entries:
            if key in rows:
                node = mapped.get(entry.filename)
                if node is None:
                    raise ValueError('出版文档与校订原页无法唯一对应，请重新绑定')
                _write_frames(archive, entry, node, rows[key], prefix + 'frame')
        return _xml(root)

    root = etree.Element('ACBF', nsmap={None: NS})
    meta = etree.SubElement(root, 'meta-data')
    info = etree.SubElement(meta, 'book-info')
    if fields.get('Writer'):
        author = etree.SubElement(info, 'author')
        etree.SubElement(author, 'nickname').text = fields['Writer']
    if fields.get('Title'):
        etree.SubElement(info, 'book-title').text = fields['Title']
    cover = etree.SubElement(info, 'coverpage')
    etree.SubElement(meta, 'publish-info')
    etree.SubElement(meta, 'document-info')
    body = etree.SubElement(root, 'body')
    # A single-leaf edition needs a body page and a cover. Use a thumbnail
    # for its cover so each original has exactly one page binding.
    separate_cover = len(entries) == 1
    if separate_cover:
        if entries[0][1].file_size > MAX_PAGE:
            raise ValueError('原封面过大')
        with Image.open(BytesIO(archive.read(entries[0][1]))) as im:
            if im.width * im.height > 32_000_000:
                raise ValueError('原封面分辨率过大')
            im = ImageOps.exif_transpose(im)
            im.thumbnail((200, 240))
            thumb = BytesIO()
            im.convert('RGB').save(thumb, 'JPEG')
        data = etree.SubElement(root, 'data')
        binary = etree.SubElement(data, 'binary', id='cover', attrib={'content-type': 'image/jpeg'})
        binary.text = base64.b64encode(thumb.getvalue()).decode('ascii')
        etree.SubElement(cover, 'image', href='#cover')
    for index, (key, entry) in enumerate(entries):
        name = entry.filename
        # ACBF Viewer treats a leading 'zip' as a nested archive scheme.
        href = './' + name if name.startswith('zip') else name
        if acbf._image_path(PurePosixPath('.'), href) != name:
            raise ValueError('原图路径无法无损写成 ACBF 引用，请检查原书')
        page = cover if index == 0 and not separate_cover else etree.SubElement(body, 'page')
        etree.SubElement(page, 'image', href=href)
        if key not in rows:
            continue
        _write_frames(archive, entry, page, rows[key])
    return _xml(root)


def export(book, stream):
    from server.imported_file import open_original
    book = Path(book)
    with catalog_change(book):
        rows = _records(book)
    if not rows:
        raise ValueError('请先保存至少一页分镜校订')
    with open_original(book / 'original.cbz', book.name) as verified, ZipFile(verified) as src:
        publisher = _publisher(src)
        fields, catalog, *_ = _archive_catalog(src)
        xml = _document(src, catalog, fields, rows, publisher)
        members = src.infolist()
        descriptor = publisher[0] if publisher else None
        if len(members) + (descriptor is None) > 20000 or sum(i.file_size for i in members if i is not descriptor) + len(xml) > MAX_ARCHIVE:
            raise ValueError('添加分镜后超过 CBZ 导入上限')
        with ZipFile(stream, 'w') as dest:
            dest.comment = src.comment
            for entry in members:
                if entry is descriptor:
                    dest.writestr(copy(entry), xml)
                    continue
                with src.open(entry) as reader, dest.open(copy(entry), 'w') as writer:
                    shutil.copyfileobj(reader, writer, 256 << 10)
            if descriptor is None:
                dest.writestr('reading.acbf', xml, compress_type=ZIP_DEFLATED)
    if stream.tell() > MAX_ARCHIVE:
        raise ValueError('校订副本超过 CBZ 导入上限')


def android_page(directory, page, direction, edit=''):
    result = inspect_page(directory, page, direction, json.loads(edit) if edit else None)
    return json.dumps(result)


def android_export(directory, target):
    with open(target, 'wb') as output:
        export(directory, output)
