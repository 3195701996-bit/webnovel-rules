"""Render a verified edition's static publication documents and local note targets."""
import base64
import hashlib
import os
import re
import threading
from bisect import bisect_right
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

from lxml import etree

from . import epub_import as epub
from . import publisher_css
from .app_utils import file_fingerprint
from .epub_assets import MEDIA_TYPES, asset_path, raster_info

_HTML = {"application/xhtml+xml", "text/html", "image/svg+xml"}
_ALLOWED = {
    "p", "div", "span", "section", "article", "aside", "address", "header", "footer", "blockquote", "figure", "figcaption",
    "h1", "h2", "h3", "h4", "h5", "h6", "em", "strong", "b", "i", "u", "s", "q", "cite", "sub", "sup", "small", "code", "pre", "kbd", "samp", "abbr",
    "ruby", "rt", "rp", "rb", "rtc", "bdi", "bdo", "mark", "time", "a", "ol", "ul", "li", "dl", "dt", "dd", "table", "caption", "thead", "tbody",
    "tfoot", "tr", "th", "td", "colgroup", "col", "br", "hr", "img",
}
_DROP = {"script", "style", "head", "base", "link", "meta", "template", "noscript", "iframe",
         "object", "embed", "form", "input", "audio", "video", "source", "foreignobject"}
_DOC_ROLES = {"pagebreak", "noteref", "footnote", "endnote", "endnotes", "backlink", "chapter",
              "appendix", "bibliography", "glossary", "preface", "epigraph", "dedication", "toc"}
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _id(prefix, text):
    return prefix + hashlib.sha256(text.encode()).hexdigest()[:32]


def anchor_id(name):
    return _id("a", name) if name else ""


class ChapterMap:
    """Extend import-order coordinates only as far as the requested chapter or document."""
    def __init__(self, entries, toc, encrypted):
        self.entries = entries
        self.toc = toc
        self.encrypted = encrypted
        self.lock = threading.Lock()
        self.rows = []
        self.ends = []
        self.next_entry = 0
        self.last_entry = {entry[0]: i for i, entry in enumerate(entries) if entry}

    def through(self, archive, *, index=None, member=None):
        last = self.last_entry.get(member, -1)
        with self.lock:
            while self.next_entry < len(self.entries) and (
                (index is not None and len(self.rows) <= index) or self.next_entry <= last
            ):
                entry = self.entries[self.next_entry]
                if not entry:
                    raise ValueError("原书阅读顺序缺少文档")
                path = entry[0]
                starts = []
                sections = epub._spine_sections(archive, entry, self.toc.get(path, {}), len(self.rows) + 1,
                                                set(), None, {}, self.encrypted, starts)
                self.rows.extend((path, anchor_id(fragment), title)
                                 for fragment, (title, _, _) in zip(starts, sections, strict=True))
                self.ends.append(len(self.rows))
                self.next_entry += 1
            return list(self.rows)

    def source_for(self, archive, index):
        self.through(archive, index=index)
        with self.lock:
            spine_index = bisect_right(self.ends, index)
            if spine_index >= len(self.ends):
                raise ValueError("所选章节在原书中已缺失")
            start = self.ends[spine_index - 1] if spine_index else 0
            return self.entries[spine_index], start


@lru_cache(maxsize=8)
def _index(path, digest, stamp):
    with epub._verified_archive(path, digest, "出版版式") as archive:
        _, package, manifest = epub._package(archive)
        spine = package.find("{*}spine")
        toc, _ = epub._navigation(archive, manifest, spine)
        encrypted = epub._encrypted_members(archive)
        types = {member: kind for member, kind, _ in manifest.values() if member and member not in encrypted}
        docs = {_id("d", digest + "/" + path): path for path, typ in types.items()
                if typ in _HTML or typ in MEDIA_TYPES.values()}
        chapters = ChapterMap([manifest.get(item.get("idref")) for item in spine.findall("{*}itemref")],
                              toc, encrypted)
    if file_fingerprint(path.stat()) != stamp:
        raise ValueError("原文件已变化，请重新打开")
    return types, docs, chapters


def _names(node):
    vals = {node.get("id"), node.get("{http://www.w3.org/XML/1998/namespace}id")}
    if epub._name(node) == "a":
        vals.add(node.get("name"))
    return sorted(v for v in vals if v)


