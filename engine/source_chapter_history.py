"""Book-local source revisions. Call publication while holding the catalog and cache locks."""
import difflib
import hashlib
import json
import sqlite3
import zlib
from contextlib import closing, contextmanager
from itertools import islice
from pathlib import Path

from .epub_assets import asset_path
from .app_utils import atomic_write, atomic_write_text, cache_key_of, chapter_cache_valid, now_iso, text_write_lock
from . import novel_annotations as marks
from .novel_annotations import edition_id
from .novel_locations import LocationError, ambiguous_cache_keys, chapter_text, chapter_urls
from .online_illustrations import IMAGE_FIELDS
from .txt_catalog import catalog_change


class Conflict(ValueError):
    pass


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fields(entry):
    return {k: entry[k] for k in IMAGE_FIELDS if k in entry}


def revision(raw, images):
    return hashlib.sha256(encoded(images).encode() + b"\0" + raw).hexdigest()


def state_in(directory):
    path = directory / "_state.json"
    if directory.is_symlink() or path.is_symlink():
        raise Conflict("本地书目已更换")
    state = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(state, dict) or not isinstance(state.get("chapters"), list):
        raise Conflict("无法确认本书目录")
    if state.get("local_import"):
        raise Conflict("导入文件没有来源修订")
    return state


def cache_in(directory, url):
    path = directory / (cache_key_of(url) + ".cache")
    if path.is_symlink():
        raise Conflict("本章本地文件已更换")
    return path


