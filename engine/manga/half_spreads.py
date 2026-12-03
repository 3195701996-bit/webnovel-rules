"""Display-only joins for adjacent leaves of an immutable imported CBZ."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from engine.app_utils import atomic_write
from engine.txt_catalog import catalog_change


def read_pairs(directory):
    try:
        data = json.loads((directory / '.half-spreads.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError('本章拼接记录损坏')
    pairs = {int(k): v for k, v in data.items()}
    if any(n < 1 or side not in ('left', 'right') or n + 1 in pairs for n, side in pairs.items()):
        raise ValueError('本章拼接记录无效')
    return pairs


def joined_file(directory, first, side):
    return directory / '.half-spreads' / f'{first}-{side}.png'


def _original(directory, number):
    from .local_cbz import PAGE_TYPES
    return next((f for f in directory.glob(f'{number - 1:04d}.*') if f.suffix in PAGE_TYPES), None)


def _render(directory, first, side, target):
    from contextlib import ExitStack
    from PIL import Image, ImageOps
    from .image_validation import MAX_PAGE
    with ExitStack() as stack:
        pages = []
        for number in (first, first + 1):
            src = _original(directory, number)
            if not src:
                raise ValueError('原页缺失，请检查本地漫画')
            im = stack.enter_context(Image.open(src))
            if im.width * im.height > 12_000_000 or getattr(im, 'is_animated', False):
                raise ValueError('仅支持每张不超过 1200 万像素的静态半页')
            pages.append(ImageOps.exif_transpose(im).convert('RGBA'))
        if side == 'right':
            pages.reverse()
        height = min(p.height for p in pages)
        widths = [max(1, round(p.width * height / p.height)) for p in pages]
        canvas = Image.new('RGBA', (sum(widths), height))
        left = 0
        for im, width in zip(pages, widths):
            canvas.paste(im.resize((width, height), Image.Resampling.LANCZOS) if im.height != height else im, (left, 0))
            left += width
        target.parent.mkdir(exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            try:
                canvas.save(tmp, format='PNG')
                if tmp.tell() > MAX_PAGE:
                    raise ValueError('拼接后超过单页上限')
                tmp.flush()
                os.replace(tmp.name, target)
            finally:
                Path(tmp.name).unlink(missing_ok=True)


def set_pair(directory, count, first, side, previous):
    if type(first) is not int or not 1 <= first < count or side not in ('left', 'right', 'remove'):
        raise ValueError('请选择本章内连续的两张原页')
    directory = Path(directory)
    path = directory / '.half-spreads.json'
    with catalog_change(directory):
        pairs = read_pairs(directory)
        if pairs.get(first) != previous:
            raise ValueError('这两页的拼接已更改，请重新打开后核对')
        if side == 'remove':
            pairs.pop(first, None)
        else:
            if first - 1 in pairs or first + 1 in pairs:
                raise ValueError('所选原页已用于另一组拼接，请先拆开')
            from .scan_halves import records
            splits = records(directory)
            if str(first) in splits or str(first + 1) in splits:
                raise ValueError('所选原页已拆分，请先取消分半')
            target = joined_file(directory, first, side)
            if not target.is_file():
                _render(directory, first, side, target)
            pairs[first] = side
        atomic_write(path, pairs)


def project(directory, count, wide, image_url):
    pairs = read_pairs(directory)
    wide = set(wide)
    entries, numbers, spreads = [], [], []
    for n in range(1, count + 1):
        if n - 1 in pairs:
            continue
        entry = {'local': True, 'url': image_url(n - 1)}
        if n in pairs:
            side = pairs[n]
            entry.update(url=entry['url'].split('/img/')[0] + f'/half-spread/{n}/{side}',
                         joined_first=n, first_side=side)
        if n in pairs or n - 1 in wide:
            spreads.append(len(entries))
        entries.append(entry)
        numbers.append(n)
    return dict(images=entries, page_numbers=numbers, double_pages=spreads, count=len(entries))


def portable_leaves(images, catalog, directory, root):
    """Map source entries and ComicInfo references to a portable joined edition."""
    from copy import copy
    from pathlib import PurePosixPath
    from .local_cbz import _page_order
    pairs = {key: read_pairs(directory / key) for key, _, _ in catalog}
    if not any(pairs.values()):
        return {}, {}, set()
    names, replacements, removed, aliases = {}, {}, set(), {}
    for key, _, entries in catalog:
        for number, entry in enumerate(entries, 1):
            if number - 1 in pairs[key]:
                removed.add(entry)
                aliases[entry] = entries[number - 2]
                continue
            name = PurePosixPath(entry.filename.replace(chr(92), '/'))
            ext = name.suffix
            if number in pairs[key]:
                replacements[entry] = joined_file(directory / key, number, pairs[key][number])
                ext = '.png'
            target = copy(entry)
            target.filename = str(name.with_name(f'{number:06d}{ext}'))
            names[entry] = target
    order = sorted(names, key=lambda entry: _page_order(names[entry]))
    numbers = {entry: i for i, entry in enumerate(order)}
    pages = root.find('{*}Pages')
    # _marked_xml has already populated every image, including inferred intact spreads.
    records = {int(p.get('Image')): p for p in pages.findall('{*}Page')}
    old_numbers = {entry: i for i, entry in enumerate(images)}
    for i, entry in enumerate(images):
        node = records[i]
        if entry in aliases:
            first = records[old_numbers[aliases[entry]]]
            if node.get('Bookmark'):
                first.set('Bookmark', ' / '.join(filter(None, (first.get('Bookmark'), node.get('Bookmark')))))
            if node.get('Type') == 'FrontCover':
                first.set('Type', 'FrontCover')
            pages.remove(node)
            continue
        node.set('Image', str(numbers[entry]))
        if entry in replacements:
            node.set('DoublePage', 'true')
            for key in ('ImageWidth', 'ImageHeight', 'ImageSize'):
                node.attrib.pop(key, None)
    count_node = root.find('{*}PageCount')
    if count_node is not None:
        count_node.text = str(len(names))
    return names, replacements, removed
