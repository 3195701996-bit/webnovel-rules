"""Collect the files and per-edition records used by the existing readers."""

from pathlib import Path
import hashlib
import json
from uuid import uuid4

from engine import book_transfer as pack
from engine import annotation_archive
from engine.app_utils import InvalidProgressStore, atomic_write, read_progress_map, text_write_lock, update_json
from server import manga_api, manga_inbox, manga_metadata, reading_status, shelves, state


def roots(meta):
    if meta["kind"] == "novel":
        yield Path(state.BOOKS_DIR) / meta["key"], False
    else:
        source = meta["source"]
        variants = [
            source,
            *(v for v in state.manga_source_aliases(source) if v != source),
        ]
        for root, legacy in (
            (state.MANGA_DOWNLOADS_DIR, False),
            (state.MANGA_CACHE_DIR, True),
        ):
            for variant in variants:
                yield Path(root, variant, meta["key"]), legacy


def _json(path):
    if path.is_symlink():
        raise pack.TransferError("书籍文件不能是链接", 409)
    if path.stat().st_size > pack.MAX_MANIFEST:
        raise pack.TransferError("单书元数据过大")
    try:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream)
    except (ValueError, RecursionError) as exc:
        raise pack.TransferError("书籍目录或个人记录损坏", 409) from exc


def _files(meta, originals):
    result = {}
    if meta["kind"] == "novel":
        directory, _ = next(roots(meta))
        if directory.is_symlink():
            raise pack.TransferError("书籍目录不能是链接", 409)
        if not directory.is_dir():
            return result
        for file in directory.iterdir():
            if file.name in ("assets", ".reclean-originals"):
                if file.name == ".reclean-originals" and not originals:
                    continue
                if file.is_symlink() or not file.is_dir():
                    raise pack.TransferError("插图或原文目录无效", 409)
                for child in file.iterdir():
                    name = file.name + "/" + child.name
                    if pack.allowed("novel", name):
                        result[name] = child, pack.stamp(child)
            elif pack.allowed("novel", file.name):
                if file.name.startswith("source-cover-"):
                    from engine.novel_cover import cache_name, source_url
                    state_file = state.load_book_state(str(directory / "_state.json")) or {}
                    url = source_url(state_file.get("book") or {})
                    if not url or file.name != cache_name(url):
                        continue
                result[file.name] = file, pack.stamp(file)
        if "_state.json" not in result:
            raise pack.TransferError("小说目录文件缺失", 409)
        return result

    chapters, pages, details = {}, set(), None
    contributors = {}
    cached_covers = {}
    for base, legacy in roots(meta):
        if base.is_symlink() or base.parent.is_symlink():
            raise pack.TransferError("漫画目录不能是链接", 409)
        if not base.is_dir():
            continue
        info = _json(base / "_info.json") if (base / "_info.json").is_file() else {}
        if not isinstance(info, dict) or not isinstance(info.get("chapters", []), list):
            raise pack.TransferError("漫画下载清单无法读取", 409)
        known = {
            str(c["id"]): c
            for c in info.get("chapters", [])
            if isinstance(c, dict) and c.get("id")
        }
        if info and details is None:
            details = info
        for chapter, row in known.items():
            chapters.setdefault(chapter, row)
        for file in sorted(base.iterdir()):
            if file.is_dir():
                if (
                    file.name.startswith(".")
                    or file.name.endswith(".repair_old")
                    or (legacy and file.name not in known)
                ):
                    continue
                if file.is_symlink():
                    raise pack.TransferError("漫画章节目录不能是链接", 409)
                chapter = pack.segment(file.name)
                for child in sorted(file.iterdir()):
                    name = chapter + "/" + child.name
                    if child.name == "_processed.json" or not pack.allowed(
                        "manga", name
                    ):
                        continue
                    if pack.PAGE.fullmatch(child.name):
                        page = chapter, int(child.stem)
                        if page in pages:
                            continue
                        pages.add(page)
                        contributors.setdefault(chapter, set()).add(file)
                        chapters.setdefault(chapter, dict(id=chapter, name=chapter))
                    if name not in result:
                        result[name] = child, pack.stamp(child)
            elif legacy and file.name.startswith("cover.") and pack.allowed("manga", file.name):
                cached_covers[file] = pack.stamp(file)
            elif (
                not legacy
                and file.name != "_info.json"
                and pack.allowed("manga", file.name)
            ):
                result.setdefault(file.name, (file, pack.stamp(file)))
    if not pages:
        return {}
    # Browsing and downloading may put the cover and pages in different roots.
    # For an older incoming archive, compare just the cover it could have carried.
    if cached_covers:
        cover = state._local_cover_path(meta["source"], meta["key"])
        path = Path(cover) if cover else None
        if path in cached_covers and (
            "files" not in meta or any(entry["name"] == path.name for entry in meta["files"])
        ):
            result[path.name] = path, cached_covers[path]
    # A process marker describes a physical set of pages. Only copy it when
    # every selected page in that chapter came from the marked directory.
    for chapter, sources in contributors.items():
        if len(sources) == 1:
            marker = next(iter(sources)) / "_processed.json"
            if marker.exists():
                result[chapter + "/_processed.json"] = marker, pack.stamp(marker)
    # Preserve source order, titles and expected counts, including partial chapters.
    info = dict(details or {})
    info.update(
        source=meta["source"], comic_id=meta["key"], chapters=list(chapters.values())
    )
    result["_info.json"] = pack.canonical(info)
    return result


