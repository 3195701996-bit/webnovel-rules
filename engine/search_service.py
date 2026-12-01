"""搜索服务：慢源管理 + 单源搜索 + 详情增强（供普通/流式搜索共用）"""
import time
import threading
from engine.app_utils import _norm
from . import source_versions
from .crawler import SourceCrawler
from .config import (SEARCH_SOURCE_TIMEOUT, ENHANCE_MAX_WORKERS,
                     ENHANCE_WAIT_SECONDS, SLOW_COOLDOWN)


class SlowSourceTracker:
    """慢源记忆（R14 Kimi 加固）：失败计数退避 + 成功清除 + 延迟平滑"""

    MAX_FAIL_MULTIPLIER = 5   # 最大失败乘数
    LATENCY_ALPHA = 0.3       # 延迟滑动平均：新值权重

    def __init__(self):
        self._slow = {}       # uid -> {ts, reason, fail_count}
        self._latency = {}    # uid -> 平滑耗时秒
        self._lock = threading.Lock()

    def mark_slow(self, uid, reason):
        with self._lock:
            rec = self._slow.get(uid)
            if rec is None:
                rec = {"ts": time.time(), "reason": reason, "fail_count": 1}
            else:
                rec["ts"] = time.time()
                rec["reason"] = reason
                rec["fail_count"] = min(rec.get("fail_count", 1) + 1,
                                        self.MAX_FAIL_MULTIPLIER)
            self._slow[uid] = rec

    def mark_ok(self, uid):
        """成功调用：清除慢源记录（重置退避）"""
        with self._lock:
            self._slow.pop(uid, None)

    def record_latency(self, uid, seconds):
        with self._lock:
            old = self._latency.get(uid)
            self._latency[uid] = (seconds if old is None
                                  else old * (1 - self.LATENCY_ALPHA) + seconds * self.LATENCY_ALPHA)

    def is_skippable(self, uid):
        with self._lock:
            rec = self._slow.get(uid)
            if rec is None:
                return False
            ts = rec["ts"]
            fail_count = rec.get("fail_count", 1)
        cooldown = SLOW_COOLDOWN * fail_count  # 指数退避
        return time.time() - ts < cooldown

    def latency_of(self, uid, default=5.0):
        with self._lock:
            return self._latency.get(uid, default)

    def snapshot(self):
        with self._lock:
            return dict(self._slow), dict(self._latency)


class SearchWorker:
    """单个书源搜索执行器（慢源记录/延迟画像 + 每源业务 deadline 熔断）

    P1-3：内层限时线程池已删除——search_one 在调用线程（外层池 worker）
    内同步执行搜索，不再 submit 到第二层池（旧实现一次搜索峰值 70+ 线程）。
    单源时限改由业务 deadline 保证：适配器搜索包在 _deadline_scope 内，
    到点后下一次网络操作立即抛 DeadlineExceeded（fetcher 重试退避链
    随之中止），被外层 wait 放弃的请求不再在后台烧完整条重试链。
    """

    def __init__(self, tracker):
        self.tracker = tracker

    def _raw_search(self, source, keyword):
        c = SourceCrawler(source)
        if not getattr(c.adapter, "preserve_search_text", False):
            keyword = _norm(keyword)
        if c.adapter is not None:
            # 单源业务 deadline（线程本地，异常安全）：贯穿 适配器._get →
            # fetcher._request 的 deadline 参数，到点熔断后续网络操作。
            # quanben/quanben_io 的代理重试循环同样自检 _deadline 提前退出。
            with c.adapter._deadline_scope(SEARCH_SOURCE_TIMEOUT):
                return c.search(keyword)
        # 规则引擎兜底路径（crawler.search 自带 timeout=6/retries=0 快速失败，
        # 且当前无启用源走此路径），不在此处接线 deadline（需改 crawler）
        return c.search(keyword)

    def search_one(self, source, keyword, tag="search"):
        return self.search_with_status(source, keyword, tag)[0]

    def search_with_status(self, source, keyword, tag="search"):
        """Return this request's books and failure reason. A successful miss is healthy."""
        uid = source.get("uid", "")
        t0 = time.time()
        try:
            books = self._raw_search(source, keyword)
        except Exception as e:
            print(f"[{tag}] {source.get('bookSourceName')}: {type(e).__name__}: {e}", flush=True)
            # 2026-09-15（真断网）：本机没有路由时（飞行模式/无信号），只记
            # "URLError" 这类类型名既看不懂、又会把本机没网说成源站问题。
            # 如实写成"本机网络不可达"（engine/neterr.py）。
            from . import neterr as _ne
            _kind = _ne.classify(e)
            reason = _ne.reason_for(_kind) if _kind else type(e).__name__
            self.tracker.mark_slow(uid, reason)
            return [], reason
        el = time.time() - t0
        if el >= SEARCH_SOURCE_TIMEOUT:
            print(f"[{tag}] {source.get('bookSourceName','?')} "
                  f"超时({SEARCH_SOURCE_TIMEOUT}s) 按慢源处理", flush=True)
            if books:
                # 源只是慢、非死：清除慢源标记（对齐旧版 watch 线程
                # "后台最终成功则清除"语义），但本次结果仍按超时丢弃
                self.tracker.mark_ok(uid)
            else:
                self.tracker.mark_slow(uid, f"超时{SEARCH_SOURCE_TIMEOUT}s")
            return [], f"超时{SEARCH_SOURCE_TIMEOUT}s"
        self.tracker.record_latency(uid, el)
        self.tracker.mark_ok(uid)
        return books, ""


