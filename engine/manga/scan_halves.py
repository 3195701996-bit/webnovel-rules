"""Two physical reading positions on one immutable CBZ page. Page numbers are one-based."""
import json
import os
import shutil
from copy import deepcopy
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image, ImageOps
from lxml import etree

from engine.app_utils import atomic_write
from engine.txt_catalog import catalog_change
from .half_spreads import _original, read_pairs
from .image_validation import MAX_PAGE, oriented_size
from .local_cbz import MAX_ARCHIVE, _archive_catalog, _metadata_xml, _natural, _page_order

SIDES = ('left', 'right')
RECORD = '.scan-halves.json'


def records(directory):
    try:
        data = json.loads((Path(directory) / RECORD).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or any(
        not key.isascii() or not key.isdecimal() or key != str(int(key)) or int(key) < 1
        or not isinstance(plan, dict) or type(plan.get('seam')) is not int or plan['seam'] < 1
        or plan.get('first') not in SIDES or not isinstance(plan.get('marks'), list)
        or any(side not in SIDES for side in plan['marks']) for key, plan in data.items()
    ):
        raise ValueError('本章扫描分半记录无效')
    return data


def ordered(first):
    return SIDES if first == 'left' else SIDES[::-1]


def crop_file(directory, page, seam, side):
    return Path(directory) / '.scan-halves' / f'{page}-{seam}-{side}.png'


def _source(directory, page):
    if type(page) is not int or page < 1:
        raise ValueError('原页号无效')
    src = _original(Path(directory), page)
    if src is None:
        raise ValueError('原页缺失')
    return src


def inspect_page(directory, page):
    with Image.open(_source(directory, page)) as im:
        width, height = oriented_size(im)
        eligible = width > height and width * height <= 32_000_000 and not getattr(im, 'is_animated', False)
    pairs = read_pairs(Path(directory))
    data = records(directory)
    return dict(width=width, height=height, eligible=eligible and page not in pairs and page - 1 not in pairs,
                plan=data.get(str(page)), marks=[dict(page=int(n), side=side) for n, plan in data.items()
                                                 for side in plan.get('marks', [])])


def _crops(stream, seam):
    with Image.open(stream) as source:
        width, height = oriented_size(source)
        if (getattr(source, 'is_animated', False) or width <= height or width * height > 32_000_000
                or type(seam) is not int or not 0 < seam < width):
            raise ValueError('请选择静态宽图内的分缝像素')
        image = ImageOps.exif_transpose(source)
        if image.mode not in ('RGB', 'RGBA', 'L', 'LA', '1', 'I;16'):
            image = image.convert('RGBA')
        for side, box in zip(SIDES, ((0, 0, seam, height), (seam, 0, width, height))):
            png = BytesIO()
            image.crop(box).save(png, 'PNG')
            if png.tell() > MAX_PAGE:
                raise ValueError('裁图超过单页上限')
            yield side, png.getvalue()


def edit(directory, page, change):
    directory = Path(directory)
    src = _source(directory, page)
    path = directory / RECORD
    # Share the pair lock with the adjacent-leaf editor.
    with catalog_change(directory):
        data = records(directory)
        key = str(page)
        old = data.get(key)
        if old != change.get('previous'):
            raise ValueError('本页的拆分或书签已更改，请重新打开核对')
        action = change.get('action')
        if action == 'split':
            first, seam = change.get('first'), change.get('seam')
            pairs = read_pairs(directory)
            if first not in SIDES or page in pairs or page - 1 in pairs:
                raise ValueError('请选择左右顺序，已拼接的原页须先拆开')
            with TemporaryDirectory(dir=directory, prefix='.scan-staging-') as staging:
                for side, raw in _crops(src, seam):
                    (Path(staging) / side).write_bytes(raw)
                for side in SIDES:
                    target = crop_file(directory, page, seam, side)
                    target.parent.mkdir(exist_ok=True)
                    os.replace(Path(staging) / side, target)
            data[key] = dict(seam=seam, first=first, marks=(old or {}).get('marks', []))
        elif action == 'remove' and old:
            del data[key]
        elif action == 'mark' and old and change.get('side') in SIDES:
            side = change['side']
            if side in old['marks']:
                old['marks'].remove(side)
            else:
                old['marks'].append(side)
        else:
            raise ValueError('当前原页没有可操作的半页')
        atomic_write(path, data)
        if old and (key not in data or data[key]['seam'] != old['seam']):
            for side in SIDES:
                crop_file(directory, page, old['seam'], side).unlink(missing_ok=True)


def project(directory, manifest):
    data = records(directory)
    if not data:
        return manifest
    images, numbers, wide = [], [], []
    for slot, (img, page) in enumerate(zip(manifest['images'], manifest['page_numbers'])):
        plan = data.get(str(page))
        if plan and not img.get('joined_first'):
            for side in ordered(plan['first']):
                url = img['url'].split('/img/')[0] + f"/scan-half/{page}/{plan['seam']}/{side}"
                wide.append(len(images))  # each half gets its own stop even in two-page mode
                images.append(dict(local=True, scan_side=side, url=url))
                numbers.append(page)
        else:
            if slot in manifest['double_pages']:
                wide.append(len(images))
            images.append(img)
            numbers.append(page)
    return dict(images=images, page_numbers=numbers, double_pages=wide, count=len(images))


def export(directory, out):
    """A derived image edition with chapter folders and remapped ComicInfo page indices."""
    from server.imported_file import open_original

    directory = Path(directory)
    with open_original(directory / 'original.cbz', directory.name) as original, ZipFile(original) as src:
        _, catalog, _, _, meta = _archive_catalog(src)
        root = _metadata_xml(src, meta) if meta else etree.Element('ComicInfo')
        if root.getroottree().docinfo.doctype:
            raise ValueError('暂不支持带 DTD 的 ComicInfo.xml')
        ns = root.tag.removesuffix('ComicInfo')
        pages = root.find(ns + 'Pages')
        if pages is None:
            pages = etree.SubElement(root, ns + 'Pages')
        attrs = {}
        for node in pages.findall(ns + 'Page'):
            attrs[int(node.get('Image'))] = node
            pages.remove(node)
        images = sorted((entry for _, _, entries in catalog for entry in entries), key=_page_order)
        old_index = {e: i for i, e in enumerate(images)}
        jobs = []
        for chapter, _, entries in catalog:
            plans = records(directory / chapter)
            for n, entry in enumerate(entries, 1):
                name = PurePosixPath(entry.filename.replace(chr(92), '/'))
                plan = plans.get(str(n))
                for seq, side in enumerate(ordered(plan['first']) if plan else [None]):
                    suffix = '.png' if side else name.suffix
                    path = name.with_name(f'{n:06d}-{seq + 1}{suffix}')
                    jobs.append((str(path), entry, plan, side, seq))
        # Natural filename order is the importer's global ComicInfo order, including nested folders.
        jobs.sort(key=lambda j: _natural(j[0]))
        if len(jobs) >= 20000:
            raise ValueError('派生 CBZ 超出条目限制')
        with ZipFile(out, 'w') as dest:
            dest.comment = src.comment
            cached, crops = None, {}
            for index, (name, entry, plan, side, seq) in enumerate(jobs):
                if side:
                    if cached != entry:
                        with src.open(entry) as reader:
                            crops = dict(_crops(BytesIO(reader.read()), plan['seam']))
                        cached = entry
                    dest.writestr(name, crops[side])
                else:
                    with src.open(entry) as reader, dest.open(name, 'w') as writer:
                        shutil.copyfileobj(reader, writer, 256 * 1024)
                if out.tell() > MAX_ARCHIVE:
                    raise ValueError('派生 CBZ 超过导入容量上限')
                old = attrs.get(old_index[entry])
                node = deepcopy(old) if old is not None and not seq else etree.Element(ns + 'Page')
                node.set('Image', str(index))
                if side:
                    node.set('DoublePage', 'false')
                    for key in ('ImageWidth', 'ImageHeight', 'ImageSize'):
                        node.attrib.pop(key, None)
                pages.append(node)
            count = root.find(ns + 'PageCount')
            if count is not None:
                count.text = str(len(jobs))
            xml = etree.tostring(root, encoding='UTF-8', xml_declaration=True)
            if len(xml) > 2 << 20:
                raise ValueError('派生 ComicInfo 超过容量上限')
            dest.writestr('ComicInfo.xml', xml)
        if out.tell() > MAX_ARCHIVE:
            raise ValueError('派生 CBZ 超过导入容量上限')


def android_edit(directory, page, body):
    edit(directory, page, json.loads(body))


def android_inspect(directory, page):
    return json.dumps(inspect_page(directory, page))


def android_export(directory, filename):
    with open(filename, 'wb') as out:
        export(directory, out)
