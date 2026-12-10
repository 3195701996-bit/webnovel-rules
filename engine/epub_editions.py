"""Compare portable EPUB editions using source identity, never chapter numbers or titles."""

import hashlib
import json
import re
import uuid
import zlib
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from typing import NamedTuple
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from .epub_export import _xml

MANIFEST = "META-INF/webnovel-edition.json"
UPLOAD_LIMIT = 128 << 20
_MANIFEST_LIMIT = 12 << 20
_MAX_CHAPTERS = 25000


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def inventory(archive):
    return {
        i.filename: [i.file_size, i.CRC]
        for i in archive.infolist()
        if i.filename != MANIFEST
    }


def is_digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


class EditionConflict(ValueError):
    pass


def _verified_package(archive, key):
    from .epub_import import _xml as read_xml

    if "EPUB/package.opf" not in archive.namelist():
        raise ValueError("此文件不是本应用导出的阅读版 EPUB。")
    package = read_xml(archive, "EPUB/package.opf")
    ids = package.xpath('//*[local-name()="identifier" and @id="book-id"]/text()')
    expected = uuid.uuid5(uuid.NAMESPACE_URL, "urn:webnovel-rules:book:" + key)
    if ids != ["urn:uuid:" + str(expected)]:
        raise EditionConflict("所选 EPUB 的书籍标识不一致。")
    return package


def _legacy_files(archive):
    """Verify every old member, allowing only the writer's volatile OPF timestamp."""
    members = {}
    for info in archive.infolist():
        if info.filename == MANIFEST:
            continue
        if info.filename == "EPUB/package.opf":
            if info.file_size > 16 << 20:
                raise ValueError("EPUB 清单过大")
            content = archive.read(info)
            content = re.sub(
                rb'(<meta property="dcterms:modified">)\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ(</meta>)',
                rb"\1\2",
                content,
                count=1,
            )
            members[info.filename] = hashlib.sha256(content).digest()
        else:
            with archive.open(info) as member:
                sha = hashlib.sha256()
                while block := member.read(256 << 10):
                    sha.update(block)
                members[info.filename] = sha.digest()
    return members


class LegacyEdition:
    def __init__(self, archive, package):
        self.describe_accessibility = bool(package.xpath(
            '//*[local-name()="metadata"]/*[local-name()="meta" and @property="schema:accessMode"]'
        ))
        self.count = sum(
            bool(re.fullmatch(r"EPUB/chapter-[1-9][0-9]*\.xhtml", name))
            for name in archive.namelist()
        )
        if not 1 <= self.count <= _MAX_CHAPTERS:
            raise ValueError("旧版 EPUB 缺少可核对的章节。")
        self.members = _legacy_files(archive)

    def verify(self, regenerated):
        with ZipFile(regenerated) as archive:
            if _legacy_files(archive) != self.members:
                raise EditionConflict(
                    "无法核对旧版 EPUB 的全部原文和资料，请保留原件并另行导出。"
                )
            return json.loads(archive.read(MANIFEST))


def _valid_change(change):
    if not isinstance(change, dict) or not isinstance(change.get("date"), str):
        return False
    if "parent_sha256" in change and not is_digest(change["parent_sha256"]):
        return False
    for key in ("added", "revised", "removed"):
        entries = change.get(key)
        if not isinstance(entries, list) or not all(
            isinstance(row, dict)
            and isinstance(row.get("name"), str)
            and type(row.get("index")) is int
            and row["index"] > 0
            and ("cid" not in row or isinstance(row["cid"], str)
                 and re.fullmatch(r"chapter-[1-9][0-9]{0,8}", row["cid"]))
            for row in entries
        ):
            return False
    return all(type(change.get(k)) is bool for k in ("metadata_changed", "reordered"))


def _edition_record(archive):
    if archive.getinfo(MANIFEST).file_size > _MANIFEST_LIMIT:
        raise ValueError("此 EPUB 的修订资料过大")
    prior = json.loads(archive.read(MANIFEST))
    if (
        not isinstance(prior, dict)
        or prior.get("schema") != 1
        or prior.get("checksum")
        != digest({k: v for k, v in prior.items() if k != "checksum"})
    ):
        raise ValueError("EPUB 的更新资料不完整")
    if prior.get("members") != inventory(archive):
        raise EditionConflict("所选 EPUB 曾被外部编辑，请保留原件并重新导出。")
    rows = prior["chapters"]
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= _MAX_CHAPTERS
        or not is_digest(prior["metadata"])
        or not isinstance(prior["history"], list)
        or not all(_valid_change(change) for change in prior["history"])
        or not all(
            isinstance(row, dict)
            and is_digest(row["key"])
            and is_digest(row["revision"])
            and isinstance(row["name"], str)
            and isinstance(row["cid"], str)
            and re.fullmatch(r"chapter-[1-9][0-9]{0,8}", row["cid"])
            and "EPUB/" + row["cid"] + ".xhtml" in prior["members"]
            for row in rows
        )
        or len({r["key"] for r in rows}) != len(rows)
        or len({r["cid"] for r in rows}) != len(rows)
        or type(prior["serial"]) is not int
        or prior["serial"] >= 999999999
        or prior["serial"] < max(int(r["cid"][8:]) for r in rows)
    ):
        raise ValueError("EPUB 章节标识有误")
    return prior


