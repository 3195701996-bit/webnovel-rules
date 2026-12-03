"""Read optional publisher frames and text from a CBZ, without resolving resources."""
import json
import re
import zlib
from pathlib import PurePosixPath
from urllib.parse import unquote
from zipfile import BadZipFile

from lxml import etree

NAMESPACES = {'http://www.acbf.info/xml/acbf/1.1', 'http://www.acbf.info/xml/acbf/1.2',
              'http://www.fictionbook-lib.org/xml/acbf/1.0'}
MAX_XML = 1 << 20
MAX_SIDECAR = 4 << 20
FILENAME = '.acbf.json'


def _image_path(folder, href):
    # Never interpret a URI as a local path, or resolve a reference outside the package.
    name = unquote(href)
    if not name or any(c in name for c in ':?#\\\x00') or name.startswith('/'):
        return None
    path = PurePosixPath(name)
    if any(part.startswith('.') for part in path.parts):
        return None
    return str(folder / path)


def read_document(archive):
    docs = [i for i in archive.infolist() if i.filename.lower().endswith('.acbf')
            and not any(p.startswith('.') or p.casefold() == '__macosx' for p in PurePosixPath(i.filename).parts)]
    if not docs:
        return None
    empty = ({}, {}, '')
    if len(docs) != 1 or docs[0].file_size > MAX_XML or docs[0].compress_size > MAX_XML:
        return empty
    try:
        parser = etree.XMLParser(load_dtd=False, resolve_entities=False, no_network=True,
                                 remove_comments=True, remove_pis=True)
        root = etree.fromstring(archive.read(docs[0]), parser)
    except (etree.XMLSyntaxError, BadZipFile, NotImplementedError, EOFError, zlib.error):
        return empty
    ns = etree.QName(root).namespace
    if ns not in NAMESPACES or root.tag != '{%s}ACBF' % ns or root.getroottree().docinfo.doctype:
        return empty
    if sum(1 for _ in root.iter()) > 16000:
        return empty
    tag = '{%s}' % ns
    info = root.find(tag + 'meta-data/' + tag + 'book-info')
    direction = '' if info is None else (info.findtext(tag + 'reading-direction') or '').strip().lower()
    langs = {}

    def language(node):
        lang = node.get('lang', '').lower()
        return lang if len(lang) <= 63 and re.fullmatch(r'[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*', lang) else ''
    if info is not None:
        for node in info.findall(tag + 'languages/' + tag + 'text-layer'):
            lang = language(node)
            if lang and lang not in langs and len(langs) < 32:
                langs[lang] = node.get('show', 'true').lower() not in ('false', '0')
    pages = {}
    rows = root.findall(tag + 'body/' + tag + 'page')
    if info is not None:
        rows = info.findall(tag + 'coverpage') + rows
    for page in rows:
        image = page.find(tag + 'image')
        if image is None:
            continue
        path = _image_path(PurePosixPath(docs[0].filename).parent, image.get('href', ''))
        if path is None:
            continue
        # CBZ slots identify an image by its member name. Duplicate bindings are ambiguous.
        pages[path] = None if path in pages else page
        for layer in page.iterfind(tag + 'text-layer'):
            lang = language(layer)
            if lang and lang not in langs and len(langs) < 32:
                langs[lang] = True
    return pages, langs, direction if direction in ('rtl', 'ltr') else ''


def _turn(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _polygon(node, width, height):
    raw = node.get('points', '')
    if len(raw) > 1024:
        return None
    parts = raw.split()
    if not 3 <= len(parts) <= 48:
        return None
    points = []
    for part in parts:
        if not re.fullmatch(r'[0-9]{1,7},[0-9]{1,7}', part):
            return None
        x, y = map(int, part.split(','))
        if x > width or y > height:
            return None
        points.append((x, y))
    # Adjacent edges may meet at their shared vertex. All other edges must be disjoint.
    if points[0] == points[-1]:
        points.pop()
    if len(points) < 3 or len(set(points)) != len(points):
        return None
    edges = list(zip(points, points[1:] + points[:1]))
    for i, (a, b) in enumerate(edges):
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            c, d = edges[j]
            if (max(a[0], b[0]) >= min(c[0], d[0]) and max(c[0], d[0]) >= min(a[0], b[0])
                    and max(a[1], b[1]) >= min(c[1], d[1]) and max(c[1], d[1]) >= min(a[1], b[1])
                    and _turn(a, b, c) * _turn(a, b, d) <= 0 and _turn(c, d, a) * _turn(c, d, b) <= 0):
                return None
    if not sum(x * v - y * u for (x, y), (u, v) in edges):
        return None
    return points


def _region(points, w, h):
    xs, ys = zip(*points)
    return dict(x=min(xs)/w, y=min(ys)/h, w=(max(xs)-min(xs))/w, h=(max(ys)-min(ys))/h,
                points=[[round(x/w, 7), round(y/h, 7)] for x, y in points])


def page_data(document, entry, size):
    pages, langs, _ = document
    page = pages.get(str(PurePosixPath(entry.filename.replace('\\', '/'))))
    if page is None or min(size) <= 0:
        return {}
    tag = '{%s}' % etree.QName(page).namespace
    frames = page.findall(tag + 'frame')
    polys = [_polygon(n, *size) for n in frames] if len(frames) <= 64 else []
    boxes = [_region(poly, *size) for poly in polys] if all(polys) else []
    layers = {}
    for layer in page.iterfind(tag + 'text-layer'):
        lang = layer.get('lang', '').lower()
        if lang not in langs or lang in layers:
            continue
        areas = layer.findall(tag + 'text-area')
        if len(areas) > 64:
            continue
        rows = []
        for area in areas:
            poly = _polygon(area, *size)
            if not poly:
                continue
            text = '\n'.join(''.join(p.itertext()).strip() for p in area.iterfind(tag + 'p')).strip()
            if not text or len(text) > 4096:
                continue
            box = _region(poly, *size)
            color = area.get('bgcolor', layer.get('bgcolor', '#ffffff'))
            rows.append(dict(**box, text=text, overlay=langs[lang],
                             bg=color if re.fullmatch('#[0-9A-Fa-f]{6}', color) else '#ffffff',
                             transparent=area.get('transparent', '').lower() in ('1', 'true'),
                             inverted=area.get('inverted', '').lower() in ('1', 'true')))
        if rows:
            layers[lang] = rows
    return dict(frames=boxes, layers=layers)


def save_chapter(directory, langs, pages):
    payload = json.dumps(dict(languages=list(langs), pages=pages), ensure_ascii=False, separators=(',', ':'))
    if len(payload.encode()) > MAX_SIDECAR:
        payload = '{"languages":[],"pages":{}}'
    (directory / FILENAME).write_text(payload, encoding='utf-8')


def chapter_data(directory):
    path = directory / FILENAME
    try:
        if path.is_symlink() or path.stat().st_size > MAX_SIDECAR:
            return {}
        book = json.loads(path.read_text(encoding='utf-8'))
        return book if isinstance(book, dict) else {}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        return {}