def read_raw(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""


def locate(state, url):
    urls = chapter_urls(state["chapters"])
    if not url or url not in urls or cache_key_of(url) in ambiguous_cache_keys(urls):
        raise Conflict("章节已移除或本地标识重合，请重新核对目录")
    i = urls.index(url)
    return i + 1, state["chapters"][i]


@contextmanager
def database(directory, edition):
    root = directory / ".source-revisions"
    if root.is_symlink():
        raise Conflict("版本库路径已更换")
    root.mkdir(exist_ok=True)
    path = root / (edition + ".sqlite3")
    if any(Path(str(path) + suffix).is_symlink() for suffix in ("", "-journal", "-wal", "-shm")):
        raise Conflict("版本库文件已更换")
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("pragma user_version").fetchone()[0]:
            db.executescript("""
                pragma auto_vacuum=full;
                begin;
                create table versions(seq integer primary key autoincrement, url text, rev text, name text, stamp text,
                    origin text, packed blob, images text, reader_rev text, pin integer default 0,
                    visible integer default 0, unique(url,rev));
                create table heads(url text primary key, rev text);
                create table pending(url text primary key, rev text, before_hash text, before_images text, before_status text);
                create table policy(keep integer);
                insert into policy values(20);
                pragma user_version=1;
                commit;
            """)
        yield db


def stage(db, url, name, raw, images, origin):
    rev = revision(raw, images)
    if not db.execute("select 1 from versions where url=? and rev=?", (url, rev)).fetchone():
        text = raw.decode("utf8").replace("\r\n", "\n").replace("\r", "\n")
        db.execute("""insert into versions(url,rev,name,stamp,origin,packed,images,reader_rev)
                      values(?,?,?,?,?,?,?,?)""", (url, rev, name, now_iso(), origin, zlib.compress(raw),
                                                  encoded(images), chapter_text(name, text)["revision"]))
    return rev


def plan(db, keep):
    rows = db.execute("""select v.seq,length(v.packed) as bytes,v.url,v.rev from versions v
        left join heads h on h.url=v.url and h.rev=v.rev where v.visible and not v.pin and h.url is null
        order by v.seq desc limit -1 offset ?""", (keep,)).fetchall()
    previous = db.execute("select keep from policy").fetchone()[0]
    token = hashlib.sha256(encoded([previous, keep, [tuple(r) for r in rows]]).encode()).hexdigest()
    return dict(keep=keep, count=len(rows), bytes=sum(r[1] for r in rows), token=token), rows


def prune(db, rows):
    db.executemany("delete from versions where seq=?", [(r[0],) for r in rows])


def finish(db, url, applied):
    with db:
        rotate = False
        if applied:
            # A book with thousands of first downloads has no retired revisions to scan.
            rotate = db.execute("""select 1 from versions v join pending p on p.url=v.url
                where v.url=? and v.rev<>p.rev limit 1""", (url,)).fetchone() is not None
            db.execute("insert or replace into heads select url,rev from pending where url=?", (url,))
            db.execute("update versions set visible=1 where url=?", (url,))
        else:
            db.execute("delete from versions where url=? and not visible", (url,))
        db.execute("delete from pending where url=?", (url,))
        if rotate:
            prune(db, plan(db, db.execute("select keep from policy").fetchone()[0])[1])


def set_fields(directory, state, entry, images):
    if fields(entry) != images:
        for key in IMAGE_FIELDS:
            entry.pop(key, None)
        entry.update(images)
        atomic_write(str(directory / "_state.json"), state)


def recover(db, directory, state):
    # A killed writer can leave a prepared transaction between the catalog and cache renames.
    pending = db.execute("""select p.*, v.images as target_images from pending p join versions v
                            on v.url=p.url and v.rev=p.rev""").fetchall()
    for row in pending:
        url = row["url"]
        try:
            _, entry = locate(state, url)
        except Conflict:
            finish(db, url, False)
            continue
        path = cache_in(directory, url)
        with text_write_lock(path):
            raw = read_raw(path)
            applied = revision(raw, fields(entry)) == row["rev"]
            if not applied and hashlib.sha256(raw).hexdigest() == row["before_hash"]:
                if row["before_status"] is not None:
                    # Manual retry publishes completion metadata before renaming the cache.
                    was_done, failure = json.loads(row["before_status"])
                    completed = state.get("completed") or []
                    failed = state.get("failed") or {}
                    if url in completed and url not in failed and (not was_done or failure is not None):
                        if not was_done:
                            state["completed"] = [item for item in completed if item != url]
                        if failure is not None:
                            state.setdefault("failed", {})[url] = failure
                        atomic_write(str(directory / "_state.json"), state)
                if fields(entry) == json.loads(row["target_images"]):
                    set_fields(directory, state, entry, json.loads(row["before_images"]))
            finish(db, url, applied)


def legacy_baseline(directory, url, raw):
    """A pre-feature cache may already be the output of a user cleaning batch."""
    folder = directory / ".reclean-originals"
    if not folder.exists():
        return True
    if folder.is_symlink():
        return False
    filename = cache_key_of(url) + ".cache"
    digest = hashlib.sha256(raw).hexdigest()
    # The existing per-chapter cleaner persists these receipts before changing text.
    for path in folder.glob("*.json"):
        try:
            if path.is_symlink():
                return False
            item = json.loads(path.read_bytes())
            if item.get("filename") == filename and item.get("cleaned_sha256") == digest:
                return False
        except (ValueError, OSError, AttributeError):
            return False
    return True


def unpack(row):
    try:
        raw = zlib.decompress(row["packed"])
        if revision(raw, json.loads(row["images"])) == row["rev"]:
            return raw
    except (ValueError, TypeError, zlib.error):
        pass
    raise Conflict("来源版本校验失败，请检查本地存储")


@contextmanager
def publication(db, directory, entry, raw, images, *, baseline=True, before_status=None):
    url, name = entry["url"], entry.get("name", "")
    old = read_raw(cache_in(directory, url))
    with db:
        if (baseline and old.strip() and revision(old, fields(entry)) != revision(raw, images)
                and not db.execute("select 1 from heads where url=?", (url,)).fetchone()
                and legacy_baseline(directory, url, old)):
            try:
                stage(db, url, name, old, fields(entry), "接入前本地基线")
            except UnicodeDecodeError:
                pass  # A corrupt legacy cache has no readable baseline.
        target = stage(db, url, name, raw, images, "来源获取")
        db.execute("insert into pending values(?,?,?,?,?)",
                   (url, target, hashlib.sha256(old).hexdigest(), encoded(fields(entry)),
                    encoded(before_status) if before_status is not None else None))
    # On failure leave the intent durable. The next lock holder verifies the actual cache.
    yield
    finish(db, url, True)


def overview(db, directory, state):
    urls = chapter_urls(state["chapters"])
    ambiguous = ambiguous_cache_keys(urls)
    counts = dict(db.execute("select url,count(*) from versions where visible group by url"))
    chapters = [dict(index=i, url=url, name=entry.get("name", ""), count=counts.get(url, 0),
                     downloaded=chapter_cache_valid(directory / (cache_key_of(url) + ".cache")))
                for i, (url, entry) in enumerate(zip(urls, state["chapters"]), 1)
                if url and cache_key_of(url) not in ambiguous]
    size, pinned = db.execute("select sum(length(packed)),sum(pin) from versions where visible").fetchone()
    db_bytes = db.execute("pragma page_count").fetchone()[0] * db.execute("pragma page_size").fetchone()[0]
    return dict(chapters=chapters, db_bytes=db_bytes, keep=db.execute("select keep from policy").fetchone()[0],
                bytes=size or 0, pinned=pinned or 0)


def perform(directory, data):
    directory = Path(directory)
    action = data.get("action", "list")
    with catalog_change(directory):
        state = state_in(directory)
        edition = edition_id(directory.name, state)
        if action != "list" and data.get("edition") != edition:
            raise Conflict("作品来源已变化，请重新打开")
        with database(directory, edition) as db:
            recover(db, directory, state)
            if action == "list":
                return dict(ok=True, edition=edition, **overview(db, directory, state))
            if action in ("preview", "retain"):
                keep = data.get("keep")
                if type(keep) is not int or not 0 <= keep <= 500:
                    raise ValueError("请输入 0 到 500 的保留数量")
                preview, rows = plan(db, keep)
                if action == "retain":
                    if data.get("token") != preview["token"]:
                        raise Conflict("待清理版本已变化，请重新预览")
                    with db:
                        prune(db, rows)
                        db.execute("update policy set keep=?", (keep,))
                return dict(ok=True, **preview)

            url = data.get("url")
            _, entry = locate(state, url)
            path = cache_in(directory, url)
            with text_write_lock(path):
                raw = read_raw(path)
                current = revision(raw, fields(entry))
                if action == "versions":
                    rows = db.execute("""select seq,rev,name,stamp,origin,reader_rev,pin,length(packed) as bytes
                                       from versions where visible and url=? order by seq desc""", (url,))
                    items = [dict(row) for row in rows]
                    notes = []
                    for mark in marks.iter_items(directory, state, url):
                        try:
                            marks.resolve(directory, state, mark["id"])
                            status = "可回原文"
                        except LocationError as exc:
                            if exc.status != 409:
                                raise
                            status = "需核对原文"
                        reader_rev = mark["chapter_revision"]
                        sources = [f"#{item['seq']}" for item in items if item["reader_rev"] == reader_rev]
                        # An annotation identifies reader text, not the illustration mapping.
                        label = "、".join(sources) or reader_rev[:12]
                        if len(sources) > 1:
                            label = "同一正文的 " + label
                        notes.append(dict(reader_rev=reader_rev, source_label=label, quote=mark["quote"], status=status))
                    return dict(ok=True, current=current, versions=items, notes=notes)
                def selected(key):
                    if not isinstance(data.get(key), str):
                        raise ValueError("请选择保存的版本")
                    row = db.execute("select * from versions where url=? and rev=? and visible",
                                     (url, data.get(key))).fetchone()
                    if row is None:
                        raise Conflict("所选版本已移除，请重新选择")
                    return row
                target = selected("rev")
                if action == "pin" and type(data.get("pin")) is bool:
                    with db:
                        db.execute("update versions set pin=? where seq=?", (data["pin"], target["seq"]))
                    return dict(ok=True)
                if action in ("text", "diff"):
                    page = data.get("page", 0)
                    if type(page) is not int or not 0 <= page <= 100000:
                        raise ValueError("差异页码无效")
                    def lines(row):
                        return unpack(row).decode().splitlines()
                    start = page * 80
                    if action == "text":
                        body = lines(target)
                        return dict(ok=True, lines=body[start:start + 80], more=len(body) > start + 80,
                                    images_changed=False)
                    other = selected("other")
                    diff = difflib.unified_diff(lines(target), lines(other), "选中版", "对照版", lineterm="")
                    chunk = list(islice(diff, start, start + 81))
                    return dict(ok=True, lines=chunk[:80], more=len(chunk) > 80,
                                images_changed=target["images"] != other["images"])
                if action != "restore":
                    raise ValueError("未知版本操作")
                if current != data.get("current"):
                    raise Conflict("预览后本章已变化，请重新核对再恢复")
                saved = unpack(target)
                images = json.loads(target["images"])
                if current != target["rev"]:
                    for asset in (images.get("images") or {}).values():
                        filename = asset.get("file", "")
                        image = asset_path(directory, filename)
                        if not image.is_file() or image.is_symlink():
                            raise Conflict("所选版本的本地插图已移除，保留当前正文")
                        with image.open("rb") as stream:
                            if hashlib.file_digest(stream, "sha256").hexdigest() != filename.split(".")[0]:
                                raise Conflict("所选版本的本地插图无法校验，保留当前正文")
                    previous = fields(entry)
                    with publication(db, directory, entry, saved, images, baseline=False):
                        set_fields(directory, state, entry, images)
                        try:
                            atomic_write_text(str(path), saved.decode(), newline="")
                        except OSError:
                            set_fields(directory, state, entry, previous)
                            raise
                return dict(ok=True, current=target["rev"])