def read_previous(stream, key):
    try:
        with ZipFile(stream) as archive:
            infos = archive.infolist()
            if (
                not infos
                or len(infos) > _MAX_CHAPTERS * 2
                or len({i.filename for i in infos}) != len(infos)
                or sum(i.file_size for i in infos) > 512 << 20
                or any(
                    i.flag_bits & 1 or i.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
                    for i in infos
                )
            ):
                raise ValueError("该文件过大、已加密或不是可更新的 EPUB")
            if archive.comment or any(i.comment for i in infos):
                raise EditionConflict("文件包含额外的批注，请保留原件并另行导出。")
            package = _verified_package(archive, key)
            if MANIFEST not in archive.namelist():
                return LegacyEdition(archive, package)
            prior = _edition_record(archive)
            if prior.get("book") != digest(key):
                raise EditionConflict("所选 EPUB 来自另一本书或另一版本。")
            if archive.testzip():
                raise ValueError("所选 EPUB 有损坏的文件")
            return prior
    except (
        KeyError,
        TypeError,
        RecursionError,
        BadZipFile,
        EOFError,
        zlib.error,
        UnicodeError,
    ) as error:
        raise ValueError("无法读取 EPUB 更新资料或压缩文件") from error


class _Coordinates(NamedTuple):
    source: tuple
    parents: frozenset
    chapters: tuple


@lru_cache(maxsize=8)
def _import_coordinates(path, identity, stamp):
    from .epub_import import _navigation, _package, _verified_archive

    with _verified_archive(path, identity, "修订目录") as archive:
        if MANIFEST not in archive.namelist():
            return None
        package, root, manifest = _package(archive)
        if package != "EPUB/package.opf":
            return None
        record = _edition_record(archive)
        if not is_digest(record.get("book")) or not is_digest(record.get("source_edition")):
            return None
        spine = root.find("{*}spine")
        labels, _ = _navigation(archive, manifest, spine)
        rows = record["chapters"]
        ids = [r["cid"] for r in rows] + (["revisions"] if record["history"] else [])
        if ids != [item.get("idref") for item in spine.findall("{*}itemref")]:
            return None
        for cid in ids:
            member = "EPUB/" + cid + ".xhtml"
            if manifest[cid][0] != member or set(labels.get(member, {})) != {""}:
                return None  # Fragment-based TOCs can split a spine item into several imported chapters.
        return _Coordinates(
            (record["book"], record["source_edition"]),
            frozenset(change["parent_sha256"] for change in record["history"] if "parent_sha256" in change),
            tuple((row["key"], row["cid"]) for row in rows),
        )


def _coordinates(directory, identity):
    path = directory / "original.epub"
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    try:
        st = path.stat()
        return _import_coordinates(path, identity, (st.st_ino, st.st_ctime_ns, st.st_size))
    except (OSError, ValueError, KeyError, TypeError, RecursionError, BadZipFile, EOFError, zlib.error):
        return None


def reimported_chapter(books, previous, current, chapter_url):
    """Return (related, local URL). A removed chapter in a known revision has no suggestion."""
    if not all(re.fullmatch(r"local_[a-f0-9]{64}", key) for key in (previous, current)):
        return False, None
    old_hash, new_hash = previous[6:], current[6:]
    new = _coordinates(books / current, new_hash)
    if not new:
        return False, None
    old = _coordinates(books / previous, old_hash)
    if old_hash not in new.parents:
        # Separate exports may reuse both the generated heading and the member number.
        return bool(old and old.source == new.source), None
    match = re.fullmatch(r"urn:webnovel:local:" + old_hash + r":([1-9][0-9]{0,7})", str(chapter_url))
    if not old or old.source != new.source or not match:
        return True, None
    index = int(match[1]) - 1
    if index >= len(old.chapters) or old.chapters[index] not in new.chapters:
        return True, None
    target = new.chapters.index(old.chapters[index]) + 1
    return True, f"urn:webnovel:local:{new_hash}:{target}"


