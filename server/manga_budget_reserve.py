"""HTTP boundary for an explicitly chosen, consecutive offline reading range."""

import json
from hashlib import sha256
from pathlib import Path

from flask import jsonify, request

from engine.manga import reserve_budget
from engine.manga.download_manager import _valid_download_ids
from server import manga_offline_reserve


def chapter_locations(source, work, cid):
    from server import manga_api as api

    root = Path(api.MANGA_DOWNLOADS_DIR) / source / work
    if any(part.is_symlink() for part in (root.parent, root, root / cid)):
        raise ValueError("目录链接需要人工核对，已保留原文件")
    root = root.resolve()
    folders = tuple(Path(d) for d in api._manga_local_media_dirs(source, work, cid, downloaded_only=True))
    known = api._known_chapter_pages(source, work, cid) or 0
    if not folders:
        folder = root / cid
        return reserve_budget.Locations((folder,), (folder,), folder, known)
    if folders == (root / cid,):
        return reserve_budget.Locations(folders, folders, folders[0], known)
    replica = api._manga_reader_replica(source, work, cid)
    readable = tuple(Path(d) for d in replica.directories) if replica else folders[:1]
    return reserve_budget.Locations(folders, readable, folders[0] if len(folders) == 1 else None, known)


def serve(source, work, **selection):
    from server import manga_api as api
    from server.private_reading import requested

    if requested():
        return api._err_json("无痕阅读中无法设置备读", 403)
    if not api._favorite_auto_available(source, work):
        return api._err_json("此作品没有在线备读来源", 409)
    adapter = api._manga_read_adapter(source)
    if not adapter or source == "komga" or hasattr(adapter, "page_bytes"):
        return api._err_json("此来源尚不能按流式字节限额读取页图", 409)
    try:
        catalog = api._manga_cached_chapters(source, work, fresh=True)
        if not catalog:
            return api._err_json("请先打开完整的在线目录", 409)
        task = api._manga_dl.status(api._manga_dl_key(source, work))
        saved = task.get("byte_budget") or {}
        if not selection:
            first = int(request.args.get("first", min(saved.get("first", 1), len(catalog))))
            last = int(request.args.get("last") or min(saved.get("last", len(catalog)), len(catalog)))
        else:
            first, last = selection.get("first"), selection.get("last")
        if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(catalog):
            return api._err_json("所选起止位置超出了目录", 400)
        rows = catalog[first - 1 : last]
        ids = [str(r.get("id") or "") for r in rows]
        if len(set(ids)) != len(ids) or not _valid_download_ids(ids):
            return api._err_json("所选目录存在无效或重复的章节标识", 409)
        revision = sha256(json.dumps(ids, ensure_ascii=False).encode()).hexdigest()
        root = Path(api.MANGA_DOWNLOADS_DIR) / source / work
        report = reserve_budget.inspect(root, ids, adapter, lambda cid: chapter_locations(source, work, cid),
                                        comic_id=work)

        def name(row):
            return row.get("name") or row["id"]

        matching = saved.get("revision") == revision
        result = dict(
            report,
            first=first,
            last=last,
            catalog_total=len(catalog),
            first_name=name(rows[0]),
            last_name=name(rows[-1]),
            revision=revision,
            free_bytes=reserve_budget.free_bytes(root),
            through=name(rows[report["continuous"] - 1]) if report["continuous"] else "",
            limit_bytes=saved.get("limit_bytes", 100 << 20),
            reserve_bytes=saved.get("reserve_bytes", 256 << 20),
            state=task.get("status", "idle") if matching else "idle",
            reason=(task.get("budget_reason") or task.get("stop_reason") or task.get("error") or "")
            if matching
            else "",
            transferred_bytes=task.get("transferred_bytes", 0) if matching else 0,
        )
        if result["state"] == "done" and report["continuous"] != len(ids):
            result.update(state="partial", reason="本地文件已变化，请重新核对缺页")
        if selection:
            if selection.get("revision") != revision:
                return api._err_json("目录已变化，请重新核对范围", 409)
            cap, floor = selection.get("limit_bytes"), selection.get("reserve_bytes")
            if any(type(v) is not int or not 0 <= v <= 2**53 - 1 for v in (cap, floor)) or not cap:
                return api._err_json("请输入有效的字节上限及磁盘保留量", 400)
            if api.device_offline_hint():
                return api._err_json("恢复联网后可备读缺页", 409)
            limits = {
                "first": first,
                "last": last,
                "revision": revision,
                "limit_bytes": cap,
                "reserve_bytes": floor,
            }
            with manga_offline_reserve.lock:
                policy = manga_offline_reserve.policy_file(
                    api.MANGA_STATE_DIR, api.manga_identity_source(source), work
                )
                if policy.exists():
                    return api._err_json("请先关闭本书的自动后两话备读，再启动本次字节预算", 409)
                original = api.manga_metadata.source_fields(source, work)
                if not api._manga_dl.start_budget(
                    source, work, original.get("title") or work, ids, limits, original.get("cover") or ""
                ):
                    return api._err_json("本书还有其他下载或存储操作，请稍后再试", 409)
            api._invalidate_manga_download_scan(source, work)
            result.update(
                state="queued", reason="", limit_bytes=cap, reserve_bytes=floor, transferred_bytes=0
            )
        response = jsonify(ok=True, **result)
        response.cache_control.no_store = True
        return response
    except (OSError, ValueError, TypeError) as exc:
        return api._err_response(
            exc, 400 if isinstance(exc, (ValueError, TypeError)) else 503, "无法核对备读范围或存储"
        )