def _slots(meta):
    data = Path(state.DATA_DIR)
    if meta["kind"] == "novel":
        return dict(
            intent=reading_status.path(),
            progress=data / "book_progress.json",
            bookmarks=data / "novel_bookmarks.json",
            keep=data / "novel_cleaning_exceptions.json",
        )
    return dict(
        intent=reading_status.path(),
        history=Path(manga_api.MANGA_HISTORY_FILE),
        favorite=Path(manga_api.MANGA_FAV_FILE),
        bookmarks=Path(state.MANGA_DIR) / "_bookmarks.json",
    )


def _record(store, slot, meta):
    if slot == "intent":
        ident = shelves._entry(meta)[0]
        if ident in store:
            reading_status.validate_record(ident, store[ident])
        return store.get(ident)
    if meta["kind"] == "manga":
        if slot in ("favorite", "history"):
            for alias in state.manga_source_aliases(meta["source"]):
                key = alias + ":" + meta["key"]
                if key in store and not isinstance(store[key], dict):
                    raise pack.TransferError("本书个人记录无法读取", 409)
            return (
                manga_api._manga_identity_record(store, meta["source"], meta["key"])
                or None
            )
        key = state.manga_identity_source(meta["source"]) + ":" + meta["key"]
    else:
        key = meta["key"]
    return store.get(key)


def _personal(meta):
    personal = {}
    if meta["kind"] == "novel":
        directory, _ = next(roots(meta))
        if (directory / "_state.json").is_file():
            annotations = annotation_archive.snapshot(directory, _json(directory / "_state.json"))
            if annotations["items"]:
                personal["annotations"] = annotations
    for slot, path in _slots(meta).items():
        value = _record(read_progress_map(path), slot, meta)
        if value is not None:
            personal[slot] = value
    if meta["kind"] == "manga":
        try:
            display = manga_metadata.read_record(meta["source"], meta["key"])
        except (ValueError, OSError) as exc:
            raise pack.TransferError("本机漫画个人资料无法读取", 409) from exc
        if display is not None:
            personal["display"] = display
    sub = personal.get("favorite", {}).get("inbox_subscription")
    if sub:
        path = manga_inbox.snapshot_path(
            manga_api.MANGA_FAV_FILE,
            state.manga_identity_source(meta["source"]),
            meta["key"],
            sub,
        )
        try:
            snapshot = manga_inbox.load_snapshot(path, sub)
        except ValueError as exc:
            raise pack.TransferError("追更记录无法读取", 409) from exc
        if snapshot:
            personal["subscription"] = snapshot
    ident, _ = shelves._entry(meta)
    groups = shelves._groups(read_progress_map(shelves._path()))
    personal["shelves"] = [
        {
            "name": group["name"],
            "builtin": gid == shelves.BUILTIN,
            "item": group["entries"][ident],
            **({"hidden": True} if group.get("hidden") else {}),
        }
        for gid, group in groups.items()
        if ident in group["entries"]
    ]
    validate_personal(dict(meta, personal=personal))
    return personal


