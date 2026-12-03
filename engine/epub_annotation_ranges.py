"""Translate original XHTML text-node offsets (UTF-16) to native EPUB paragraph ranges."""
import re
from bisect import bisect_right
from pathlib import PurePosixPath
from zipfile import ZipFile

from . import epub_import as epub
from . import novel_locations as loc


def _path(steps):
    return "".join(f"/{step}" for step in steps)


def _element_steps(node):
    steps = []
    for parent in node.iterancestors():
        siblings = [child for child in parent if isinstance(child.tag, str)]
        steps.append(2 * (siblings.index(node) + 1))
        node = parent
    return tuple(reversed(steps))


_STEP = re.compile(r"/([0-9]+)(?:\[([\w.:-]+)\])?")


def _checked_path(value, ids):
    """Validate ID assertions against the original EPUB before trusting numeric steps."""
    path = ()
    offset = 0
    for step in _STEP.finditer(value):
        if step.start() != offset:
            return None
        offset = step.end()
        path += (int(step[1]),)
        if step[2] and step[2] not in ids.get(path, ()):
            return None
    return path if path and offset == len(value) else None


class Document:
    def __init__(self, root, ref):
        steps = _element_steps(ref)
        self.spine = _path(steps)
        self.spine_steps = steps
        self.spine_ids = {}
        for ancestor in (ref, *ref.iterancestors()):
            self.spine_ids[steps] = (ancestor.get("id"), ancestor.get("idref"))
            steps = steps[:-1]
        self.ids = {}
        self.runs = []
        self.nodes = {}
        self.offsets = []
        self.paths = {}
        self.size = 0
        self.pending = []
        self.rows = []

        def record(owner, tail, path):
            text = owner.tail if tail else owner.text
            if text:
                self.nodes[owner, tail] = self.size
                self.offsets.append(self.size)
                self.runs.append((path, text))
                self.paths.setdefault(path, self.size)
                self.size += len(text)

        def visit(node, path):
            if ident := node.get("id") or node.get("{http://www.w3.org/XML/1998/namespace}id"):
                self.ids[path] = (ident,)
            record(node, False, path + (1,))
            count = 0
            for child in node:
                if isinstance(child.tag, str):
                    count += 2
                    visit(child, path + (count,))
                record(child, True, path + (count + 1,))

        visit(root, ())
        self.raw = "".join(text for _, text in self.runs)

    def append(self, node, tail):
        text = node.tail if tail else node.text
        self.pending.append((self.nodes[node, tail], text))

    def flush(self, value):
        if value:
            # Each word maps directly into the DOM. A collapsed space spans the
            # complete original gap, including whitespace split by inline tags.
            spans = []
            at = 0
            needs_space = False
            for base, part in self.pending:
                for token in re.finditer(r"\S+|\s+", part):
                    if token.group().isspace():
                        needs_space = bool(spans)
                        continue
                    start, end = base + token.start(), base + token.end()
                    if needs_space:
                        spans.append((at, at + 1, spans[-1][3], start))
                        at += 1
                        needs_space = False
                    length = end - start
                    spans.append((at, at + length, start, end))
                    at += length
            self.rows.append((value, spans))
        self.pending.clear()

    def endpoint(self, offset, end):
        i = bisect_right(self.offsets, offset - int(end)) - 1
        path = self.runs[i][0]
        original = self.raw[self.paths[path]:offset]
        return _path(path) + ":" + str(len(original.encode("utf-16-le")) // 2)

    def cfi(self, a, b):
        left = self.endpoint(a, False).split("/")[1:]
        right = self.endpoint(b, True).split("/")[1:]
        common = []
        while len(left) > 1 and len(right) > 1 and left[0] == right[0]:
            common.append(left.pop(0))
            right.pop(0)
        return f"epubcfi({self.spine}!{_path(common)},{_path(left)},{_path(right)})"

    def decode(self, endpoint):
        path, sep, units = endpoint.rpartition(":")
        if not sep or not re.fullmatch(r"[0-9]+", units):
            return None
        steps = _checked_path(path, self.ids)
        start = self.paths.get(steps)
        if start is None:
            return None
        i = bisect_right(self.offsets, start) - 1
        limit = start
        while i < len(self.runs) and self.runs[i][0] == steps:
            limit += len(self.runs[i][1])
            i += 1
        units = int(units) * 2
        data = self.raw[start:limit].encode("utf-16-le")
        if units > len(data):
            return None
        try:
            return start + len(data[:units].decode("utf-16-le"))
        except UnicodeError:
            return None

    def resolve_cfi(self, value):
        if not value.startswith("epubcfi(") or not value.endswith(")"):
            return None
        spine, sep, rest = value[8:-1].partition("!")
        if not sep or _checked_path(spine, self.spine_ids) != self.spine_steps:
            return None
        pieces = rest.split(",")
        if len(pieces) != 3:
            return None
        a, b = (self.decode(pieces[0] + p) for p in pieces[1:])
        return (a, b) if a is not None and b is not None and a < b else None


class Section:
    def __init__(self, doc, url, rows):
        self.doc, self.url, self.rows = doc, url, rows
        visible = [row for row in rows if row and row[1]]
        self.raw_start = visible[0][1][0][2] if visible else 0
        self.raw_end = visible[-1][1][-1][3] if visible else 0

    def original(self, point, end):
        index, offset = point["paragraph"], point["offset"]
        if not 0 <= index < len(self.rows) or not self.rows[index]:
            return None
        line, spans = self.rows[index]
        if not 0 <= offset <= len(line):
            return None
        for a, b, left, right in spans:
            if (a < offset <= b if end else a <= offset < b):
                return right if offset == b else left + offset - a
        return None

    def native(self, raw, end):
        for i, row in enumerate(self.rows):
            if not row:
                continue
            for a, b, left, right in row[1]:
                if (left < raw <= right if end else left <= raw < right):
                    if right - left != b - a and raw not in (left, right):
                        return None
                    return {"paragraph": i, "offset": b if raw == right else a + raw - left}
        return None

    def selection(self, a, b):
        start, end = self.native(a, False), self.native(b, True)
        if not start or not end:
            return None
        rows = self.rows[start["paragraph"]:end["paragraph"] + 1]
        if not all(rows):
            return None
        lines = [row[0] for row in rows]
        lines[-1] = lines[-1][:end["offset"]]
        lines[0] = lines[0][start["offset"]:]
        return start, end, "\n".join(lines)


def sections(original, identity):
    with ZipFile(original) as archive:
        _, opf, manifest = epub._package(archive)
        spine = opf.find("{*}spine")
        toc, _ = epub._navigation(archive, manifest, spine)
        index = 0
        for ref in spine.findall("{*}itemref"):
            path, kind, _ = manifest[ref.get("idref")]
            if kind.startswith("image/") and kind != "image/svg+xml":
                index += 1
                continue
            root = epub._xml(archive, path, html=True)
            doc = Document(root, ref)
            groups = epub._sections(root, toc.get(path, {}), PurePosixPath(path).stem, lambda *_: {}, set(), ranges=doc)
            offset = 0
            for title, blocks, _ in groups:
                index += 1
                rows = doc.rows[offset:offset + len(blocks)]
                offset += len(blocks)
                if rows and rows[0] and loc.is_chapter_heading(rows[0][0], title):
                    rows = rows[1:]
                yield Section(doc, f"urn:webnovel:local:{identity}:{index}", rows)
