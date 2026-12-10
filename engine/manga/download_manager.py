# -*- coding: utf-8 -*-
"""漫画下载管理器（对齐 venera LocalManager + ImagesDownloadTask）
- 任务队列：多任务排队，全局并发上限
- 状态机：queued → running → paused/stopped/done/error
- 暂停/继续（停止新调度，在图片取消检查点退出）、停止任务与移除记录
- 章节选择下载（chapters 参数）+ 分组信息
- 图片级进度/速度/ETA + 持久化（重启后恢复）
"""
import copy
import errno
import json
import os
import shutil
import threading
import time
import traceback
from collections import OrderedDict
from contextlib import contextmanager, suppress
from pathlib import Path

from .base import MangaError, chapter_row  # R67: 必须模块级导入——函数内局部 import 在
# 走缓存章节路径时不执行，538 行 raise MangaError 会抛 UnboundLocalError，
# 把所有图片获取失败误记成章节失败（实测渣女沒渣報 34 章全灭）
from .manager import adapter_class, local_only_work
from .reading_priority import ChapterPages, ReadingOrder, transfer_slice
from .. import import_tags
from ..app_utils import atomic_write  # P2-2: _tasks.json 原子写单一事实源


# P1-1: 结构化停止原因（与 server/state.py 的 STOP_KIND_* 取值**逐字一致**：
# 同一个界面/同一个 /api/tasks 渲染两条后端。engine 不得 import server，
# 故此处独立定义，并由 tests/test_task_stop_reason.py 断言两边取值相同）
STOP_KIND_USER_PAUSE = "user_pause"
STOP_KIND_USER_STOP = "user_stop"
STOP_KIND_SERVICE = "service_stopped"
STOP_KIND_RESTART = "process_restart"
STOP_KIND_ERROR = "error"
STOP_KIND_DONE = "done"

_DOWNLOAD_INFO_LOCK = threading.Lock()