def snapshot(meta, originals):
    files = _files(meta, originals)
    personal = _personal(meta)
    version = pack.revision(
        [
            personal,
            sorted(
                (
                    name,
                    hashlib.sha256(value).hexdigest()
                    if isinstance(value, bytes)
                    else value[1],
                )
                for name, value in files.items()
            ),
        ]
    )
    return files, personal, version


def details(meta, files):
    index = files.get("_state.json" if meta["kind"] == "novel" else "_info.json")
    if index is None:
        raise pack.TransferError("本机没有这部作品的下载内容", 404)
    info = json.loads(index) if isinstance(index, bytes) else _json(index[0])
    if not isinstance(info, dict) or not isinstance(info.get("chapters"), list):
        raise pack.TransferError("作品目录无效")
    book = info.get("book") if meta["kind"] == "novel" else info
    if not isinstance(book, dict):
        raise pack.TransferError("作品信息无效")
    title = book.get("name") or book.get("title") or meta["key"]
    return dict(
        title=str(title),
        chapters=len(info["chapters"]),
        files=len(files),
        bytes=sum(len(v) if isinstance(v, bytes) else v[1][2] for v in files.values()),
    )


def validate_personal(meta):
    data = meta.get("personal")
    if not isinstance(data, dict) or set(data) - (
        set(_slots(meta))
        | ({"shelves", "subscription", "display"} if meta["kind"] == "manga" else {"shelves", "annotations"})
    ):
        raise pack.TransferError("随书记录无效")
    for slot, value in data.items():
        if slot == "annotations":
            annotation_archive.validate(value, key=meta["key"])
        elif slot == "shelves":
            if not isinstance(value, list):
                raise pack.TransferError("分组记录无效")
            identity = shelves._entry(meta)[0]
            for group in value:
                if (
                    not isinstance(group, dict)
                    or not isinstance(group.get("name"), str)
                    or not 0 < len(group["name"]) <= 48
                    or type(group.get("hidden", False)) is not bool
                    or type(group.get("builtin")) is not bool
                ):
                    raise pack.TransferError("分组记录无效")
                try:
                    ident, _ = shelves._entry(group.get("item"))
                    shelves._text(group["item"].get("title"), 1024, "书名")
                    shelves._shelf_metadata(group["item"])
                except shelves.ShelfError as exc:
                    raise pack.TransferError("分组作品无效") from exc
                if ident != identity or (
                    group["builtin"] and group["name"] != "稍后读"
                ):
                    raise pack.TransferError("分组记录与作品不一致")
        elif slot == "display":
            try:
                manga_metadata.validate_record(value, meta["source"], meta["key"])
            except (ValueError, RecursionError) as exc:
                raise pack.TransferError("漫画个人资料或封面与作品不符") from exc
        elif slot == "intent":
            try:
                reading_status.validate_record(shelves._entry(meta)[0], value)
            except InvalidProgressStore as exc:
                raise pack.TransferError("阅读状态与作品不符") from exc
        elif slot == "subscription":
            favorite = data.get("favorite")
            sub = (
                favorite.get("inbox_subscription")
                if isinstance(favorite, dict)
                else None
            )
            try:
                if (
                    not isinstance(sub, str)
                    or not sub
                    or not manga_inbox.validate_snapshot(value, sub)
                ):
                    raise ValueError("追更目录与收藏记录不一致")
            except ValueError as exc:
                raise pack.TransferError("追更记录无效") from exc
        elif slot == "keep":
            if not isinstance(value, list) or not all(
                isinstance(x, str) and pack.HASH.fullmatch(x) for x in value
            ):
                raise pack.TransferError("清洗设置无效")
        elif not isinstance(value, dict):
            raise pack.TransferError("随书记录无效")
        elif slot == "bookmarks":
            if meta["kind"] == "manga":
                manga_api._page_marks({"edition": value}, "edition")
            elif not all(
                isinstance(v, dict) and isinstance(v.get("url"), str)
                for v in value.values()
            ):
                raise pack.TransferError("小说书签无效")
        elif slot == "progress":
            if type(value.get("idx")) is not int or type(value.get("pct")) is not int:
                raise pack.TransferError("小说进度无效")
        elif slot == "history":
            if "read_chapter_ids" in value and not isinstance(
                value["read_chapter_ids"], list
            ):
                raise pack.TransferError("漫画已读记录无效")