def _semantics(node):
    return (node.get("{http://www.idpf.org/2007/ops}type", "") + " " +
            node.get("epub:type", "") + " " + node.get("role", "")).split()


def _optional_link(member, ref):
    try:
        return epub._link(member, ref)
    except ValueError:
        return None, ""


def _image(archive, member, ref, types, encrypted, directory):
    if ref.lower().startswith("data:"):
        header, _, body = ref.partition(",")
        mime, _, encoding = header[5:].lower().partition(";")
        if mime not in MEDIA_TYPES.values() or encoding != "base64":
            return ""
        raw = base64.b64decode("".join(body.split()), validate=True)
    else:
        target, _ = _optional_link(member, ref)
        if not target or target in encrypted:
            return ""
        mime = types.get(target)
        if mime is None:
            # Older imports also retained raster illustrations omitted from the manifest.
            suffix = Path(target).suffix.lower().lstrip(".")
            mime = MEDIA_TYPES.get("jpg" if suffix == "jpeg" else suffix)
        if mime not in MEDIA_TYPES.values():
            return ""
        raw = epub._read(archive, target, 48 << 20)
    name = hashlib.sha256(raw).hexdigest()
    extension = next(ext for ext, media in MEDIA_TYPES.items() if media == mime)
    filename = name + "." + extension
    path = asset_path(directory, filename)
    if not path.is_file():
        # Notes outside the spine can contain illustrations absent from the text import.
        if raster_info(raw, "原书插图")[0] != filename:
            raise ValueError("原书插图类型与清单不一致")
        from .manga.downloader import atomic_write_image
        path.parent.mkdir(exist_ok=True)
        atomic_write_image(str(path), raw)
    return f"/api/books/{quote(directory.name, safe='')}/assets/{filename}"


def _render(archive, member, digest, types, docs, encrypted, directory, *, structure_only=False):
    if types[member] in MEDIA_TYPES.values():
        image = etree.Element("img", alt="原书插图", src=_image(archive, member, "", types, encrypted, directory))
        return etree.tostring(image, method="html", encoding="unicode"), "", set(), {}
    root = epub._xml(archive, member, html=True)
    body = next(iter(root.xpath('//*[local-name()="body"]')), root)
    counts = Counter(name for node in root.iter() for name in _names(node))
    anchors, images, targets = set(), {}, {}
    members = set(docs.values())
    styles, css_bytes = [], 0
    for element in (() if structure_only else root.iter()):
        tag = epub._name(element)
        if tag == "style":
            source = element.text or ""
        elif tag == "link" and "stylesheet" in element.get("rel", "").lower().split():
            target, _ = _optional_link(member, element.get("href", ""))
            if types.get(target) != "text/css":
                continue
            try:
                source = epub._read(archive, target, 1 << 20)
            except ValueError:
                continue
        else:
            continue
        css_bytes += len(source)
        if css_bytes > 2 << 20:
            raise ValueError("原书样式表过大")
        styles.append(publisher_css.stylesheet(source, anchor_id))

    def walk(node):
        tag = epub._name(node)
        if not tag or tag in _DROP:
            return None
        picture = tag in {"img", "image"}
        out = etree.Element("img" if picture else tag if tag in _ALLOWED else "div" if node is body else "span")
        classes = node.get("class", "").split()
        if node is body:
            classes.append("epub-body")
        if classes:
            out.set("class", " ".join(classes))
        names = _names(node)
        if node is body and root is not body:
            names += _names(root)
        for name in names:
            if counts[name] == 1:
                aid = anchor_id(name)
                if out.get("id"):
                    etree.SubElement(out, "span", id=aid)
                else:
                    out.set("id", aid)
                anchors.add(aid)
        for attr in ("dir", "title", "aria-label", "colspan", "rowspan", "start", "scope"):
            if node.get(attr):
                out.set(attr, node.get(attr))
        lang = node.get("lang") or node.get(_XML_LANG)
        if not lang and node is body:
            lang = root.get("lang") or root.get(_XML_LANG)
        if lang:
            out.set("lang", lang)
        roles = _semantics(node)
        for role in roles:
            name = role.removeprefix("doc-")
            if name in _DOC_ROLES:
                out.set("role", "doc-" + name)
                break
        if node.get("hidden") is not None:
            out.set("hidden", "")
        if node.get("style"):
            out.set("style", publisher_css.declarations(node.get("style")))
        if tag == "a" and node.get("href"):
            target, frag = _optional_link(member, node.get("href"))
            if target in members:
                kind = "link"
                if "noteref" in roles or "doc-noteref" in roles:
                    kind = "note"
                elif "backlink" in roles or "doc-backlink" in roles:
                    kind = "backlink"
                out.attrib.update({"href": "#", "data-document": _id("d", digest + "/" + target),
                                   "data-anchor": anchor_id(frag), "data-kind": kind})
        if picture:
            ref = node.get("src") or node.get("href") or node.get("{http://www.w3.org/1999/xlink}href")
            out.set("alt", node.get("alt", ""))
            if ref and not structure_only:
                if ref not in images:
                    try:
                        images[ref] = _image(archive, member, ref, types, encrypted, directory)
                    except ValueError:
                        # A missing optional note illustration shouldn't hide its explanation.
                        images[ref] = ""
                if images[ref]:
                    out.set("src", images[ref])
            return out
        out.text = node.text
        for child in node:
            safe = walk(child)
            if safe is not None:
                out.append(safe)
            if child.tail:
                if len(out):
                    out[-1].tail = (out[-1].tail or "") + child.tail
                else:
                    out.text = (out.text or "") + child.tail
        return out

    tree = walk(body)
    # A fragment belongs to the nearest preceding chapter in this spine document.
    for position, node in enumerate(tree.iter()):
        if node.get("id"):
            targets[node.get("id")] = position
    return etree.tostring(tree, method="html", encoding="unicode"), "\n".join(styles), anchors, targets