def _checked_copy_detail(cache_root, source, comic_id, selected_ids, manifest):
    """Reuse a recent, source-verified mobile update for the explicit selection."""
    from .base import Chapter, ComicDetails
    snapshot = Path(cache_root, source, comic_id, "_favorites_catalog.json")
    try:
        with snapshot.open(encoding="utf-8") as stream:
            envelope = json.load(stream)
        timestamp = float(envelope["ts"])
        if not 0 <= time.time() - timestamp <= 600:
            return None
        if os.path.isfile(manifest) and timestamp < os.path.getmtime(manifest):
            return None
        meta = envelope["download_metadata"]
        if (meta["source"], meta["comic_id"], meta["transport"]) != (source, comic_id, "copymanga"):
            return None
        data = envelope["data"]
        rows = data["volumes"] + data["chapters"]
        ids = {row["id"] for row in rows}
        if not selected_ids or not selected_ids <= ids or len(ids) != len(rows):
            return None
        chapters = [Chapter(id=row["id"], name=row["name"], group=row.get("group") or "") for row in rows]
        return ComicDetails(id=comic_id, title=meta["title"], cover=meta["cover"],
                            chapters=chapters, content_topics=meta["content_topics"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


class MangaLibraryWriteError(RuntimeError):
    """书库索引不能安全更新；下载媒体必须保留并允许用户恢复重试。"""


def _preserve_corrupt_library(path):
    backup = path + ".corrupt"
    if os.path.exists(backup):
        backup += "." + str(time.time_ns())
    try:
        shutil.copy2(path, backup)
    except OSError as exc:
        raise MangaLibraryWriteError(
            "书库索引损坏且原件无法安全备份；已停止覆盖，请检查存储空间后重试") from exc
    return backup


def _read_library_list(path):
    with open(path, encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError("manga library root must be a list of records")
    return value

MAX_PARALLEL = 2          # 全局并发下载任务数（可配置）
SAVE_EVERY_CHAPTERS = 3   # 每 N 章持久化一次
# 图片并发按源分级（2026-09-16 实测：jm CDN 对并行是真的并行，阅读预热 8 路
# 长期无恙；jm 下载取 6）。拷贝漫画有 IP 级 210 软限制前科 → 单独保守档 4。
IMG_PARALLEL = 6          # 单任务图片并发下载数（同章内，默认档）
_TASK_STATE_EMERGENCY_RESERVE_BYTES = 512 * 1024


# Task keys always contain a colon. Older loaders skip non-dict records.
_AUTO_RECEIPTS = "_auto_download_receipts"


def _work_identity(key):
    source, _, comic_id = key.partition(":")
    if source == "copymanga_web":
        source = "copymanga"
    if source == "jm":
        from .jm import Jm
        comic_id = Jm.normalize_id(comic_id)
    return f"{source}:{comic_id}"


def _valid_download_ids(ids):
    from .downloader import _safe_chapter_dir

    try:
        for value in ids:
            if not isinstance(value, str) or not value.strip():
                return False
            _safe_chapter_dir(value)
    except MangaError:
        return False
    return True


def _parse_auto_receipts(rows):
    """Return None for an untrustworthy ledger, including a malformed empty value."""
    if not isinstance(rows, list):
        return None
    receipts = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 2:
            return None
        key, ids = row
        if not isinstance(key, str) or not isinstance(ids, list) or not ids:
            return None
        source, _, comic_id = key.partition(":")
        if (not _valid_download_ids((source, comic_id, *ids)) or key != _work_identity(key)
                or key in receipts or len(set(ids)) != len(ids)):
            return None
        receipts[key] = tuple(ids)
    return receipts


def _queued_task(source, comic_id, title, chapters, cover):
    return {
        "status": "queued", "total": 0, "done": 0, "current": "",
        "current_chapter_id": "",
        "error": "", "title": title, "source": source,
        "comic_id": comic_id, "cover": cover,
        "speed": 0, "eta": 0, "images_done": 0, "images_total": 0,
        "failed_chapters": 0,
        "started_at": time.time(), "type": "manga",
        "chapters": chapters or [], "paused": False,
        "stop_kind": "", "stop_reason": "",
    }


def _merge_selected_chapters(*selections):
    """Union explicit identities, retaining first-seen metadata and order."""
    result, seen = [], set()
    for selection in selections:
        for chapter in selection or []:
            cid = chapter.get("id") if isinstance(chapter, dict) else chapter
            if cid is not None and cid not in seen:
                seen.add(cid)
                result.append(copy.deepcopy(chapter))
    return result


def _record_download_page_count(info_path, chapter_id, page_count):
    """Atomically persist the source-confirmed page count for one chapter."""
    try:
        with _DOWNLOAD_INFO_LOCK:
            with open(info_path, encoding="utf-8") as f:
                info = json.load(f)
            if not isinstance(info, dict) or not isinstance(info.get("chapters"), list):
                return False
            chapter = next((item for item in info["chapters"]
                            if isinstance(item, dict) and
                            str(item.get("id") or "") == str(chapter_id or "")), None)
            if chapter is None:
                return False
            chapter["download_page_count"] = max(0, int(page_count))
            atomic_write(info_path, info)
        return True
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _img_parallel_for(source):
    # 下载任务必须显式覆盖 adapter.concurrent：copymanga_web 的适配器为 1，
    # 若交给 ImageDownloader 默认推导，只会得到 2 路，外层 4 路线程形同虚设。
    # APK 端默认给 CDN 4 路并发；可用 WR_MANGA_DL_CONCURRENCY 临时降档。
    raw = os.environ.get("WR_MANGA_DL_CONCURRENCY", "").strip()
    try:
        if raw:
            return max(1, min(8, int(raw)))
    except ValueError:
        pass
    return 4 if source in ("copymanga", "copymanga_web") else IMG_PARALLEL


def _img_interval_for(source):
    """兼容配置查询；实际配额由 downloader 的统一 source gate 执行。"""
    raw = os.environ.get("WR_MANGA_DL_INTERVAL", "").strip()
    try:
        if raw:
            return max(0.0, min(10.0, float(raw)))
    except ValueError:
        pass
    return 0.25 if source in ("copymanga", "copymanga_web") else 0.0


def _sample_image_speed(task, sample, images_total, now=None):
    """Update a running task's image throughput and ETA from a monotonic window.

    Caller holds the manager lock. `sample` is process-local; the public task
    schema remains limited to user-visible progress fields.
    """
    now = time.monotonic() if now is None else float(now)
    dt = now - float(sample.get("at", now))
    if dt < 1.0:
        return False
    done = int(task.get("images_done") or 0)
    rate = max(0.0, (done - int(sample.get("done") or 0)) / dt)
    sample.update(at=now, done=done)
    task["speed"] = round(rate, 1)
    remaining = max(0, int(images_total or 0) - done)
    task["eta"] = int(remaining / rate) if rate > 0 else None
    return True


# 兼容旧配置名；图片请求配额统一由 downloader source gate 控制。
# 历史值曾为 1s/图，会把多线程下载退化成串行，保留常量仅避免外部引用断裂。
IMG_MIN_INTERVAL = 1.0
# P1-1: 章节图片列表解析钩子（server/state.py 启动时注入 _get_chapter_images，
# 下载 worker 走与阅读通道统一的三级缓存；None 时直连适配器，保持 engine 独立可用）
images_resolver = None
budget_locations = None
# B03: 书库统计增量更新钩子（server/state.py 注入 _manga_stats_note_change；
# 下载完成写库后回调 (source, comic_id) 重扫该部快照。None 时仅写库，
# 保持 engine 独立可用）
library_change_hook = None
# Optional host diagnostic sink; engine remains usable without Flask/server.
diagnostic_error_hook = None


def _report_worker_error(exc, where="manga.download.worker", reason=""):
    """Record exception type and code locations, never URLs or exception values."""
    if diagnostic_error_hook is None:
        return
    try:
        locations = " -> ".join(f"{frame.name}:{frame.lineno}"
                                for frame in traceback.extract_tb(exc.__traceback__)[-8:])
        diagnostic_error_hook(where, exc, msg=" ".join(filter(None, (reason, locations))) or "worker failed before traceback")
    except Exception:
        pass  # Diagnostics must never prevent task termination/slot release.


import re as _re

def _download_failure_reason(exc):
    # Return only controlled labels. Transport exceptions can contain signed URLs.
    message = str(exc).lower()
    status = _re.search(r"\bhttp\s+([45]\d{2})\b", message)
    if status:
        return f"HTTP {status[1]}"
    if "图片清单为空" in message or "图片列表为空" in message:
        return "章节图片清单为空"
    if "安全策略拒绝" in message:
        return "图片地址未通过公网校验"
    if isinstance(exc, TimeoutError) or "timed out" in message or "timeout" in message:
        return "请求超时"
    if "connection refused" in message:
        return "连接被拒绝"
    if "certificate_verify_failed" in message or "certificate verify failed" in message:
        return "证书校验失败"
    return "请求未成功"


# 附加类命名关键词（无话号时判定为附加内容，不参与正片序号提取）——
# "特別篇2/休載公告1" 等名称里的数字是附加内容自己的编号，不是正片话号
_EXTRA_NAME_RE = _re.compile(
    r"特别篇|特別篇|番外|休載|休载|贺图|賀圖|公告|通知|後記|后记|"
    r"外传|外傳|小剧场|小劇場|总集篇|總集篇|设定集|設定集|插图|插圖|"
    r"动画化|動畫化|纪念|紀念|预告|預告|附錄|附录|加筆|加笔|宣傳圖|宣传图|單本|单本|Extra\b|OVA|SP\b", _re.I)


_CHAPTER_NUMERAL = r"(?:\d+(?:\.\d+)?|[零〇一二两兩三四五六七八九十百廿卅]+)"
_VOLUME_MARKER_RE = _re.compile(
    r"(?:第\s*)?(" + _CHAPTER_NUMERAL + r")\s*[卷巻]"
    r"|[卷巻]\s*(" + _CHAPTER_NUMERAL + r")"
    r"|Vol(?:ume)?\.?\s*(\d+(?:\.\d+)?)", _re.I)
_EPISODE_RE = _re.compile(r"第\s*(" + _CHAPTER_NUMERAL + r")(?:\s*[-–—－~～]\s*" + _CHAPTER_NUMERAL + r")?\s*(?:话|話|回|章|集|话数|話数)")

_TRANSLATED_EPISODE_RE = _re.compile(
    r"^\s*(?:[eé]pisode|episodio|エピソード|제)\s*(\d+(?:\.\d+)?)\s*(?:화\s*)?(?=[:：]|$)", _re.I)


def _episode_match(title):
    return _EPISODE_RE.search(title) or _TRANSLATED_EPISODE_RE.match(title)


def is_extra_chapter(chapter):
    group = chapter.get("group") or ""
    return bool(_EXTRA_NAME_RE.search(chapter.get("name") or "") or
                _EXTRA_NAME_RE.search(group) or "其他系列" in group.replace("其它", "其他"))


def latest_main_chapter(chapters):
    """Pick a display chapter from a sorted catalog, keeping its ID and title together."""
    volume = numbered = unnamed = None
    for chapter in reversed(chapters):
        name = chapter.get("name") or ""
        if is_extra_chapter(chapter):
            continue
        if _is_volume_only(name):
            if volume is None:
                volume = chapter
        elif _episode_match(name):
            return chapter
        elif _re.search(r"\d", name):
            if numbered is None:
                numbered = chapter
        elif unnamed is None:
            unnamed = chapter
    return numbered or volume or unnamed or (chapters[-1] if chapters else {})


def chapter_number(token):
    """Parse Arabic or common Chinese volume/episode numerals."""
    try:
        return float(token)
    except (TypeError, ValueError):
        pass
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "兩": 2,
              "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8,
              "九": 9}
    if token in ("廿", "卅"):
        return 20.0 if token == "廿" else 30.0
    if token.startswith("廿"):
        return 20.0 + chapter_number(token[1:])
    if token.startswith("卅"):
        return 30.0 + chapter_number(token[1:])
    if "十" not in token and "百" not in token:
        return float(sum(digits.get(ch, 0) * (10 ** (len(token) - i - 1))
                         for i, ch in enumerate(token)))
    total, section, pending = 0, 0, None
    for ch in token:
        if ch in digits:
            pending = digits[ch]
        elif ch == "十":
            section += (pending if pending is not None else 1) * 10
            pending = None
        elif ch == "百":
            section += (pending if pending is not None else 1) * 100
            pending = None
        else:
            return float("inf")
    return float(total + section + (pending or 0))


def _sort_chapters(chapters):
    """按章节绝对顺序排序（第X话升序；卷X话按话号主、卷号次；
    附加类（带文字但无话号的休載公告/特別篇/贺图/番外等）排正片之后；
    整卷条目排正片后、附加前；无数字章节排最后）
    修复：'特別篇2'/'休載公告1' 等带文字的章节被兜底数字误当话号插入正片中间"""
    if chapters and all(type(row.get("komga_order")) is int for row in chapters):
        return sorted(chapters, key=lambda row: row["komga_order"])

    def _num_key(ch):
        name = ch.get("name") or ""
        # 话号（第X话/話/回/章/集；繁简都要识别，否则"第01話"被误判为附加）
        m = _episode_match(name)
        ep = chapter_number(m.group(1)) if m else None
        m2 = _VOLUME_MARKER_RE.search(name)
        vol = chapter_number(next(value for value in m2.groups() if value)) if m2 else 0.0
        if ep is None:
            if m2 and not _EXTRA_NAME_RE.search(name):
                # 整卷条目：无话号有卷号 → 排正片之后、附加之前
                return [1, 1e12, vol, name]
            # 纯数字名（如 "1" / "1.5" / "12"）→ 当正片（部分源无"第X话"前缀）
            m3 = _re.match(r"^\s*(\d+(?:\.\d+)?)\s*$", name)
            if m3:
                return [0, float(m3.group(1)), 0.0, name]
            # JM 等源的"标题+序号"命名（如"缺德鄰居難相處50 …"，无"第X话"
            # 标记但名称内嵌独立序号）→ 按正片该序号排序。
            # 但附加类命名（特別篇2/休載公告1/單本4附錄…）不能用这个兜底
            # 数字——那是此前修复过的"附加被误当话号插入正片中间"回归源。
            if not _EXTRA_NAME_RE.search(name):
                # 连字符分段序号："37-1" = 第37话第1节 → 37.1，排在 36.5 与
                # 37.2 之间（实测回归：旧逻辑把尾段"1"当话号排到最前）
                mh = _re.search(
                    r"(?<![\d.])(\d{1,4})\s*[-–—－]\s*(\d+)(?=[\s(（)）]|$)",
                    name)
                if mh:
                    return [0, float(f"{mh.group(1)}.{mh.group(2)}"), 0.0, name]
                # 独立序号：前后为空格/括号/结尾，且前面不能是连字符
                # （否则"37-1"的"1"会被抠出来当话号 1 排到最前）
                m4 = _re.search(
                    r"(?<![\d.\-–—－~])(\d{1,4}(?:\.\d+)?)(?=[\s(（)）]|$)",
                    name)
                if m4:
                    return [0, float(m4.group(1)), 0.0, name]
            # 带文字且无话号（休載公告/特別篇/番外/贺图…）→ 附加，排正片之后
            return [1, 1e12, 1e12, name]
        return [0, ep, vol, name]
    return sorted(chapters, key=_num_key)


# 整卷合集识别：卷号支持阿拉伯数字与中文数字（第一卷/第十二卷），
# 卷字支持中文"卷"与日文"巻"，另含 Vol./Volume 与"单行本"前缀。
# R36: 原实现只认阿拉伯数字，"第一卷/第二卷"这类中文卷号会被当成正片下载。
_VOL_NUM = r"(?:\d+|[一二三四五六七八九十百零〇廿卅]+)"
_VOL_ONLY_RE = _re.compile(
    r"(?:單行本|单行本)?\s*"
    r"(?:"
    r"第\s*" + _VOL_NUM + r"\s*[卷巻]"      # 第01卷 / 第一卷 / 第1巻
    r"|[卷巻]\s*" + _VOL_NUM +              # 卷1 / 巻一
    r"|" + _VOL_NUM + r"\s*[卷巻]"          # 1卷 / 一卷
    r"|Vol(?:ume)?\.?\s*\d+"                # Vol.1 / Volume 1
    r")\s*",
    _re.I)


def _is_volume_only(name):
    """判断是否为**纯整卷合集**章节（整名就是"第X卷/Vol.X/卷X/X卷"）。
    - True → 整卷合集，chapter2 接口返回 null 不可下载，需排除
    - False → 普通章节或"01卷番外/02卷宣傳圖"等卷附加内容（可下载）
    注意：必须整名匹配——"01卷番外"含"01卷"但不是整卷，不能误伤"""
    n = (name or "").strip()
    if not n:
        return False
    return bool(_VOL_ONLY_RE.fullmatch(n))


def is_catalog_volume(name):
    """Recognize numbered volumes with subtitles, excluding their episodes and extras."""
    return bool(_VOLUME_MARKER_RE.search(name) and not _episode_match(name)
                and not _EXTRA_NAME_RE.search(name))


def repair_volume_groups(volumes, chapters):
    """Keep opaque source assignments. Reclassify titles containing an explicit volume number."""
    corrected_volumes, corrected_chapters = [], []
    for rows, was_volume in ((volumes, True), (chapters, False)):
        for row in rows:
            title = row.get("name") or ""
            volume = is_catalog_volume(title) if _VOLUME_MARKER_RE.search(title) else was_volume
            (corrected_volumes if volume else corrected_chapters).append(row)
    return corrected_volumes, corrected_chapters


def filter_volume_only(chapters, sel_chapters=None):
    """兼容旧调用名，但不再剔除整卷阅读单元。

    卷是有效的阅读/下载单元；尤其混合目录中，前半部可能按整卷发布，
    后半部才逐话发布。按标题过滤卷会造成无法下载、目录缺项及更新漏报。
    是否能取到图片由 adapter.images() 的实际结果决定，失败应按普通章节
    错误处理，不能根据标题预先丢弃。
    """
    chs = list(chapters or [])
    return chs, ""


_ADAPTERS_LOADED = False
_ADAPTERS_LOCK = threading.Lock()


def _ensure_adapters():
    """确保适配器注册表已加载（下载 worker 独立线程上下文）"""
    global _ADAPTERS_LOADED
    if _ADAPTERS_LOADED:
        return
    with _ADAPTERS_LOCK:
        if _ADAPTERS_LOADED:
            return
        try:
            from .copymanga import CopyManga
            from .copymanga_web import CopyMangaWeb
            from .mangadex import MangaDex
            from .baozi import Baozi
            from .jm import Jm
            from .nhentai import Nhentai
            from .xkcd import Xkcd
            from .xkcd_tw import XkcdTraditional
            from .manager import register_adapter
            # 拷贝漫画优先注册网页版（更稳定，APP API 仅作兜底）
            for cls in (CopyMangaWeb, CopyManga, MangaDex, Baozi, Jm, Nhentai, Xkcd, XkcdTraditional):
                register_adapter(cls)
            _ADAPTERS_LOADED = True
        except Exception as e:
            print(f"[manga-dl] 适配器注册失败: {e}", flush=True)


class DownloadManager:
    def __init__(self, state_file=None, *, on_persist=None):
        self._on_persist = on_persist
        self._tasks = {}          # key -> task dict
        # Immutable ID tuples, retained independently of download-page task deletion.
        self._auto_receipts = {}
        self._unparsed_receipts = None
        self._lock = threading.Lock()
        self._state_file = state_file
        self._emergency_reserve_file = (
            state_file + ".reserve" if state_file else None)
        # 进度落盘节流时间戳（见 _save_throttled）
        self._last_save_at = 0.0
        self._queue_cond = threading.Condition(self._lock)
        self._active = 0          # 当前并行任务数
        self._threads = {}        # key -> worker thread
        # P1-2: 存活 worker 的 key 集合（分配槽位时登记、worker finally 注销）。
        # 保证同一 key 任何时刻最多一个活 worker——cancel/delete 后任务 dict
        # 可能已被替换/删除，但旧 worker 还没到检查点，此时禁止重建同 key 任务
        self._worker_alive = set()
        # Process-local throughput windows are not part of the persisted task schema.
        self._speed_samples = {}
        self._reading_orders = {}
        self._reading_hints = {}
        self._reader_sequences = OrderedDict()
        # 本地媒体删除预约：与 start/resume 共用 _lock，阻止删除校验后新任务插队。
        self._media_deleting = set()
        self._save_io_lock = threading.Lock()
        self._save_seq = 0
        self._save_written = 0

    # ── 持久化 ──
    def _ensure_emergency_reserve(self):
        """Keep real allocated blocks available for one task-state write on ENOSPC.

        A sparse/truncated file does not reserve blocks on common Android filesystems,
        so write and fsync the complete bounded reserve. It is disposable: task state
        remains authoritative, and the reserve is recreated after storage recovers.
        """
        path = self._emergency_reserve_file
        if not path:
            return
        reserve_bytes = _TASK_STATE_EMERGENCY_RESERVE_BYTES
        try:
            # Atomic replacement temporarily needs one full new snapshot while
            # the current generation still occupies blocks. Scale the reserve
            # for a large recovered task queue instead of assuming a tiny file.
            reserve_bytes = max(
                reserve_bytes, os.path.getsize(self._state_file) + 128 * 1024)
        except OSError:
            pass
        try:
            if os.path.getsize(path) == reserve_bytes:
                return
        except OSError:
            pass
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            chunk = b"\0" * 65536
            with open(path, "wb") as stream:
                remaining = reserve_bytes
                while remaining:
                    part = chunk[:min(len(chunk), remaining)]
                    stream.write(part)
                    remaining -= len(part)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _snapshot_locked(self, receipts=None):
        # Workers mutate nested progress/selection fields after releasing the lock.
        data = {key: copy.deepcopy(task) for key, task in self._tasks.items()
                if task.get("status") in ("running", "done", "error", "stopped",
                                          "cancel", "queued", "paused")}
        if receipts is None:
            receipts = self._auto_receipts
        if receipts is None:
            # Keep even a JSON null: omitting this field means a healthy legacy
            # snapshot with no prior deliveries on the next boot.
            data[_AUTO_RECEIPTS] = self._unparsed_receipts
        elif receipts:
            data[_AUTO_RECEIPTS] = list(receipts.items())
        self._save_seq += 1
        return self._save_seq, data

    def _write_snapshot(self, seq, data):
        """Caller owns _save_io_lock. Never acquire _lock from this method."""
        if seq < self._save_written:
            return
        # Keep one validated previous generation, but never let recovery
        # resurrect a task explicitly removed from the current snapshot.
        try:
            with open(self._state_file, encoding="utf-8") as _f:
                previous = json.load(_f)
            if isinstance(previous, dict):
                previous = {k: v for k, v in previous.items() if k in data}
                atomic_write(self._state_file + ".bak", previous)
        except FileNotFoundError:
            pass
        except Exception as _backup_error:
            print(f"[manga-dl] 上一版任务快照备份失败: "
                  f"{type(_backup_error).__name__}", flush=True)
        try:
            atomic_write(self._state_file, data)
        except OSError as _write_error:
            # At zero free space even the error status cannot normally be
            # serialized. Release the proactively allocated reserve and
            # retry the authoritative snapshot without spending blocks on
            # a redundant backup. This keeps the task resumable after the
            # user frees storage or the process restarts.
            _no_space = _write_error.errno in (
                errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
            if not _no_space or not self._emergency_reserve_file:
                raise
            try:
                os.unlink(self._emergency_reserve_file)
            except OSError:
                raise _write_error
            atomic_write(self._state_file, data)
            print("[manga-dl] 磁盘空间不足：已释放应急预留空间并保存任务状态",
                  flush=True)
        self._save_written = seq
        if self._on_persist:
            self._on_persist(data)
        self._ensure_emergency_reserve()

    def save(self):
        if not self._state_file:
            return
        try:
            with self._lock:
                seq, data = self._snapshot_locked()
            with self._save_io_lock:
                self._write_snapshot(seq, data)
        except Exception as e:
            print(f"[manga-dl] 持久化失败: {e}", flush=True)

    def _save_throttled(self, min_interval=5.0):
        """下载过程中把进度**定期落盘**（章末仍照旧 save）。

        为什么需要：进度此前只在**章末**落盘，单章任务（或一章几十张的慢源）在
        系统强杀/断电/升级后，磁盘上的记录还停在 0/0——任务虽然能装载、能续传，
        但用户看到的进度是 0，像"根本没下过"（实测：强杀后本地已有 40 张，
        记录里 images_done 仍是 0/0）。
        调用点必须在**释放 self._lock 之后**（save() 内部会再取同一把非重入锁）。
        """
        now = time.time()
        with self._lock:
            if now - self._last_save_at < min_interval:
                return
            self._last_save_at = now
        self.save()

    def load(self):
        """启动时装载磁盘上的任务记录（running → stopped，可点继续）。

        加载过程**必须留日志**：任务装载是"重启/强杀/升级后任务还在不在"的唯一证据，
        静默返回（此前既没日志也看不出装载了没）让排查只能靠猜
        （实测：设备上任务没被装载，日志里一点痕迹都没有）。
        """
        if not self._state_file:
            print("[manga-dl] 未配置任务状态文件，跳过装载", flush=True)
            return
        if not os.path.exists(self._state_file):
            print(f"[manga-dl] 任务状态文件不存在，跳过装载: {self._state_file}",
                  flush=True)
            return
        try:
            try:
                loaded_path = self._state_file
                with open(loaded_path, encoding="utf-8") as _f:
                    data = json.load(_f)
                if not isinstance(data, dict):
                    raise ValueError(f"root must be an object, got {type(data).__name__}")
            except Exception as _primary_error:
                # Preserve the exact unreadable bytes before any later save can
                # replace the primary path with an empty/new task snapshot.
                corrupt_copy = self._state_file + ".corrupt"
                if os.path.exists(corrupt_copy):
                    corrupt_copy += "." + str(time.time_ns())
                try:
                    shutil.copy2(self._state_file, corrupt_copy)
                    print(f"[manga-dl] 损坏任务快照已保留: {corrupt_copy}", flush=True)
                except OSError as _copy_error:
                    print(f"[manga-dl] 损坏快照保留失败: "
                          f"{type(_copy_error).__name__}", flush=True)
                backup_path = self._state_file + ".bak"
                try:
                    loaded_path = backup_path
                    with open(loaded_path, encoding="utf-8") as _f:
                        data = json.load(_f)
                    if not isinstance(data, dict):
                        raise ValueError("backup root is not an object")
                    print(f"[manga-dl] 主任务快照损坏，已回退到上一版有效快照："
                          f"{backup_path}（{type(_primary_error).__name__}）", flush=True)
                except Exception as _backup_error:
                    print(f"[manga-dl] 加载失败: {type(_primary_error).__name__}; "
                          f"有效备份不可用: {type(_backup_error).__name__}", flush=True)
                    return
            raw = data.pop(_AUTO_RECEIPTS, [])
            receipts = _parse_auto_receipts(raw)
            if receipts is None:
                # Keep the first affected generation before normalizing manual tasks.
                # Subsequent saves also carry the raw ledger if this copy fails.
                evidence = self._state_file + ".corrupt-receipts"
                if not os.path.exists(evidence):
                    try:
                        shutil.copyfile(loaded_path, evidence + ".tmp")
                        os.replace(evidence + ".tmp", evidence)
                    except OSError as exc:
                        with suppress(OSError):
                            os.unlink(evidence + ".tmp")
                        print(f"[manga-dl] 回执原件备份失败: {type(exc).__name__}", flush=True)
                print("[manga-dl] 自动下载回执损坏，已暂停自动入队，继续装载下载任务", flush=True)
            n = 0
            normalized = False
            with self._lock:
                self._auto_receipts = receipts
                self._unparsed_receipts = raw if receipts is None else None
                for key, job in data.items():
                    if not isinstance(job, dict):
                        continue
                    original_status = job.get("status")
                    if original_status == "cancel":
                        # The old worker can no longer acknowledge the stop request.
                        job.update(status="stopped", paused=False, current="", current_chapter_id="")
                        job["stop_kind"] = job.get("stop_kind") or STOP_KIND_USER_STOP
                        normalized = True
                    elif original_status in ("running", "queued"):
                        normalized = True
                        job["current"] = ""
                        job["current_chapter_id"] = ""
                        if job.get("paused") or job.get("stop_kind") == STOP_KIND_USER_PAUSE:
                            # 用户明确暂停的任务在重启后仍保持暂停；不能把它混成
                            # 可自动恢复/意外中断任务，否则会违背用户的暂停意图。
                            job["status"] = "paused"
                            job["paused"] = True
                            job.setdefault("stop_kind", STOP_KIND_USER_PAUSE)
                            job.setdefault("stop_reason", "你在 App 里暂停了下载；已下载的图片保留，可点「继续」接着下。")
                        else:
                            # running 和 queued 都只描述旧进程内的 worker/队列，
                            # 重启后这些运行时实体已不存在。queued 若原样保留，
                            # 下载页会持续显示“排队中”，却既无人调度也不在可恢复列表。
                            job["status"] = "stopped"
                            # P1-1: 记录原因（界面照实显示"为什么停了"，可继续）
                            job["stop_kind"] = STOP_KIND_RESTART
                            if original_status == "queued":
                                job["stop_reason"] = (
                                    "应用进程或前台服务已停止；此任务当时仍在等待队列，"
                                    "尚未开始执行，可点「继续」开始下载。")
                            else:
                                job["stop_reason"] = ("应用进程或前台服务已停止，下载随之中断；"
                                                      "已下载的图片保留，可点「继续」接着下。")
                    if original_status in ("queued", "running") and job.get("byte_budget"):
                        job["stop_reason"] = "备读已中断。请在字节预算面板重新核对本地缺页并开始。"
                    self._tasks[key] = job
                    n += 1
            # Immediately persist restart recovery so a second crash before the
            # first user action cannot leave disk claiming these workers run.
            if normalized:
                self.save()
            else:
                # Existing installs may have task snapshots from before emergency
                # reserves existed. Provision one as soon as a usable state file
                # is read, not only after the next download progress write.
                self._ensure_emergency_reserve()
            print(f"[manga-dl] 已装载 {n} 个任务记录（{self._state_file}）", flush=True)
        except Exception as e:
            print(f"[manga-dl] 加载失败: {e}", flush=True)

    # ── 任务管理 ──
    def start(self, source, comic_id, title, chapters=None, cover=""):
        """启动/排队下载（幂等：R11 Kimi 加固）。
        - running：重复选择幂等；新单章持久化待补队列，当前批完成后继续
        - queued/paused：合并新章节、不丢进度、恢复排队
        - stopped/error/done：重置进度重启（保留封面）"""
        key = f"{source}:{comic_id}"
        _kick = False
        with self._lock:
            if local_only_work(source, comic_id):
                return key, "source_retired"
            if self._media_deleting and self._related_keys_locked(key) & self._media_deleting:
                return key, "deleting"
            if any(job.get("byte_budget") and job["status"] in ("queued", "running", "paused")
                   for k in self._related_keys_locked(key) if (job := self._tasks.get(k))):
                return key, "selection_busy"
            exist = self._tasks.get(key)
            if exist:
                status = exist.get("status")
                if status == "running":
                    current = exist.get("chapters") or []
                    current_ids = {c.get("id") if isinstance(c, dict) else c
                                   for c in current}
                    if not chapters and current:
                        # 整本是扩大范围，不能在 worker 快照中悄悄替换子集。
                        return key, "selection_busy"
                    additions = [c for c in (chapters or [])
                                 if (c.get("id") if isinstance(c, dict) else c)
                                 not in current_ids]
                    pending = _merge_selected_chapters(exist.get("pending_chapters"), additions)
                    if pending == (exist.get("pending_chapters") or []):
                        return key, "running"
                    # 不修改在飞 worker 的选择快照；先持久化，成功收尾时原子
                    # 转为下一批。暂停／进程重启后同样保留这些待补章节。
                    exist["pending_chapters"] = pending
                    _need_save = True
                    _cur_status = "running"
                elif status in ("queued", "paused"):
                    if not chapters:
                        # [] 是整本，不是空选择；整本与任意子集合并仍是整本。
                        exist["chapters"] = []
                    elif exist.get("chapters"):
                        exist["chapters"] = _merge_selected_chapters(
                            exist["chapters"], exist.pop("pending_chapters", []), chapters)
                    else:
                        # 保持整本范围，同时确保显式追加的新 ID 在旧目录缓存
                        # 缺失时仍有单独一批进行严格身份校验。
                        exist["pending_chapters"] = _merge_selected_chapters(
                            exist.get("pending_chapters"), chapters)
                    exist["paused"] = False
                    exist["stop_kind"] = ""    # 重新跑起来了，旧停止原因作废
                    exist["stop_reason"] = ""
                    if status == "paused":
                        exist["status"] = "queued"
                        _kick = True
                    _need_save = True  # save() 在锁外调用（内部会再取锁，防死锁）
                    _cur_status = exist["status"]
                else:
                    # P1-2: 旧 worker 尚未退出（cancel 后还没到检查点）时拒绝重建。
                    # 否则旧 worker 的 _checkpoint 读到的是新 dict（非 cancel）
                    # → 两 worker 并发下同书；且旧 worker 退出时 _mark_done 会把
                    # 新任务提前置终态。返回 "stopping"：API 只透传 status 字符串，
                    # 前端轮询会看到任务真实状态（cancel→stopped），稍后重试即可
                    if key in self._worker_alive:
                        return key, "stopping"
                    cover = cover or exist.get("cover", "")
                    pending = exist.get("pending_chapters") or []
                    if chapters and pending:
                        chapters = _merge_selected_chapters(chapters, pending)
                    _need_save = True
                    _cur_status = "queued"
                    self._tasks[key] = _queued_task(source, comic_id, title, chapters, cover)
                    self._tasks[key]["pending_chapters"] = pending if not chapters else []
            else:
                # P1-2: cancel→delete 后立即 restart——任务 dict 已 pop 但旧
                # worker 仍存活（下个检查点才会 gone 退出），同样拒绝重建
                if key in self._worker_alive:
                    return key, "stopping"
                _need_save = True
                _cur_status = "queued"
                self._tasks[key] = _queued_task(source, comic_id, title, chapters, cover)
        if _need_save:
            self.save()
        if _kick:
            self._kick_workers()
        else:
            self._kick_workers()
        return key, _cur_status

    def _related_keys_locked(self, key):
        identity = _work_identity(key)
        if identity.startswith("copymanga:"):
            return {identity, "copymanga_web:" + identity.partition(":")[2]}
        if identity.startswith("jm:"):
            # Snapshot keys may predate JM's case/whitespace/prefix normalization.
            keys = self._tasks.keys() | self._worker_alive | self._media_deleting
            return {k for k in keys if k.startswith("jm:") and _work_identity(k) == identity} | {key, identity}
        return {key}

    def prioritize_reading(self, key, chapter_id, next_id="", position=None):
        """Offer an active reader's window without admitting any new download."""
        ids = (chapter_id, next_id) if next_id else (chapter_id,)
        if not _valid_download_ids(ids):
            return False
        with self._lock:
            related = self._related_keys_locked(key)
            if related & self._media_deleting:
                return False
            if position is not None and any(candidate in self._tasks for candidate in related):
                sender, sequence = position
                scope = (_work_identity(key), sender)
                if sequence <= self._reader_sequences.get(scope, 0):
                    return False
                # Keep the watermark across pause/resume. A timed-out POST can
                # arrive after the reader has successfully sent its next position.
                self._reader_sequences[scope] = sequence
                self._reader_sequences.move_to_end(scope)
                if len(self._reader_sequences) > 256:
                    self._reader_sequences.popitem(last=False)
            for candidate in (key, *sorted(related - {key})):
                task = self._tasks.get(candidate)
                if not task:
                    continue
                if task["status"] not in ("running", "queued") or task.get("paused"):
                    continue
                order = self._reading_orders.get(candidate)
                if order is not None:
                    return order.focus(chapter_id, next_id)
                selection = task.get("chapters")
                if selection:
                    selected = {c.get("id") if isinstance(c, dict) else c for c in selection}
                    if chapter_id not in selected:
                        self._reading_hints.pop(candidate, None)
                        return False
                    if next_id not in selected:
                        next_id = ""
                self._reading_hints[candidate] = (task, chapter_id, next_id)
                return True
        return False

    def start_new_chapters(self, source, comic_id, title, chapters, cover=""):
        """Hand off exact IDs from a successful favorites catalog check.

        The caller establishes eligibility, ambiguity and local download status.
        Only 'accepted' acknowledges a delivery (including a replay). Other
        results leave the entire delivery with the caller for the next check.
        """
        from .local_cbz import SOURCE as cbz_source

        key = f"{source}:{comic_id}"
        if (not self._state_file or not isinstance(chapters, (list, tuple, set, frozenset))
                or not chapters or not isinstance(source, str) or not isinstance(comic_id, str)
                or source == cbz_source or local_only_work(source, comic_id)):
            return key, "unavailable"
        ids = [row.get("id") if isinstance(row, dict) else row for row in chapters]
        if not _valid_download_ids((source, comic_id, *ids)):
            return key, "unavailable"
        pool = getattr(self, "_adapter_pool", {})
        if source in pool and not source.startswith("ext_"):
            if pool[source] is None:
                return key, "unavailable"
        elif adapter_class(source) is None:
            _ensure_adapters()
            if adapter_class(source) is None:
                return key, "unavailable"

        # save() releases _lock before acquiring _save_io_lock. Wait for any
        # previous writer first, then serialize the decision with user controls.
        # Neither the scheduler nor a replay can see an uncommitted task.
        with self._save_io_lock, self._lock:
            if local_only_work(source, comic_id) or self._auto_receipts is None:
                return key, "unavailable"
            related = self._related_keys_locked(key)
            if related & self._media_deleting:
                return key, "unavailable"
            identity = _work_identity(key)
            prior = self._auto_receipts.get(identity, ())
            seen = set(prior)
            additions = [cid for cid in dict.fromkeys(ids) if cid not in seen]
            if not additions:
                return key, "accepted"
            if related & self._worker_alive:
                return key, "busy"
            for variant in related:
                existing = self._tasks.get(variant)
                if existing is not None and (existing.get("status") != "done"
                        or existing.get("paused") or existing.get("pending_chapters")):
                    return key, "busy"

            task = self._tasks.get(key)
            queued = _queued_task(source, comic_id, title, additions,
                                  cover or (task or {}).get("cover", ""))
            receipts = self._auto_receipts.copy()
            receipts[identity] = prior + tuple(additions)
            seq, data = self._snapshot_locked(receipts)
            data[key] = queued
            try:
                self._write_snapshot(seq, data)
            except (OSError, ValueError, TypeError) as exc:
                print(f"[manga-dl] 自动下载入队落盘失败: {type(exc).__name__}", flush=True)
                return key, "unavailable"
            self._tasks[key] = queued
            self._auto_receipts = receipts
        self._kick_workers()
        return key, "accepted"

    def start_budget(self, source, comic_id, title, chapters, limits, cover=""):
        key = f"{source}:{comic_id}"
        if not chapters or not _valid_download_ids((source, comic_id, *chapters)):
            return False
        with self._save_io_lock, self._lock:
            related = self._related_keys_locked(key)
            if (not self._state_file or local_only_work(source, comic_id)
                    or related & (self._worker_alive | self._media_deleting)):
                return False
            for variant in related:
                job = self._tasks.get(variant)
                if job and (job["status"] in ("running", "queued", "cancel") or
                            (job["status"] != "done" and not job.get("byte_budget"))):
                    return False
            job = _queued_task(source, comic_id, title, list(chapters), cover)
            job.update(byte_budget=limits, transferred_bytes=0, total=len(chapters))
            seq, data = self._snapshot_locked()
            data[key] = job
            self._write_snapshot(seq, data)
            self._tasks[key] = job
        self._kick_workers()
        return True

    def reserve_chapters(self, source, comic_id, title, chapters, cover=""):
        """Queue only the reader's verified successors. User pause/stop takes precedence."""
        key = f"{source}:{comic_id}"
        if (not self._state_file or not 0 < len(chapters) <= 2
                or not _valid_download_ids((source, comic_id, *chapters))):
            return "unavailable"
        with self._save_io_lock, self._lock:
            related = self._related_keys_locked(key)
            if local_only_work(source, comic_id) or related & self._media_deleting:
                return "unavailable"
            # Share the live transport's queue, including older CopyManga names.
            active = [k for k in related if k in self._tasks and self._tasks[k]["status"] != "done"]
            if len(active) > 1:
                return "paused"
            target = active[0] if active else key
            job = self._tasks.get(target)
            status = job["status"] if job else None
            if job and job.get("byte_budget"):
                if status in ("queued", "running", "cancel", "paused") or job.get("stop_kind") in (
                        STOP_KIND_USER_PAUSE, STOP_KIND_USER_STOP):
                    return "paused"
                # A finished byte-limited run is a separate selection. An enabled
                # ordinary window may later request only its own two successors.
                if related & self._worker_alive:
                    return "partial"
                status = "done"
            if job and (job.get("paused") or status in ("cancel", "paused")
                        or job.get("stop_kind") in (STOP_KIND_USER_PAUSE, STOP_KIND_USER_STOP)):
                return "paused"
            if status in ("queued", "running"):
                current = job.get("chapters") or []
                current_ids = {row.get("id") if isinstance(row, dict) else row for row in current}
                if not current:  # An explicit whole-book download already covers the window.
                    return "queued"
                attribute = "pending_chapters" if status == "running" else "chapters"
                additions = [cid for cid in chapters if cid not in current_ids]
                selection = _merge_selected_chapters(job.get(attribute), additions)
                if selection == (job.get(attribute) or []):
                    return "queued"
                updated = dict(job, **{attribute: selection})
            else:
                if related & self._worker_alive:
                    return "partial"
                if status in ("error", "stopped") and not job.get("offline_reserve"):
                    return "paused"
                # Preserve unfinished selections across process restart and a dropped connection.
                selection = list(chapters)
                if status in ("error", "stopped"):
                    selection = _merge_selected_chapters(job.get("chapters"), job.get("pending_chapters"), chapters)
                transport, _, work = target.partition(":")
                updated = _queued_task(transport, work, title, selection, cover)
                updated["offline_reserve"] = True

            seq, data = self._snapshot_locked()
            data[target] = updated
            self._write_snapshot(seq, data)
            if job is not None and status in ("queued", "running"):
                job.update(updated)  # The in-flight worker owns this dictionary.
            else:
                self._tasks[target] = updated
        self._kick_workers()
        return "queued"

    def _reserve_workers(self):
        """根据并发上限预约 worker 槽位。
        R10 多任务并发加固：**同源互斥**——同一 source 同时最多 1 个下载任务
        （网页版源共享浏览器单例与风控额度；多任务并发会互相 pkill Chrome 导致卡死）。
        不同源任务仍可并行（MAX_PARALLEL 上限内）。"""
        to_start = []
        with self._lock:
            queued = [k for k, v in self._tasks.items()
                      if v.get("status") == "queued"]
            # 正在运行的源集合（同源互斥）
            running_srcs = {v.get("source") for k, v in self._tasks.items()
                            if v.get("status") == "running"}
            while queued and self._active < MAX_PARALLEL:
                key = queued.pop(0)
                # P1-2: 同 key 旧 worker 仍存活（cancel/delete 后未到检查点）→
                # 跳过，绝不并发双 worker；其 finally 释放槽位时会再次
                # _kick_workers 把这个 queued 任务拉起
                if key in self._worker_alive:
                    continue
                _src = self._tasks[key].get("source")
                if _src in running_srcs:
                    continue  # 同源已在下载 → 排队等待（不并发）
                running_srcs.add(_src)
                self._tasks[key]["status"] = "running"
                self._active += 1
                # 槽位分配即登记 alive（而非等 worker 线程起步）——
                # 消除线程启动窗口内 cancel→delete→restart 的检查盲区
                self._worker_alive.add(key)
                to_start.append(key)
        return to_start

    def _release_worker_locked(self, key):
        self._reading_orders.pop(key, None)
        self._speed_samples.pop(key, None)
        self._worker_alive.discard(key)
        self._threads.pop(key, None)
        self._active = max(0, self._active - 1)

    def _kick_workers(self):
        # Start outside the task lock. A thread that failed to start has no
        # worker finally to release its reservation or wake the remaining queue.
        while True:
            launch_failed = False
            for key in self._reserve_workers():
                try:
                    thread = threading.Thread(target=self._worker, args=(key,), daemon=True)
                    self._threads[key] = thread
                    thread.start()
                except RuntimeError as exc:
                    _report_worker_error(exc)
                    with self._lock:
                        task = self._tasks.get(key)
                        if task and task.get("status") == "cancel":
                            task["status"] = "stopped"
                        elif task and task.get("status") == "running":
                            if task.get("paused"):
                                task["status"] = "paused"
                            else:
                                task.update(status="error", stop_kind=STOP_KIND_ERROR,
                                            error="下载线程启动失败，可在下载页重试")
                        self._release_worker_locked(key)
                    self.save()
                    launch_failed = True
            if not launch_failed:
                return

    def pause(self, key):
        changed = False
        with self._lock:
            t = self._tasks.get(key)
            if not t:
                return False
            st = t.get("status")
            self._reading_hints.pop(key, None)
            if st == "running":
                t["paused"] = True
                t["stop_kind"] = STOP_KIND_USER_PAUSE
                t["stop_reason"] = "你在 App 里暂停了下载（已下载的图片保留，可点「继续」）"
                changed = True
            elif st == "queued":
                # R67: 排队中任务直接置 paused——否则点了暂停它仍会被
                # _kick_workers 启动(此前 queued 任务暂停按钮完全无效)
                t["paused"] = True
                t["status"] = "paused"
                t["current"] = "已暂停（排队中）"
                t["stop_kind"] = STOP_KIND_USER_PAUSE
                t["stop_reason"] = ("你在 App 里暂停了下载（排队中，尚未开始）；"
                                    "可点「继续」恢复")
                changed = True
        if changed:
            # 暂停意图必须先落盘，避免系统在 worker 到达章节检查点前回收进程，
            # 或排队中的暂停状态只停留在内存里。
            self.save()
        return changed

    def resume_result(self, key, *, failed_only=False):
        """Resume atomically and classify refusal for the HTTP boundary.

        Return a refusal reason (including ``source_retired``) or ``resumed``. The
        classification and state transition share the same lock so a concurrent
        media-delete reservation cannot be confused with an absent task.
        """
        with self._lock:
            if self._media_deleting and self._related_keys_locked(key) & self._media_deleting:
                return "deleting"
            t = self._tasks.get(key)
            if not t:
                return "no_task"
            source, _, comic_id = key.partition(":")
            if (local_only_work(source, comic_id)
                    or local_only_work(t.get("source"), t.get("comic_id"))):
                return "source_retired"
            if t.get("byte_budget"):
                return "not_resumable"  # A new explicit budget run inventories disk again.
            if failed_only and t.get("status") != "error":
                return "status_changed"
            if key in self._worker_alive and (t.get("paused") or
                    t.get("status") in ("paused", "stopped", "cancel", "error")):
                # 旧 worker 仍持有章节快照，不能提前清掉暂停并合并待补选择。
                # 否则旧快照完成时会误报整项 done，刚合并的新章不会执行。
                return "stopping"
            if t.get("status") in ("running", "queued"):
                return "resumed"
            # cancel：用户点了取消但 worker 还没到检查点（旧 worker 存活时
            # 分配器会跳过，等它退出再拉起）——这也是"可继续"的一种，
            # 此前 resume 对它直接返回 True 却什么都不做（界面点「继续」无反应）
            if t.get("status") in ("paused", "stopped", "error", "cancel"):
                if t.get("status") in ("stopped", "error"):
                    t["mail_attempt"] = str(time.time_ns())
                if t.get("chapters") and t.get("pending_chapters"):
                    t["chapters"] = _merge_selected_chapters(
                        t["chapters"], t.pop("pending_chapters"))
                t["paused"] = False
                t["status"] = "queued"
                t["error"] = ""
                t["stop_kind"] = ""     # 重新开始跑，旧原因作废
                t["stop_reason"] = ""   # 重新开始跑，旧原因作废
                # R35: 重置下载计数——旧 worker 异常残留的 done/images_done/
                # failed_chapters 会让续传任务的进度与书库显示失真
                # （实测收银台之星：失败18章后 resume，计数错乱）
                t["done"] = 0
                t["images_done"] = 0
                t["images_total"] = 0
                t["failed_chapters"] = 0
                t["failed_ids"] = []
                # These diagnostics describe the previous worker run, not the
                # lifetime of the comic task. Keeping them across retries made
                # the terminal note accumulate the same bad pages/removals each
                # time the user retried a transient failure.
                t["bad_page_chapters"] = 0
                t["bad_page_ids"] = []
                t["bad_page_count"] = 0
                t["removed_chapters"] = 0
                t["removed_ids"] = []
                t["speed"] = 0
                t["eta"] = 0
                t["current"] = ""
            else:
                return "not_resumable"
        self._kick_workers()
        return "resumed"

    def resume(self, key):
        """Boolean compatibility wrapper for existing callers."""
        return self.resume_result(key) == "resumed"

    def _reserve_media_delete(self, key, *, whole_work):
        with self._lock:
            related = self._related_keys_locked(key)
            # Transfer imports take one transport lease at a time. A purge takes
            # every transport and any historical task spelling in one operation.
            keys = related if whole_work else {key}
            conflicts = related if key.startswith("jm:") else keys
            if (conflicts & self._media_deleting or related & self._worker_alive or
                    any(self._tasks.get(k, {}).get("status") in ("running", "queued", "cancel")
                        for k in related)):
                return set()
            self._media_deleting.update(keys)
            return keys

    @contextmanager
    def reserve_work_media_delete(self, key):
        """Yield all reserved task keys, or an empty set when the work is busy."""
        keys = self._reserve_media_delete(key, whole_work=True)
        try:
            yield keys
        finally:
            with self._lock:
                self._media_deleting.difference_update(keys)

    def begin_media_delete(self, key):
        return bool(self._reserve_media_delete(key, whole_work=False))

    def end_media_delete(self, key):
        with self._lock:
            self._media_deleting.discard(key)

    def is_media_deleting(self, key):
        """Whether local media for this comic is currently reserved for deletion."""
        with self._lock:
            return bool(self._related_keys_locked(key) & self._media_deleting)

    def interrupt_running(self, reason):
        """服务/引擎停止：把运行中/排队中的下载标记为可解释的中断（幂等）。

        与 cancel 的区别是**原因由调用方给出**（例如"系统停止了前台服务"），
        并且不动 paused 语义——重新启动后任务仍是 stopped，用户点「继续」即可。
        不 join worker（关闭流程不能被下载阻塞）。返回被标记的任务数。
        """
        n = 0
        with self._lock:
            for key, t in self._tasks.items():
                if t.get("status") in ("running", "queued"):
                    if t.get("status") == "running":
                        t["status"] = "cancel"   # worker 感知退出（收尾会落 stopped）
                    else:
                        t["status"] = "stopped"
                    t["paused"] = False
                    t["current"] = ""
                    t["stop_kind"] = STOP_KIND_SERVICE
                    t["stop_reason"] = reason
                    n += 1
        if n:
            self.save()
        return n

    def cancel(self, key):
        """停止任务（保留记录为 stopped，可重新启动续传）"""
        with self._lock:
            self._reading_hints.pop(key, None)
            t = self._tasks.get(key)
            if t:
                t["paused"] = False
                if t.get("status") == "running":
                    t["status"] = "cancel"  # worker 感知退出
                elif t.get("status") in ("queued", "paused"):
                    t["status"] = "stopped"
                t["current"] = ""
                t["stop_kind"] = STOP_KIND_USER_STOP
                t["stop_reason"] = ("你在 App 里取消了这次下载（已下载的图片保留，"
                                    "可点「继续」接着下）")
        self.save()
        return True

    def delete(self, key, *other_keys):
        _need_save = False
        with self._lock:
            for task_key in (key, *other_keys):
                self._reading_hints.pop(task_key, None)
                t = self._tasks.get(task_key)
                if not t:
                    continue
                if t.get("status") == "running":
                    t["status"] = "cancel"
                else:
                    # A surviving worker releases its own slot in finally.
                    del self._tasks[task_key]
                _need_save = True
        if _need_save:
            self.save()

    def status(self, key):
        with self._lock:
            return dict(self._tasks.get(key, {"status": "idle"}))

    def running_keys(self):
        """进行中（running/queued）任务 key 列表"""
        with self._lock:
            return [k for k, v in self._tasks.items()
                    if v.get("status") in ("running", "queued")]

    def paused_keys(self):
        """可恢复（paused/stopped/error）任务 key 列表"""
        with self._lock:
            return [k for k, v in self._tasks.items()
                    if v.get("status") in ("paused", "stopped", "error")]

    def change_source_package(self, action, body, source=None):
        from .source_packages import manage

        # Order matches enqueue/resume: manager first, package registry second.
        with self._lock:
            def busy(key):
                prefix = key + ":"
                return (any(work.startswith(prefix) for work in self._worker_alive)
                        or any(work.startswith(prefix) and task.get("status") in ("running", "queued", "cancel")
                               for work, task in self._tasks.items()))
            return manage(action, body, source, busy)

    def all_tasks(self):
        with self._lock:
            return {k: dict(v) for k, v in self._tasks.items()}

    def _web_fallback_adapter(self):
        """copymanga APP 接口风控时的网页版降级适配器（每任务复用一次）。

        按章节新建实例会重复初始化会话/指纹，几十章的任务开销明显，
        故缓存在实例上。构造失败返回 None 由调用方处理。
        """
        from ..config import IS_MOBILE
        if IS_MOBILE:
            return None
        _wa = getattr(self, "_web_fb", None)
        if _wa is not None:
            return _wa
        try:
            from .manager import get_adapter as _ga
            _wa = _ga("copymanga_web", state_dir=self._get_state_dir())
        except Exception:
            _wa = None
        self._web_fb = _wa
        return _wa

    def _mark_done(self, key, status, **extra):
        """终态落库（不可持锁调用——内部取锁且 save() 在锁外）。
        P1-1: _active 递减与 _kick_workers 已上移到 _worker 的 finally
        （每个退出路径精确执行一次）。本方法可能被同一次执行的多个退出
        分支调用（正常完成/cancel/pause/异常/适配器缺失），递减留在这里
        会重复释放槽位；而 "gone" 分支根本不经本方法，则会漏递减。"""
        with self._lock:
            t = self._tasks.get(key)
            if t:
                self._reading_orders.pop(key, None)
                self._reading_hints.pop(key, None)
                next_batch = False
                if status == "done":
                    if t.get("paused"):
                        status = "paused"
                    elif t.get("status") in ("cancel", "stopped"):
                        status = "stopped"
                    elif t.get("pending_chapters"):
                        # 原子衔接：轮询者不能在追加批次前看到虚假的最终 done。
                        # finally 仍是释放槽位并启动下一批的唯一入口。
                        t["chapters"] = t.pop("pending_chapters")
                        status = "queued"
                        next_batch = True
                t.update(status=status, **extra)
                if next_batch:
                    t.update(total=0, done=0, images_done=0, images_total=0,
                             current="", speed=0, eta=0, error="", stop_kind="",
                             stop_reason="", failed_chapters=0, failed_ids=[])
                    t.pop("finished_at", None)
                    t.pop("note", None)
                if status != "running":
                    t["current_chapter_id"] = ""
                # P1-1: 终态的结构化原因（与小说任务同字段同取值）。
                # 只写 error/done 两种自身可判定的终态；stopped/paused 的原因
                # 由 pause()/cancel()/interrupt_running() 事先写清，此处不覆盖
                if status == "error":
                    t["stop_kind"] = STOP_KIND_ERROR
                elif status == "done":
                    t["stop_kind"] = STOP_KIND_DONE
                if status in ("done", "error", "stopped", "cancel"):
                    t["current"] = ""
                    t["finished_at"] = time.time()
        self.save()

    # ── worker：实际下载 ──
    def _checkpoint(self, key):
        """暂停/取消检查点：返回 "pause"/"cancel"/None。
        R67: worker 的每个长循环(主章节循环/失败复查/补页重试)都必须
        周期性调用——此前只在主循环开头检查，复查阶段(每章最多 3 次
        源站渲染取图)完全无检查点 → 暂停请求几小时不生效"""
        with self._lock:
            t = self._tasks.get(key)
            if t is None:
                return "gone"
            if t.get("status") == "cancel":
                return "cancel"
            if t.get("paused") or t.get("status") == "paused":
                return "pause"
        return None

    def _apply_checkpoint(self, key, cp):
        """在长循环退出点应用检查点结果（_mark_done 不可持锁调用）"""
        if cp == "cancel":
            self._mark_done(key, "stopped", error="")
            return True
        if cp == "pause":
            self._mark_done(key, "paused")
            return True
        return False

    def _worker(self, key):
        try:
            print(f"[manga-dl] worker 启动: {key}", flush=True)
            from .downloader import ImageDownloader, BadImageError, StorageWriteError
            from .manager import get_adapter
            _ensure_adapters()
            print(f"[manga-dl] worker {key} 适配器就绪", flush=True)
            with self._lock:
                task = self._tasks.get(key)
                if not task:
                    return
                source = task["source"]
                comic_id = task["comic_id"]
                title = task["title"]
                sel_chapters = list(task.get("chapters") or [])
                selected_ids = {c.get("id") if isinstance(c, dict) else c
                                for c in sel_chapters}
            # 适配器复用（单例：避免每次下载 new 实例的初始化请求）
            # Legacy mobile tasks keep their durable source/path identity, but
            # must not restart the removed Playwright-based transport. Current
            # CopyManga HTTP handles the same explicit upstream chapter UUIDs;
            # existing selection validation still refuses unresolved identities.
            from ..config import IS_MOBILE
            transport_source = ("copymanga" if IS_MOBILE and source == "copymanga_web"
                                else source)
            if not hasattr(self, "_adapter_pool"):
                self._adapter_pool = {}
            if transport_source.startswith("ext_") or transport_source not in self._adapter_pool:
                self._adapter_pool[transport_source] = get_adapter(
                    transport_source, state_dir=self._get_state_dir())
            ad = self._adapter_pool[transport_source]
            if ad is None:
                self._mark_done(key, "error", error="适配器不存在")
                return
            print(f"[manga-dl] worker {key} ad={ad.name if ad else None}", flush=True)
            # 下载图片存独立 downloads 目录（永久保留，与临时缓存 _cache 隔离；
            # 任何缓存清理都不触碰 downloads）
            cache_root = os.path.join(self._get_downloads_root(), source, comic_id)
            dl = ImageDownloader(
                ad, cache_root,
                # 显式并发，避免 copymanga_web.concurrent=1 把下载任务压成 2 路。
                concurrency=_img_parallel_for(source),
                # 下载任务间隔由跨任务共享预算统一执行，避免 APP/Web 各自节流
                # 后仍以两倍频率打到同一个上游站点。
                min_interval=0)
            print(f"[manga-dl] worker {key} downloader 就绪", flush=True)
            try:
                # 1) 获取章节列表
                info_p = os.path.join(cache_root, "_info.json")
                _detail = None
                print(f"[manga-dl] worker {key} 章节获取 cache={cache_root}", flush=True)
                chapters = None
                cover = task.get("cover", "")
                # _info.json TTL：1 小时过期后强制重拉（网页降级缓存可能不全，
                # 过期后优先用 APP API 拉全量章节）
                INFO_TTL = 3600
                if os.path.exists(info_p):
                    try:
                        _age = time.time() - os.path.getmtime(info_p)
                        if _age < INFO_TTL:
                            with open(info_p, encoding="utf-8") as _f:
                                info = json.load(_f)
                            # Archived local identities are retained for offline
                            # reading, not part of the current upstream catalog.
                            _cand = [row for row in (info.get("chapters") or [])
                                     if not row.get("local_archive")]
                            if not _cand and info.get("chapters"):
                                raise ValueError("本地只有旧目录，需刷新当前源目录")
                            if selected_ids - {c.get("id") for c in _cand}:
                                raise ValueError("缓存目录缺少选中章节，需要刷新源目录")
                            # R36: TTL 内复用前也校验与目录的重叠——被污染列表
                            # （降级通道 ID 体系）会导致已下载内容全量重下
                            _dir_ids = {n for n in os.listdir(cache_root)
                                        if os.path.isdir(os.path.join(cache_root, n))}
                            if _dir_ids and _cand and \
                                    not any(c.get("id") in _dir_ids for c in _cand):
                                print(f"[manga-dl] worker {key} 缓存章节列表与目录不匹配，"
                                      f"强制重拉", flush=True)
                            else:
                                chapters = _cand
                                if title == comic_id:
                                    title = info.get("title") or title
                                cover = info.get("cover") or cover
                    except Exception:
                        pass
                print(f"[manga-dl] worker {key} 缓存章节: {len(chapters) if chapters else '无'}", flush=True)
                if chapters is None:
                    print(f"[manga-dl] worker {key} 拉取源章节…", flush=True)
                    # R37: 用独立变量承接详情对象。原实现在降级成功后仍访问主
                    # 渠道的 `d`，而 `d` 在主渠道抛异常时从未赋值 →
                    # UnboundLocalError，导致"降级明明拿到了章节却仍判失败"。
                    fallback_catalog = False
                    try:
                        if IS_MOBILE and transport_source == "copymanga" and selected_ids:
                            _detail = _checked_copy_detail(self._get_cache_root(), source, comic_id,
                                                           selected_ids, info_p)
                        if _detail is None:
                            _detail = ad.comic_info(comic_id)
                        chapters = [c.row() if source == "komga" else
                                    chapter_row(c) for c in _detail.chapters]
                    except Exception as _e1:
                        print(f"[manga-dl] worker {key} 源章节失败: {_e1}，尝试降级渠道", flush=True)
                        chapters = None
                        # copymanga 源失败 → 降级 copymanga_web（网页版不受 APP IP 风控）
                        if source == "copymanga" and not IS_MOBILE:
                            try:
                                from .manager import get_adapter as _ga
                                _web = _ga("copymanga_web", state_dir=self._get_state_dir())
                                if _web:
                                    _detail = _web.comic_info(comic_id)
                                    fallback_catalog = True
                                    chapters = [chapter_row(c) for c in _detail.chapters]
                            except Exception as _e2:
                                print(f"[manga-dl] worker {key} 网页降级失败: {_e2}", flush=True)
                        if not chapters:
                            raise MangaError(f"章节获取失败: {_e1}") from _e1
                    if not chapters:
                        self._mark_done(key, "error", error="没有可下载的章节（源站返回空目录，请稍后重试）")
                        return
                    if title == comic_id:
                        title = getattr(_detail, "title", "") or title
                    cover = (getattr(_detail, "cover", None) or cover)
                    # A primary source may legitimately replace its own chapter IDs.
                    # A secondary transport can have a different ID namespace.
                    _old_chapters = None
                    _old_manifest_chapters = []
                    _old_page_counts = {}
                    if os.path.exists(info_p):
                        try:
                            with open(info_p, encoding="utf-8") as _f:
                                _old_info = json.load(_f)
                            _old_manifest_chapters = _old_info.get("chapters") or []
                            _old_chapters = [row for row in _old_manifest_chapters
                                             if isinstance(row, dict) and
                                             not row.get("local_archive")]
                            for _row in _old_manifest_chapters:
                                if (not isinstance(_row, dict) or not _row.get("id") or
                                        _row.get("download_page_count") is None):
                                    continue
                                try:
                                    _old_page_counts[str(_row["id"])] = max(
                                        0, int(_row["download_page_count"]))
                                except (TypeError, ValueError, OverflowError):
                                    continue
                        except Exception:
                            pass
                    _dir_ids = set()
                    try:
                        _dir_ids = {n for n in os.listdir(cache_root)
                                    if os.path.isdir(os.path.join(cache_root, n))}
                    except OSError:
                        pass
                    if fallback_catalog and _old_chapters:
                        def _overlap(lst):
                            return sum(1 for c in lst if c.get("id") in _dir_ids)
                        _old_ov = _overlap(_old_chapters)
                        _new_ov = _overlap(chapters)
                        if (_dir_ids and _new_ov < _old_ov and
                                not (selected_ids - {c.get("id") for c in _old_chapters})):
                            self._mark_done(key, "error", error=(
                                "主通道暂不可用，备用目录与本地章节标识不一致。"
                                "已保留原下载，请稍后重试。"))
                            return
                    # Refreshing the source catalog must not discard authoritative
                    # page counts for already downloaded chapter identities. Those
                    # counts are required to distinguish complete downloads from
                    # contiguous but truncated local page sets after an incremental
                    # task rewrites _info.json.
                    if _old_page_counts:
                        chapters = [dict(row) if isinstance(row, dict) else row
                                    for row in chapters]
                        for row in chapters:
                            if isinstance(row, dict):
                                old_count = _old_page_counts.get(str(row.get("id") or ""))
                                if old_count is not None:
                                    row.setdefault("download_page_count", old_count)
                    os.makedirs(cache_root, exist_ok=True)
                    if selected_ids - {c.get("id") for c in chapters}:
                        # Validate before replacing durable local metadata. A stale
                        # or wrong upstream catalog must not erase the old manifest.
                        self._mark_done(
                            key, "error",
                            error="源目录中找不到部分选中章节，请重新检查更新后重试；未回退全量下载")
                        return
                    # 续传依赖的关键文件：原子写，避免半截 JSON；同时关闭句柄
                    # A source can withdraw/reissue a UUID while the user still
                    # owns its downloaded pages. Keep that metadata in the local
                    # manifest, separately marked, without adding it to this task
                    # or equating it to a same-name replacement chapter.
                    _manifest_chapters = list(chapters)
                    _manifest_ids = {str(row.get("id") or "")
                                     for row in _manifest_chapters}
                    for _row in _old_manifest_chapters:
                        if not isinstance(_row, dict):
                            continue
                        _old_id = str(_row.get("id") or "")
                        if (_old_id and _old_id in _dir_ids and
                                _old_id not in _manifest_ids):
                            _manifest_chapters.append(dict(_row, local_archive=True))
                            _manifest_ids.add(_old_id)
                    atomic_write(info_p, {"chapters": _manifest_chapters, "cover": cover, "title": title,
                                          "content_topics": getattr(_detail, "content_topics", [])})
                # 2) 章节选择
                if sel_chapters:
                    # start() 允许传 {"id": ...} 字典章节，set() 会对 dict 抛 TypeError
                    _sel_set = selected_ids
                    if _sel_set - {c.get("id") for c in chapters}:
                        self._mark_done(
                            key, "error",
                            error="源目录中找不到部分选中章节，请重新检查更新后重试；未回退全量下载")
                        return
                    _filtered = [c for c in chapters if c["id"] in _sel_set]
                    chapters = _filtered
                if task.get("byte_budget"):
                    from .reserve_budget import fill
                    resolver = images_resolver or (lambda adapter, src, work, ch: adapter.images(work, ch))
                    lookup = (lambda cid: budget_locations(source, comic_id, cid)) if budget_locations else None
                    fill(self, key, task, ad, cache_root, resolver, _record_download_page_count, lookup)
                    return
                # 普通下载按章节序号排序；预算备读遵循读者确认的目录顺序。
                chapters = _sort_chapters(chapters)
                # 卷是完整阅读/下载单元。混合目录也必须保留卷条目，由 adapter
                # 对每个单元实际取图；不能仅凭标题过滤，否则卷式作品会缺目录。
                chapters, _vol_note = filter_volume_only(chapters, sel_chapters)
                if _vol_note:
                    print(f"[manga-dl] worker {key} {_vol_note}", flush=True)
                order = ReadingOrder(chapters)
                with self._lock:
                    self._reading_orders[key] = order
                    hint = self._reading_hints.pop(key, None)
                    if hint and hint[0] is task:
                        order.focus(*hint[1:])
                total = len(order.pending)
                if total == 0:
                    # 真的没有可下载章节：源风控/下架/目录为空。
                    # （整卷被跳过的情况已由 filter_volume_only 处理，不会走到这里——
                    #   旧实现正是在这里把"我们自己跳过"误报成"源在风控/已下架"。）
                    self._mark_done(key, "error",
                                    error="没有可下载的章节（源可能正在风控或该漫画已下架）")
                    return
                # R68: 封面贯通——任务启动/详情可能没带上封面(历史任务/缓存章节
                # 路径), cover 空时补拉一次详情取封面(仅此一次,任务持久化后
                # 不再重复; 渲染 10s 左右, 相对整本下载可忽略)
                if not cover and _detail is None:
                    try:
                        print(f"[manga-dl] worker {key} 封面为空,补拉详情…", flush=True)
                        _d2 = ad.comic_info(comic_id)
                        cover = getattr(_d2, "cover", "") or cover
                        if title == comic_id:
                            title = getattr(_d2, "title", "") or title
                        if cover:
                            print(f"[manga-dl] worker {key} 补拉封面成功", flush=True)
                    except Exception as _ce:
                        print(f"[manga-dl] worker {key} 补拉封面失败: {_ce}", flush=True)
                with self._lock:
                    t = self._tasks.get(key)
                    if t:
                        t["total"] = total
                        t["title"] = title
                        t["cover"] = cover or t.get("cover", "")
                self.save()
                done = 0
                images_done = 0
                images_total = 0
                failure_samples = {}

                def remember_failure(stage, exc):
                    reason = _download_failure_reason(exc)
                    with self._lock:
                        first = stage not in failure_samples
                        failure_samples[stage] = reason
                    if first:
                        _report_worker_error(exc, f"manga.download.{stage}", reason)

                _zero_streak = 0   # 连续零字节章节计数（连续全灭自动暂停用）
                t0 = time.time()
                last_speed_t = t0
                last_done = 0
                with self._lock:
                    self._speed_samples[key] = {"at": time.monotonic(), "done": 0}
                # ── 章节流水线：下一话的图片清单与当前话的图片下载重叠 ──
                # 此前每话串行"取清单(0.5-3s 源站往返) → 下图"，整本下来清单
                # 往返占掉可观比例；预取单线程、复用同一条解析路径（含重试与
                # copymanga 网页降级），取消/暂停时最多一个预取在飞。
                import concurrent.futures as _cf2
                _img_ex = _cf2.ThreadPoolExecutor(max_workers=1)
                def _resolve_images(chid):
                    for _try in range(2):
                        try:
                            if images_resolver is not None:
                                return images_resolver(ad, source, comic_id, chid)
                            return ad.images(comic_id, chid)
                        except Exception:
                            if _try < 1:
                                time.sleep(2.0)
                    return None
                def _resolve_images_fb(chid):
                    r = _resolve_images(chid)
                    if r is None and source == "copymanga":
                        try:
                            _wa = self._web_fallback_adapter()
                            if _wa:
                                r = _wa.images(comic_id, chid)
                                print(f"[manga-dl] {chid} 降级网页版取图成功",
                                      flush=True)
                        except Exception:
                            pass
                    return r
                _pre = {"id": None, "fut": None}
                suspended = {}

                def _kick(chid):
                    if not chid or chid in suspended or _pre["id"] == chid:
                        return
                    future = _pre["fut"]
                    if future is not None and not future.done() and not future.cancel():
                        return
                    _pre.update(id=chid, fut=_img_ex.submit(_resolve_images_fb, chid))

                while True:
                    with self._lock:
                        ch = order.begin()
                        if ch is None:
                            break
                        _current_task = self._tasks.get(key)
                        if _current_task and _current_task.get("status") == "running":
                            _current_task["current_chapter_id"] = str(ch["id"])
                    # R67: 统一检查点——主循环开头（含 current 预置名称）
                    _cp = self._checkpoint(key)
                    if _cp == "gone":
                        return
                    if _cp:
                        with self._lock:
                            _t = self._tasks.get(key)
                            if _t and _cp == "pause":
                                _t["current"] = f"已暂停（{ch.get('name','')} 后继续）"
                        if self._apply_checkpoint(key, _cp):
                            return
                    try:
                        # 图片清单：优先吃流水线预取（与上一话下载重叠完成），
                        # 未命中则当场解析；拿到本话清单后立刻预取下一话
                        pages = suspended.pop(ch["id"], None)
                        if pages is None:
                            if _pre["id"] == ch["id"]:
                                imgs = _pre["fut"].result()
                            else:
                                imgs = _resolve_images_fb(ch["id"])
                            if not imgs:
                                raise MangaError("图片列表为空（源站可能限流）")
                            pages = ChapterPages(imgs)
                            if not _record_download_page_count(info_p, ch["id"], len(imgs)):
                                print("[manga-dl] 下载页数元数据写入失败", flush=True)
                            images_total += len(imgs)
                            with self._lock:
                                t = self._tasks.get(key)
                                if t:
                                    t["images_total"] = images_total
                        imgs = pages.images
                        with self._lock:
                            next_chapter = order.peek(exclude=ch["id"])
                        _kick(next_chapter)
                        # ch["id"] 用默认参数固化：闭包引用循环变量时，
                        # 只要线程池改为跨章节复用就会把图片写到错误章节目录
                        _ch_id = ch["id"]
                        _storage_errors = []

                        def _dl_one(item, _cid=_ch_id):
                            _i, _u = item
                            # R67: 单图下载前检查暂停/取消——已被请求时立即跳过
                            # 本图(返回 2)，剩余图快速空转，本章提前结束 →
                            # 主循环下一章检查点即生效，不必等整章几十张下完
                            if self._checkpoint(key):
                                return 2
                            try:
                                dl.get(
                                    _u, comic_id, _cid, _i,
                                    priority="download",
                                    cancel_check=lambda: bool(
                                        self._checkpoint(key)))
                            except BadImageError:
                                return -1    # 源站坏页：永久失败，不计入可续传失败
                            except StorageWriteError as _storage_error:
                                # Preserve the original disk cause across the worker
                                # boundary. The UI can then distinguish ENOSPC from
                                # a read-only/permission failure and tell the user
                                # what action will make a retry succeed.
                                from ..app_utils import disk_error_text as _disk_text
                                _storage_errors.append(
                                    _disk_text(_storage_error) or str(_storage_error))
                                return -2    # 本地写不进去：立刻终止任务并如实报错
                            except Exception as exc:
                                if self._checkpoint(key):
                                    return 2
                                remember_failure("image", exc)
                                return 0    # 网络/临时失败：可重试
                            # R49h: 单张下载成功即更新内存进度——前端轮询(1.5s)
                            # 实时可见图片级进度;单章几十张不再"几分钟不动"
                            # (只更新内存不落盘,避免小文件高频 IO;章末统一校准)
                            with self._lock:
                                _t = self._tasks.get(key)
                                if _t:
                                    _t["images_done"] = _t.get("images_done", 0) + 1
                                    _t["images_total"] = images_total
                                    # Update throughput while a chapter is in flight.
                                    # Previously the sampler ran only after a chapter
                                    # finished, so a long chapter showed 0/unknown ETA.
                                    _speed_state = self._speed_samples.setdefault(
                                        key, {"at": time.monotonic(), "done": 0})
                                    _sample_image_speed(
                                        _t, _speed_state, images_total)
                            # 进度定期落盘（节流）：强杀/断电后恢复出来的进度不能是 0
                            self._save_throttled()
                            return 1
                        def reading_moved():
                            with self._lock:
                                return len(suspended) < 2 and order.should_yield(_ch_id)

                        batch = transfer_slice(_dl_one, pages, _img_parallel_for(source), reading_moved)
                        images_done += batch[1]
                        _done_here = pages.successful
                        _bad_here = pages.bad
                        _skip_here = batch[2]
                        _store_here = batch[-2]
                        if _store_here:
                            # 本地写不进去（目录不可写/磁盘满）：继续重试其它页毫无意义，
                            # 立刻终止任务并说清原因——否则用户看到的是"一直在下载"
                            _disk_reason = next(
                                (reason for reason in _storage_errors
                                 if reason and reason != _storage_errors[0]), "")
                            if not _disk_reason and _storage_errors:
                                _disk_reason = _storage_errors[0]
                            _space_full = bool(_disk_reason and any(
                                marker in _disk_reason.lower() for marker in
                                ("空间不足", "no space", "disk full", "quota")))
                            _cause = (_disk_reason if _space_full
                                      else "存储不可写或空间不足，请检查空间和权限")
                            _msg = (f"本地写入失败：{_cause}（本章 {_store_here} 张未写入；"
                                    "已下载的内容不受影响）。释放空间或修复权限后点「继续下载」")
                            print(f"[manga-dl] {key} {_msg}", flush=True)
                            self._mark_done(key, "error", error=_msg,
                                            stop_reason=_msg)
                            return
                        if _skip_here:
                            # 暂停/取消已在下载途中请求 → 立即退出任务
                            _cp = self._checkpoint(key)
                            if _cp == "gone":
                                return
                            if _cp:
                                with self._lock:
                                    _t = self._tasks.get(key)
                                    if _t and _cp == "pause":
                                        _t["current"] = "已暂停（已下载的图片保留）"
                                if self._apply_checkpoint(key, _cp):
                                    return
                        if pages.offset < len(imgs):
                            suspended[_ch_id] = pages
                            continue
                        if _done_here == len(imgs):
                            from .reserve_budget import record_size_hints
                            record_size_hints(Path(cache_root) / _ch_id, len(imgs))
                        if _bad_here:
                            # 源站坏页章节：记录但不计 failed_chapters（R38：
                            # 《反转练习生》5页占位图曾把整任务拖成 error 误导重启）
                            with self._lock:
                                t = self._tasks.get(key)
                                if t:
                                    t.setdefault("bad_page_chapters", 0)
                                    t["bad_page_chapters"] += 1
                                    t.setdefault("bad_page_ids", []).append(_ch_id)
                                    t.setdefault("bad_page_count", 0)
                                    t["bad_page_count"] += _bad_here
                        if _done_here + _bad_here < len(imgs):
                            # 本章有真实失败（网络级）→ 记失败
                            with self._lock:
                                t = self._tasks.get(key)
                                if t:
                                    t.setdefault("failed_chapters", 0)
                                    t["failed_chapters"] += 1
                                    t.setdefault("failed_ids", []).append(_ch_id)
                        # 全灭章节（一张没下到且不是用户暂停）：一律如实记失败——
                        # 风控拦截页会走 BadImageError（"坏页"不计失败）通道漏网，
                        # 表现为"话数在涨、页数不变"的假进度（实测：done 23/87 而
                        # 磁盘只有 7 话）。零字节 = 没下到，无论错误类型。
                        # （与上方"有真实失败"分支互斥，不重复计数）
                        if (_done_here == 0 and _skip_here == 0 and _bad_here
                                and _done_here + _bad_here >= len(imgs)):
                            with self._lock:
                                t = self._tasks.get(key)
                                if t:
                                    t.setdefault("failed_chapters", 0)
                                    t["failed_chapters"] += 1
                                    t.setdefault("failed_ids", []).append(_ch_id)
                        # 连续全灭自动暂停（节流阀）：连续 3 话零字节说明源站大概率
                        # 已风控本 IP，继续跑只会把 87 话全烧成"假完成"。
                        # 暂停并如实写明原因，已下载的保留，恢复后继续。
                        _zero_streak = (_zero_streak + 1
                                        if _done_here == 0 and _skip_here == 0 else 0)
                        if _zero_streak >= 3:
                            _msg = (f"连续 {_zero_streak} 话一张图都没取到"
                                    f"（{failure_samples.get('image', '没有可用图片')}），已自动暂停；"
                                    "已下载的图片保留，稍后点「继续」接着下")
                            print(f"[manga-dl] {key} {_msg}", flush=True)
                            self.pause(key)
                            with self._lock:
                                _t = self._tasks.get(key)
                                if _t:
                                    _t["stop_reason"] = _msg
                            # 等下一话开头的统一检查点退出
                        # 速度/ETA（每次章节后更新，不依赖条件）
                        now = time.time()
                        dt = now - last_speed_t
                        if dt >= 3:
                            rate = (images_done - last_done) / dt if dt > 0 else 0
                            last_speed_t = now
                            last_done = images_done
                            with self._lock:
                                t = self._tasks.get(key)
                                if t:
                                    t["speed"] = round(rate, 1)
                                    rem = max(0, images_total - images_done)
                                    # C06: 速率未知（=0）时 ETA 记 None（前端显示
                                    # "估算中"），不再写 0 被误读为"即将完成"
                                    t["eta"] = int(rem / rate) if rate > 0 else None
                    except Exception as e:
                        remember_failure("chapter", e)
                        print(f"[manga-dl] {ch.get('name')} 失败: {e}", flush=True)
                        # 章节失败：记录失败章节数（不 mark done，保留任务为 error 可重试）
                        with self._lock:
                            t = self._tasks.get(key)
                            if t:
                                t.setdefault("failed_chapters", 0)
                                t["failed_chapters"] += 1
                                t.setdefault("failed_ids", []).append(ch.get("id", ""))
                                t["current"] = f"失败: {ch.get('name','')}"
                    done += 1
                    with self._lock:
                        order.finish(ch["id"])
                        t = self._tasks.get(key)
                        if t:
                            t["done"] = done
                            t["images_done"] = images_done
                            # C06: 不在章末把 eta 归零——ETA 由上面的速率块统一
                            # 维护；归零会让"剩余时间"在两次采样间闪成 0/消失
                    if done % SAVE_EVERY_CHAPTERS == 0:
                        self.save()
                # 3) 完成：检查是否被取消
                with self._lock:
                    t = self._tasks.get(key)
                    cancelled = bool(t and t.get("status") in ("cancel", "stopped", "paused"))
                    failed = int((t or {}).get("failed_chapters", 0))
                if not cancelled:
                    if failed:
                        # R37: 失败章节磁盘复查——瞬时网络错误后实际已下载完整
                        # 的章节不算失败（"下载完了却显示失败"的根因）：
                        # 复查失败章节的应有图片数与磁盘实际数，完整则剔除
                        _real_fail = []
                        _removed = []
                        with self._lock:
                            _fids = list((t or {}).get("failed_ids") or [])
                        for _fid in _fids:
                            # R67: 复查循环检查点——此前复查无任何暂停检查，
                            # 失败章多时(几十章×3次源站渲染)暂停请求几小时不生效
                            _cp = self._checkpoint(key)
                            if _cp == "gone":
                                return
                            if _cp:
                                with self._lock:
                                    _t = self._tasks.get(key)
                                    if _t:
                                        _t["current"] = "复查失败章节中被暂停/停止"
                                if self._apply_checkpoint(key, _cp):
                                    return
                            try:
                                # R49o: 失败章复查——源站取图多轮重试 + copymanga
                                # 网页降级。210 风控/瞬态返回的 "Chapter not found"
                                # 文案不代表章被移除(实测次日同章恢复正常)，
                                # 一律按可重试失败处理，绝不判"永久移除"
                                _fimgs = None
                                for _try in range(3):
                                    try:
                                        _fimgs = ad.images(comic_id, _fid)
                                        break
                                    except Exception:
                                        _fimgs = None
                                        if _try < 2:
                                            _cp2 = self._checkpoint(key)
                                            if _cp2 and self._apply_checkpoint(key, _cp2):
                                                return
                                            time.sleep(2.0)
                                if _fimgs is None and source == "copymanga":
                                    try:
                                        _wa2 = self._web_fallback_adapter()
                                        if _wa2:
                                            _fimgs = _wa2.images(comic_id, _fid)
                                    except Exception:
                                        _fimgs = None
                                if not _fimgs:
                                    _real_fail.append(_fid)
                                    print(f"[manga-dl] 复查: 章节 {_fid} 源站取图失败"
                                          f"（风控/瞬态），留待重启续传", flush=True)
                                    continue
                                from .downloader import _downloaded_page_indices, is_processed_dir_current
                                _fdir = os.path.join(cache_root, _fid)
                                _fpages = (_downloaded_page_indices(_fdir) if is_processed_dir_current(
                                    _fdir, ad, _fid, comic_id) else set())
                                _expected_pages = set(range(len(_fimgs)))
                                if _fpages == _expected_pages:
                                    from .reserve_budget import record_size_hints
                                    record_size_hints(Path(_fdir), len(_fimgs))
                                    print(f"[manga-dl] 复查: 章节 {_fid} 磁盘完整 "
                                          f"({len(_fpages)}/{len(_fimgs)})，剔除失败", flush=True)
                                    continue
                                # R49o: 源站可取而磁盘缺失 → 复查自动补齐缺失页
                                # （原实现只对比不重下：瞬时缺页把任务永久判 error，
                                # 正是"明明能下却报失败"的根因）
                                print(f"[manga-dl] 复查: 章节 {_fid} 缺页补齐 "
                                      f"({len(_fpages)}/{len(_fimgs)})…", flush=True)
                                for _i in range(len(_fimgs)):
                                    # R67: 补页长循环低频检查点(每 5 页)
                                    if _i > 0 and _i % 5 == 0:
                                        _cpi = self._checkpoint(key)
                                        if _cpi == "gone":
                                            return
                                        if _cpi and self._apply_checkpoint(key, _cpi):
                                            return
                                    if _i in _fpages:
                                        continue
                                    for _try in range(2):
                                        try:
                                            dl.get(
                                                _fimgs[_i], comic_id, _fid, _i,
                                                priority="download",
                                                cancel_check=lambda: bool(
                                                    self._checkpoint(key)))
                                            break
                                        except BadImageError:
                                            break
                                        except Exception:
                                            cp = self._checkpoint(key)
                                            if cp == "gone" or self._apply_checkpoint(key, cp):
                                                return
                                            if _try == 0:
                                                time.sleep(2.0)
                                _fpages2 = (_downloaded_page_indices(_fdir) if is_processed_dir_current(
                                    _fdir, ad, _fid, comic_id) else set())
                                if _fpages2 == _expected_pages:
                                    from .reserve_budget import record_size_hints
                                    record_size_hints(Path(_fdir), len(_fimgs))
                                    print(f"[manga-dl] 复查: 章节 {_fid} 补齐完成 "
                                          f"({len(_fpages2)}/{len(_fimgs)})，剔除失败",
                                          flush=True)
                                    continue
                                _real_fail.append(_fid)
                            except Exception as _re:
                                # R49o: 不按错误文本猜测"永久移除"——一律可重试失败
                                _real_fail.append(_fid)
                                print(f"[manga-dl] 复查: 章节 {_fid} 复查异常: "
                                      f"{type(_re).__name__}: {_re}", flush=True)
                        cp = self._checkpoint(key)
                        if cp == "gone" or self._apply_checkpoint(key, cp):
                            return
                        failed = len(_real_fail)
                        with self._lock:
                            t = self._tasks.get(key)
                            if t:
                                t["failed_chapters"] = failed
                                if _real_fail:
                                    t["failed_ids"] = _real_fail
                                else:
                                    t["failed_ids"] = []
                                if _removed:
                                    t.setdefault("removed_chapters", 0)
                                    t["removed_chapters"] += len(_removed)
                                    t.setdefault("removed_ids", [])
                                    t["removed_ids"] = list(
                                        (t.get("removed_ids") or [])[:0]
                                        + _removed)[:50]
                        if not failed:
                            _note = ""
                            if _removed:
                                _note = (f"{len(_removed)} 章已从源站移除"
                                         f"（Chapter not found），永久缺失非下载遗漏")
                            self._write_library(ad, key, title, cover, total,
                                                images_done)
                            # Publish the terminal task state only after the
                            # durable library index and its refresh hook have
                            # completed. UI pollers use "done" as permission to
                            # stop polling and reload the downloaded catalog.
                            self._mark_done(key, "done", images_done=images_done,
                                            eta=0)
                            if _note:
                                with self._lock:
                                    t = self._tasks.get(key)
                                    if t:
                                        t["note"] = _note
                            print(f"[manga-dl] 复查后任务完成: {key}"
                                  + (f"({_note})" if _note else ""), flush=True)
                        else:
                            stages = {"chapter": "章节", "image": "取图"}
                            detail = "；".join(f"{stages[k]}：{v}" for k, v in failure_samples.items())
                            _err = f"{failed} 个章节下载失败" + (f"（{detail}）" if detail else "") + "，可继续下载"
                            if _removed:
                                _err += f"；另有 {len(_removed)} 章已被源站移除"
                            self._mark_done(key, "error", error=_err)
                            self._write_library(ad, key, title, cover, total,
                                                images_done)
                    else:
                        # R38: done 但含源站坏页 → 状态 done + 说明（坏页永久性，
                        # 不再把任务标 error 误导用户反复重启）
                        with self._lock:
                            t = self._tasks.get(key)
                            _bad_n = int((t or {}).get("bad_page_chapters") or 0)
                            _bad_c = int((t or {}).get("bad_page_count") or 0)
                        self._write_library(ad, key, title, cover, total, images_done)
                        self._mark_done(key, "done", images_done=images_done, eta=0)
                        if _bad_n:
                            _note = (f"{_bad_n} 章共 {_bad_c} 页为源站坏页"
                                     f"（占位图/已删除，非下载遗漏）")
                            print(f"[manga-dl] 任务完成(含坏页说明): {key} - {_note}",
                                  flush=True)
                            with self._lock:
                                t = self._tasks.get(key)
                                if t:
                                    t["note"] = _note
                else:
                    self._mark_done(key, "stopped", error="")
            except Exception as e:
                _report_worker_error(e)
                # P2-8: error 字段只存脱敏稳定文案（经 API 回客户端），
                # 完整异常（可能含 URL/内网地址/凭据片段）只进日志
                print(f"[manga-dl] worker {key} 任务异常: "
                      f"{type(e).__name__}: {e}\n{traceback.format_exc()}",
                      flush=True)
                # 磁盘类错误给可行动原因（与小说任务同一归因，见 app_utils）
                from ..app_utils import disk_error_text as _disk_text
                _disk = _disk_text(e)
                _library_error = isinstance(e, MangaLibraryWriteError)
                self._mark_done(key, "error",
                                error=_disk or (str(e) if _library_error else
                                                "下载过程异常中断，可重新启动续传"),
                                stop_reason=_disk or (str(e) if _library_error else
                                    "下载过程异常中断（已下载的图片保留，可点「继续」）"))
        except Exception as e:
            _report_worker_error(e)
            # 启动期异常兜底：主体 try 之前的失败（适配器构造/导入等）
            print(f"[manga-dl] worker {key} 未捕获异常: "
                  f"{type(e).__name__}: {e}\n{traceback.format_exc()}",
                  flush=True)
            from ..app_utils import disk_error_text as _disk_text
            _disk = _disk_text(e)
            self._mark_done(key, "error",
                            error=_disk or (str(e) if isinstance(
                                e, MangaLibraryWriteError) else
                                "下载过程异常中断，可重新启动续传"),
                            stop_reason=_disk or (str(e) if isinstance(
                                e, MangaLibraryWriteError) else
                                "下载过程异常中断（已下载的图片保留，可点「继续」）"))
        finally:
            # P1-1: 已启动 worker 的槽位在这里释放——正常完成/cancel/pause/
            # gone/异常五条退出路径在此精确递减一次并踢起队列。
            # （递减曾放在 _mark_done："gone" 等 5 处直接 return 的分支
            # 不经 _mark_done → 泄漏；漏 2 次后 _active 卡满 MAX_PARALLEL，
            # 进程余生不再启动任何下载）
            try:
                _img_ex.shutdown(wait=False, cancel_futures=True)      # 流水线预取线程（若在）
            except Exception:
                pass
            with self._lock:
                self._release_worker_locked(key)
            self._kick_workers()

    def _write_library(self, ad, key, title, cover, total, images, *, tag_directory=None, tag_origin=None, tag_created=True):
        """写入书库记录（data/manga/_library.json）
        R29(技术评审5.3): 全程持锁 + 原子替换——并发任务完成时
        后写入者不再覆盖先写入者的更新。坏 JSON 先保留原始字节并从上一
        个有效 .bak 恢复；两者都不可信时拒绝覆盖，交由 worker 标记可恢复失败。"""
        lib_p = self._get_library_file()
        backup_path = lib_p + ".bak"
        source, comic_id = key.split(":", 1)
        with self._lock:
            if not os.path.exists(lib_p):
                if os.path.exists(backup_path):
                    try:
                        lib = _read_library_list(backup_path)
                    except Exception as backup_error:
                        _preserve_corrupt_library(backup_path)
                        raise MangaLibraryWriteError(
                            "书库索引备份损坏；备份原件已保留，下载图片未删除，"
                            "请恢复书库数据后重试") from backup_error
                else:
                    lib = []
            else:
                try:
                    lib = _read_library_list(lib_p)
                except Exception as primary_error:
                    corrupt_path = _preserve_corrupt_library(lib_p)
                    try:
                        lib = _read_library_list(backup_path)
                    except Exception as backup_error:
                        raise MangaLibraryWriteError(
                            "书库索引损坏且没有可用备份；原件已保留，下载图片未删除，"
                            "请恢复书库备份后重试") from backup_error
                    print(f"[manga-dl] 书库索引已从有效备份恢复；损坏原件保存在 "
                          f"{corrupt_path}（{type(primary_error).__name__}）", flush=True)
            previous_lib = [dict(item) for item in lib]
            # 合并旧记录：增量/补充下载不能用较小的本次计数覆盖全量数据。
            old = next((x for x in lib if x.get("source") == source
                        and x.get("comic_id") == comic_id), None)
            if old:
                images = max(int(old.get("images") or 0), int(images or 0))
                total = max(int(old.get("chapters") or 0), int(total or 0))
            identity = import_tags.work_id("manga", comic_id, source)
            prior = old
            if prior is None and source in ("copymanga", "copymanga_web", "jm"):
                prior = next((row for row in lib if import_tags.work_id(
                    "manga", str(row.get("comic_id")), row.get("source")) == identity), None)
            origin = prior.get("tag_intake") if prior is not None else tag_origin
            if prior is None and not origin and tag_created:
                origin = import_tags.provenance(import_tags.download_source(source, comic_id),
                                                "cbz" if source == "local_cbz" else "download")
            now = time.time()
            now_ms = int(now * 1000)
            now_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
            added_ms = old.get("added_at_ms") if old is not None else now_ms
            lib = [x for x in lib if not (x.get("source") == source
                                          and x.get("comic_id") == comic_id)]
            lib.append({"source": source, "comic_id": comic_id, "title": title,
                        "cover": cover or (old or {}).get("cover", ""),
                        "chapters": total, "images": images, "status": "done",
                        "downloaded_at": now_str, "downloaded_at_ms": now_ms,
                        **({"added_at_ms": added_ms} if added_ms is not None else {}),
                        **({"tag_intake": origin} if origin else {}),
                        "source_name": getattr(ad, "name", source)})
            # 先原子备份当前有效代，再原子替换主记录；任何一步失败都不会
            # 误报成功。下载媒体本身保留，可在修复索引后安全续传/重试。
            atomic_write(backup_path, previous_lib)
            atomic_write(lib_p, lib)
        import_tags.intake(tag_directory or Path(lib_p).parent.parent, identity, origin)
        # B03: 写库成功 → 通知 server 增量重扫该部快照（锁外）。
        _hook = library_change_hook
        if _hook:
            try:
                _hook(source, comic_id)
            except Exception:
                pass

    # ── 路径辅助（由外部注入）──
    _cache_root = None
    _state_dir = None
    _library_file = None

    def _get_cache_root(self):
        return self._cache_root or "data/manga/_cache"

    def _get_downloads_root(self):
        """下载图片目录（永久保留，与临时缓存隔离）。优先级：
        配置的 downloads_root > data/manga/downloads"""
        if getattr(self, "_downloads_root", None):
            return self._downloads_root
        return "data/manga/downloads"

    def _get_state_dir(self):
        return self._state_dir or "data/manga/_state"

    def _get_library_file(self):
        return self._library_file or "data/manga/_library.json"

    def configure(self, cache_root=None, state_dir=None, library_file=None,
                  downloads_root=None):
        self._cache_root = cache_root
        self._state_dir = state_dir
        self._library_file = library_file
        self._downloads_root = downloads_root
        return self


manager = None


def get_manager():
    global manager
    if manager is None:
        manager = DownloadManager()
    return manager