def _restore_groups(meta):
    def mutate(store):
        groups = shelves._groups(store)
        for saved in meta["personal"]["shelves"]:
            name = saved["name"]
            if saved["builtin"]:
                gid = shelves.BUILTIN
            else:
                # A transferred manual membership cannot become a dynamic rule.
                by_name = {g["name"].casefold(): key for key, g in groups.items()}
                original = name
                suffix_index = 1
                gid = by_name.get(name.casefold())
                while gid is not None and "rule" in groups[gid]:
                    suffix = "（导入）" if suffix_index == 1 else f"（导入 {suffix_index}）"
                    name = original[:48 - len(suffix)] + suffix
                    gid = by_name.get(name.casefold())
                    suffix_index += 1
            if gid is None:
                gid = uuid4().hex
                groups[gid] = shelves._new(name)
                if saved.get("hidden"):
                    groups[gid]["hidden"] = True
            group = groups[gid]
            ident, item = shelves._entry(saved["item"])
            if ident not in group["entries"]:
                group["revision"] += 1
                group["entries"][ident] = dict(
                    item, **shelves._shelf_metadata(saved["item"]), title=saved["item"]["title"], added=group["revision"]
                )
        return store

    update_json(shelves._path(), mutate, {}, require_mapping=True)


def restore_records(meta):
    for slot, path in _slots(meta).items():
        if slot not in meta["personal"]:
            continue
        incoming = meta["personal"][slot]

        def mutate(store):
            old = _record(store, slot, meta)
            merged = incoming
            if slot == "favorite" and "subscription" in meta["personal"]:
                sub = incoming["inbox_subscription"]
                if (old or incoming).get("inbox_subscription") == sub:
                    path = manga_inbox.snapshot_path(
                        manga_api.MANGA_FAV_FILE,
                        state.manga_identity_source(meta["source"]),
                        meta["key"],
                        sub,
                    )
                    if not path.exists():
                        atomic_write(str(path), meta["personal"]["subscription"])
            if old is not None:
                if slot == "bookmarks" and isinstance(old, dict):
                    merged = {**incoming, **old}
                elif slot == "keep" and isinstance(old, list):
                    merged = sorted(set(incoming) | set(old))
                elif slot == "history":
                    merged = manga_api._merge_identity_values(
                        [("incoming", incoming), ("local", old)]
                    )
                    merged.update(
                        {
                            k: v
                            for k, v in old.items()
                            if k not in ("read_chapter_ids", "read_chapters")
                        }
                    )
                else:
                    return store
            if slot == "intent":
                store[shelves._entry(meta)[0]] = merged
                return store
            if meta["kind"] == "manga" and slot in ("history", "favorite"):
                return manga_api._store_canonical_identity(
                    store, meta["source"], meta["key"], merged
                )
            key = (
                state.manga_identity_source(meta["source"]) + ":"
                if meta["kind"] == "manga"
                else ""
            ) + meta["key"]
            store[key] = merged
            return store

        update_json(path, mutate, {}, require_mapping=True)
    if "display" in meta["personal"]:
        path = manga_metadata.record_path(meta["source"], meta["key"])
        with text_write_lock(path):
            # An explicitly cleared edition also has a record. Keep that local decision.
            if not path.exists():
                atomic_write(path, meta["personal"]["display"])
    if meta["personal"].get("shelves"):
        _restore_groups(meta)