@contextmanager
def open_publication(directory, saved):
    directory = Path(directory)
    original = directory / "original.epub"
    imported = saved.get("local_import") or {}
    digest = imported.get("sha256") or ""
    if imported.get("format") != "epub" or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise FileNotFoundError("此作品没有已导入的 EPUB 原件")
    if directory.is_symlink() or original.is_symlink() or not original.is_file():
        raise FileNotFoundError("EPUB 原件缺失")
    stamp = file_fingerprint(original.stat())
    types, docs, chapter_map = _index(original, digest, stamp)
    with original.open("rb") as stream, ZipFile(stream) as archive:
        if file_fingerprint(os.fstat(stream.fileno())) != stamp:
            raise ValueError("原文件已变化，请重新打开")
        yield archive, digest, types, docs, chapter_map
        if file_fingerprint(os.fstat(stream.fileno())) != stamp:
            raise ValueError("原文件已变化，请重新打开")


def page(directory, saved, chapter_url, document, anchor):
    directory = Path(directory)
    saved_urls = Counter(row.get("url") for row in saved.get("chapters", ()) if isinstance(row, dict))
    with open_publication(directory, saved) as (archive, digest, types, docs, chapter_map):
        prefix = f"urn:webnovel:local:{digest}:"
        if chapter_url:
            number = chapter_url.removeprefix(prefix)
            if not chapter_url.startswith(prefix) or not re.fullmatch(r"[1-9][0-9]{0,7}", number):
                raise ValueError("所选章节与原书版本不一致")
            idx = int(number) - 1
            if saved_urls[chapter_url] != 1:
                raise ValueError("所选章节已变化")
            chapters = chapter_map.through(archive, index=idx)
            if idx >= len(chapters):
                raise ValueError("所选章节在原书中已缺失")
            member, anchor, title = chapters[idx]
            document = _id("d", digest + "/" + member)
        else:
            member = docs.get(document)
            if member is None:
                raise ValueError("所选文档与原书版本不一致")
            chapters = chapter_map.through(archive, member=member)
            title = ""
        html, css, anchors, positions = _render(archive, member, digest, types, docs, chapter_map.encrypted, directory)
    if anchor and anchor not in anchors:
        raise ValueError("目标锚点缺失或重名，请返回原处")
    if not chapter_url:
        candidates = [(positions.get(start, -1), i, name) for i, (path, start, name) in enumerate(chapters, 1)
                      if path == member and (not start or start in positions)
                      and (not anchor or positions.get(start, -1) <= positions[anchor])]
        if candidates:
            _, index, title = max(candidates) if anchor else min(candidates)
            resolved = prefix + str(index)
            if saved_urls[resolved] == 1:
                chapter_url = resolved
    return {"document": document, "anchor": anchor, "title": title or saved.get("book", {}).get("name", ""),
            "html": html, "css": css, "chapter_url": chapter_url}
