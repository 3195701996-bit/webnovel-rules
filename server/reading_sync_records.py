"""Project one local edition into portable records and commit only reviewed changes."""

import re
import time
from contextlib import contextmanager

from engine import annotation_archive, novel_annotations, novel_locations
from engine.app_utils import read_progress_map, update_json
from engine.reading_sync import SyncError, digest
from server import (
    manga_api,
    transfer_data,
)
from server import (
    novel_annotations as annotation_api,
)
from server import (
    reading_position as pos,
)

UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


@contextmanager
def edition(work):
    if work["kind"] == "novel":
        with annotation_api._book(work["key"]) as (directory, data):
            urls = novel_locations.chapter_urls(data["chapters"])
            catalog = {
                url: (i, novel_locations.chapter_name(ch, i), None)
                for i, (url, ch) in enumerate(zip(urls, data["chapters"]), 1)
                if url
            }
            if len(catalog) != len([u for u in urls if u]):
                raise SyncError("目录中有重复章节标识，请核对版本", 409)
            yield Records(
                work,
                novel_annotations.edition_id(work["key"], data),
                data["book"].get("name") or work["key"],
                catalog,
                directory,
                data,
            )
    else:
        with pos.reserve(work):
            _, title, rows = pos.manga_catalog(work)
            yield Records(
                work,
                digest(work),
                title,
                {r[0]: (r[2], r[1], r[3]) for r in rows},
                None,
                None,
            )