class Edition:
    def __init__(self, book_key, previous=None, *, parent_sha256=None):
        self.book = digest(book_key)
        self.previous = previous or {}
        self.parent_sha256 = parent_sha256
        self.original = {r["key"]: r for r in self.previous.get("chapters", [])}
        self.serial = self.previous.get("serial", 0)
        self.rows = []
        self.occurrences = Counter()
        self.metadata = None
        self.changes = None

    def chapter(self, url, name, body, images, *, placeholder=False):
        occurrence = self.occurrences[url]
        self.occurrences[url] += 1
        key = digest([url, occurrence])
        old = self.original.get(key)
        if old is None:
            self.serial += 1
        cid = old["cid"] if old else f"chapter-{self.serial}"
        # The exported ordinal may change after an insertion without changing the passage.
        revision = digest([name, hashlib.sha256(body.encode()).hexdigest(), images])
        if placeholder:
            revision = digest(["missing-chapter", revision])
        self.rows.append({"key": key, "cid": cid, "name": name, "revision": revision})
        return cid

    def compare(self, metadata):
        self.metadata = digest(metadata)
        previous = self.previous.get("chapters", [])
        current = {r["key"] for r in self.rows}

        def select(rows, condition):
            return [
                {"name": r["name"], "index": i}
                for i, r in enumerate(rows, 1)
                if condition(r)
            ]

        added = select(self.rows, lambda r: r["key"] not in self.original)
        removed = select(previous, lambda r: r["key"] not in current)
        revised = select(
            self.rows,
            lambda r: (
                r["key"] in self.original
                and r["revision"] != self.original[r["key"]]["revision"]
            ),
        )
        reordered = [r["key"] for r in previous if r["key"] in current] != [
            r["key"] for r in self.rows if r["key"] in self.original
        ]
        self.changes = {
            "added": added,
            "removed": removed,
            "revised": revised,
            "reordered": reordered,
            "metadata_changed": self.metadata != self.previous.get("metadata"),
        }
        return self.changes

    def append_history(self, writer):
        history = list(self.previous.get("history", []))
        if self.previous and any(self.changes.values()):
            change = dict(self.changes, date=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
            if self.parent_sha256:
                change["parent_sha256"] = self.parent_sha256
            for field in ("added", "revised", "removed"):
                catalog = self.previous["chapters"] if field == "removed" else self.rows
                change[field] = [
                    dict(row, cid=catalog[row["index"] - 1]["cid"])
                    for row in self.changes[field]
                ]
            history.append(change)
        if history:
            blocks = []
            current_ids = {row["cid"] for row in self.rows}
            for number, change in reversed(list(enumerate(history, 1))):
                blocks.append(f'<h2 id="revision-{number}">第 {number} 次更新 · ' + _xml(change["date"]) + "</h2>")
                for field, label in [
                    ("added", "新增"),
                    ("revised", "修订"),
                    ("removed", "移除"),
                ]:
                    if change[field]:
                        blocks.append("<h3>" + label + "</h3><ul>")
                        for row in change[field]:
                            catalog = "原目录" if field == "removed" else "当时目录"
                            caption = f"{catalog}第 {row['index']} 章"
                            if row["name"]:
                                caption += " · " + row["name"]
                            text = _xml(caption)
                            cid = row.get("cid")
                            if field != "removed" and cid in current_ids:
                                text = f'<a href="{cid}.xhtml">{text}</a>'
                            blocks.append("<li>" + text + "</li>")
                        blocks.append("</ul>")
                if change["reordered"]:
                    blocks.append("<p>调整了章节顺序。</p>")
                if change["metadata_changed"]:
                    blocks.append("<p>更新了书籍资料或导出设置。</p>")
            writer.appendix("修订记录", "".join(blocks))
        return history

    def write_manifest(self, archive, history, source_edition):
        record = {
            "schema": 1,
            "book": self.book,
            "source_edition": source_edition,
            "serial": self.serial,
            "metadata": self.metadata,
            "chapters": self.rows,
            "history": history,
            "members": inventory(archive),
        }
        record["checksum"] = digest(record)
        encoded = json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode()
        if len(encoded) > _MANIFEST_LIMIT or len(self.rows) > _MAX_CHAPTERS:
            # A large ordinary export is still readable. An update must keep its full history.
            if self.previous:
                raise ValueError("更新资料过大，请保留所选文件并另行导出。")
            return
        archive.writestr(MANIFEST, encoded)