def toc_cache_key(source, book_url):
    """Scope persistent TOCs and in-flight fetches to the rules used by the caller."""
    return "toc:v2:" + source_versions.digest([
        source.get("uid"), source_versions.rules(source), book_url,
    ])


def enhance_group(g, toc_cache, toc_ttl, lock=None, srcmap=None):
    """详情增强单组（章节数/最新章节/简介等），toc 缓存兜底。供搜索分组后用。
    srcmap：可选的 uid→source 预载映射（run_enhance 批量调用时避免每组
    find_source 都全量重读 sources 目录）"""
    from .source_mgr import find_source
    import re
    if not g.get('sources'):
        return
    src0 = g['sources'][0]
    # find_source 带 URL/名称回退（get_by_uid 精确匹配常落空 → 增强静默失效）
    _key = src0.get('source_uid', '') or src0.get('book_url', '')
    if srcmap is None:
        src = find_source(_key)
    else:
        src = srcmap.get(_key)
        if src is None and not src0.get('source_uid'):
            # A legacy result can omit the UID. Resolve its book URL only against
            # the rules that produced this search, including path-scoped rules.
            from urllib.parse import urlsplit
            url = urlsplit(_key)
            for candidate in srcmap.values():
                base = urlsplit(candidate.get("bookSourceUrl") or "")
                if base.netloc and base.netloc == url.netloc and (
                        url.path == base.path or url.path.startswith(base.path.rstrip("/") + "/")):
                    src = candidate
                    break
    if not src:
        return
    key = toc_cache_key(src, src0.get('book_url', ''))
    if lock:
        with lock:
            _tc = toc_cache.get(key)
    else:
        _tc = toc_cache.get(key)
    if _tc and time.time() - (_tc.get('ts') or 0) < toc_ttl:
        if _tc.get('chapter_count'):
            src0['chapter_count'] = _tc['chapter_count']
        if _tc.get('last_chapter'):
            src0['last_chapter'] = _tc['last_chapter']
        return
    try:
        c = SourceCrawler(src)
        book = c.get_book(src0.get('book_url', ''), fast=True)
        if getattr(book, 'content_topics', None) is not None:
            src0['content_topics'] = book.content_topics
        if book.chapter_count:
            src0['chapter_count'] = book.chapter_count
        if book.last_chapter:
            src0['last_chapter'] = book.last_chapter
        if book.update_time:
            src0['update_time'] = book.update_time
        if book.word_count:
            src0['word_count'] = book.word_count
        if not g.get('intro') and book.intro:
            _bi = book.intro
            if re.search(r'\$1|\}\}', _bi) or len(_bi) < 12:
                _bi = ''
            else:
                _bi = re.sub(r'<br\s*/?>|</?[a-z]+>', '', _bi).strip()
            if _bi:
                g['intro'] = _bi
        if not g.get('author') and book.author:
            g['author'] = re.sub(r'^\s*(作者|作\s*者)[:：\s]+', '',
                                 book.author).strip() or book.author
        if not g.get('cover') and book.cover:
            g['cover'] = book.cover
    except Exception:
        pass


def run_enhance(groups, toc_cache, toc_ttl, lock=None, srcmap=None):
    """并发详情增强全部组，总时限内完成"""
    from concurrent.futures import ThreadPoolExecutor as TPE, wait
    # R47 性能：批量增强时预载 uid→source 映射一次，避免每组 find_source
    # 都全量读 sources 目录（30 组 = 30 次目录扫描 + 全量 JSON 解析）
    if srcmap is None:
        from .source_mgr import load_enabled
        srcmap = {s.get("uid", ""): s for s in load_enabled()}
    srcmap = {**{(s.get("bookSourceUrl") or "").rstrip("/"): s for s in srcmap.values()}, **srcmap}
    def cached_first(group):
        editions = group.get("sources") or []
        if not editions:
            return 1
        edition = editions[0]
        url = edition.get("book_url", "")
        source = srcmap.get(edition.get("source_uid") or url)
        return 0 if source and toc_cache_key(source, url) in toc_cache else 1

    sorted_g = sorted(groups, key=cached_first)
    ex = TPE(max_workers=ENHANCE_MAX_WORKERS)
    try:
        futs = [ex.submit(enhance_group, g, toc_cache, toc_ttl, lock, srcmap)
                for g in sorted_g]
        done, pending = wait(futs, timeout=ENHANCE_WAIT_SECONDS)
        for f in done:
            try:
                f.result()
            except Exception:
                pass
        for f in pending:
            f.cancel()
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