class Records:
    def __init__(self, work, version, title, catalog, directory, data):
        self.work, self.version, self.title = work, version, title
        self.catalog, self.directory, self.data = catalog, directory, data
        self.slots = transfer_data._slots(work)
        self.key = (
            work["key"]
            if directory
            else manga_api._page_mark_key(work["source"], work["key"])
        )

    def history(self, store):
        row = pos.saved_record(store, self.work)
        records = {}
        if self.directory and row:
            row = novel_locations.resume_position(
                self.data["chapters"], row, local_import=self.data.get("local_import")
            )
        cid = row.get("chapter_url" if self.directory else "chapter_id")
        value = pos.value_at(row, self.work["kind"])
        if cid and value is not None:
            records["position"] = {
                "chapter": cid,
                "label": row.get("name") or row.get("chapter_label") or cid,
                "value": value,
            }
        elif row and (self.directory or row.get("pos")):
            raise SyncError("本机旧位置缺少明确的章节标识，请先在阅读器核对位置", 409)
        if not self.directory:
            for chapter in row.get("read_chapter_ids", []):
                records["read/" + chapter] = True
        return records

    def snapshot(self):
        bookmarks = read_progress_map(self.slots["bookmarks"]).get(self.key, {})
        if not isinstance(bookmarks, dict):
            raise SyncError("本机书签文件无效，请检查书库", 409)
        records = {"mark/" + k: v for k, v in bookmarks.items()}
        records.update(self.history(read_progress_map(pos.store_path(self.work))))
        if self.directory:
            archive = annotation_archive.snapshot(self.directory, self.data)
            records.update(("note/" + r["id"], r) for r in archive["items"])
        return records

    def validate(self, changes, *, portable=False):
        notes = []
        for key, item in changes.items():
            prefix, _, ident = key.partition("/")
            if key == "position":
                if item is None:
                    continue
                if (
                    not isinstance(item, dict)
                    or set(item) != {"chapter", "label", "value"}
                    or not isinstance(item["chapter"], str)
                ):
                    raise SyncError("文件中的位置无效", 409)
                if (
                    not isinstance(item["label"], str)
                    or not item["chapter"]
                    or type(item["value"]) is not int
                    or not (
                        0 <= item["value"] <= 100
                        if self.directory
                        else 1 <= item["value"] <= 2**31 - 1
                    )
                ):
                    raise SyncError("备份中的位置无效", 409)
                if portable:
                    continue
                row = self.catalog.get(item["chapter"])
                if (
                    not row
                    or type(item["value"]) is not int
                    or not (
                        0 <= item["value"] <= 100
                        if self.directory
                        else 1 <= item["value"] <= (row[2] or 0)
                    )
                ):
                    raise SyncError(
                        "所选位置已不在本机目录，请保留本机位置或先补齐相同版本", 409
                    )
            elif (
                prefix == "note"
                and self.directory
                and re.fullmatch(r"[a-f0-9]{32}", ident)
            ):
                if item is not None:
                    if not isinstance(item, dict) or item.get("id") != ident:
                        raise SyncError("批注标识不符")
                    notes.append(item)
            elif prefix == "mark" and UUID.fullmatch(ident):
                if item is None:
                    continue
                if not self.directory:
                    manga_api._page_marks({self.key: {ident: item}}, self.key)
                elif (
                    not isinstance(item, dict)
                    or not all(
                        isinstance(item.get(k), str)
                        for k in (
                            "url",
                            "revision",
                            "quote",
                            "before",
                            "after",
                            "title",
                        )
                    )
                    or not all(
                        type(item.get(k)) is int and item[k] >= 0
                        for k in ("index", "paragraph", "start")
                    )
                    or not isinstance(item.get("note", ""), str)
                    or len(item.get("note", "")) > 500
                    or not item["quote"]
                    or not re.fullmatch(r"[0-9a-f]{64}", item["revision"])
                    or set(item)
                    - {
                        "url",
                        "revision",
                        "quote",
                        "before",
                        "after",
                        "title",
                        "index",
                        "paragraph",
                        "start",
                        "created_at",
                        "note",
                    }
                ):
                    raise SyncError("文件中的小说书签格式无效")
            elif (
                prefix == "read" and not self.directory and ident and len(ident) <= 512
            ):
                if item is not None and item is not True:
                    raise SyncError("文件中的已读记录无效")
            else:
                raise SyncError("未知阅读记录，已保留本机数据", 409)
        if notes:
            bundle = annotation_archive.validate(
                {"key": self.key, "edition": self.version, "items": notes}
            )
            if not portable:
                annotation_archive.check_originals(self.directory, self.data, bundle)

    def apply(self, changes, before):
        def check(key, current):
            if current != before.get(key) and current != changes[key]:
                raise SyncError("本机阅读记录在确认期间已变化，请重新核对", 409)

        marks = {k[5:]: v for k, v in changes.items() if k.startswith("mark/")}
        if marks:

            def save_marks(store):
                target = store.setdefault(self.key, {})
                for ident, value in marks.items():
                    check("mark/" + ident, target.get(ident))
                    if value is None:
                        target.pop(ident, None)
                    else:
                        target[ident] = value
                return store

            update_json(
                str(self.slots["bookmarks"]), save_marks, {}, require_mapping=True
            )

        notes = {k[5:]: v for k, v in changes.items() if k.startswith("note/")}
        if notes:
            with novel_annotations._store(
                self.directory, write=True, create=True
            ) as db:
                for ident, value in notes.items():
                    row = db.execute(
                        "SELECT * FROM annotations WHERE edition=? AND id=?",
                        (self.version, ident),
                    ).fetchone()
                    old = (
                        None
                        if row is None
                        else dict(
                            novel_annotations._item(row),
                            before=row["before_text"],
                            after=row["after_text"],
                        )
                    )
                    check("note/" + ident, old)
                    db.execute(
                        "DELETE FROM annotations WHERE edition=? AND id=?",
                        (self.version, ident),
                    )
                    if value is not None:
                        annotation_archive.insert_item(db, self.version, value)
                        db.execute(
                            "UPDATE annotations SET at_ms=? WHERE id=?",
                            (int(time.time() * 1000), ident),
                        )

        if "position" in changes or any(k.startswith("read/") for k in changes):

            def save_history(store):
                current = self.history(store)
                row = pos.saved_record(store, self.work).copy()
                reads = {k[5:]: v for k, v in changes.items() if k.startswith("read/")}
                if reads:
                    ids = set(row.get("read_chapter_ids", []))
                    history = [
                        r
                        for r in row.get("read_chapters", [])
                        if r.get("id") not in reads
                    ]
                    for chapter, value in reads.items():
                        check("read/" + chapter, current.get("read/" + chapter))
                        if value:
                            ids.add(chapter)
                            history.append(
                                {
                                    "id": chapter,
                                    "label": self.catalog.get(chapter, (0, chapter))[1],
                                }
                            )
                        else:
                            ids.discard(chapter)
                    row.update(read_chapter_ids=sorted(ids), read_chapters=history)
                if "position" in changes:
                    check("position", current.get("position"))
                    value = changes["position"]
                    if value is None:
                        for field in (
                            "idx",
                            "index",
                            "pos",
                            "chapter_id",
                            "chapter_label",
                            "chapter_url",
                            "name",
                            "pct",
                            "ts",
                        ):
                            row.pop(field, None)
                    else:
                        cid, point = value["chapter"], value["value"]
                        index, name, _ = self.catalog[cid]
                        if self.directory:
                            row = {
                                "chapter_url": cid,
                                "idx": index,
                                "name": name,
                                "pct": point,
                                "book_title": self.title,
                            }
                        else:
                            row.update(
                                chapter_id=cid,
                                idx=index - 1,
                                chapter_label=name,
                                pos=f"{name} P{point}",
                                position_claimed=True,
                                title=self.title,
                            )
                        row["ts"] = time.time()
                if self.directory:
                    if changes["position"] is None:
                        store.pop(self.key, None)
                    else:
                        store[self.key] = row
                else:
                    manga_api._store_canonical_identity(
                        store, self.work["source"], self.work["key"], row
                    )
                return store

            update_json(
                str(pos.store_path(self.work)), save_history, {}, require_mapping=True
            )
