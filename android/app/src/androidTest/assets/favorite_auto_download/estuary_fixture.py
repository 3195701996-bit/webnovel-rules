"""Synthetic upstream responses for one edition of the real Baozi adapter."""

import base64
import json
import shutil
from contextlib import ExitStack
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch

from engine.manga import baozi, downloader

# The two inspectors are adults reconciling a dredging contract at the end of a night shift.
CHAPTERS = {
    "10": ("第1话 接班", ["soundings"]),
    "20": ("第2话 旧合同", ["benchmark"]),
    "30": ("第3话 复核吃水", ["soundings", "benchmark"]),
    "40": ("第4话 双方签认", ["handover"]),
    "90": ("番外 夜班手记", ["nightwatch"]),
    "200": ("第2话 旧合同", ["benchmark"]),
}
CATALOGS = [("10", "20"), ("10", "20", "30"), ("10", "200", "30", "40", "90")]


class EstuarySource:
    def __init__(self, book, encoded_pages):
        self.book = book
        self.pages = {name: base64.b64decode(raw) for name, raw in json.loads(encoded_pages).items()}
        self.detail_url = f"{baozi.BASE}/comic/{book}"
        self.chapter_urls = {baozi.APP_CHAPTER.format(cid=book, ep=cid): cid for cid in CHAPTERS}
        self.image_prefix = f"https://estuary-pages.invalid/{book}/"
        self.subscription_files = ()
        self.generation = 0
        self.offline = False
        self.transfers = []
        self.offline_attempts = []
        self.lock = Lock()

        self.restore = ExitStack()
        self.upstream_html = baozi._fetch
        self.upstream_image = downloader._fetch_image_checked_unlimited
        try:
            self.restore.enter_context(patch.object(baozi, "_fetch", self.html))
            self.restore.enter_context(patch.object(downloader, "_fetch_image_checked_unlimited", self.image))
        except BaseException:
            self.restore.close()
            raise

    def publish(self, generation):
        with self.lock:
            assert generation == self.generation + 1 and generation < len(CATALOGS)
            self.generation = generation

    def disconnect(self):
        with self.lock:
            self.offline = True

    def check_online(self, url):
        if self.offline:
            self.offline_attempts.append(url)
            raise OSError("测绘书目已离线")

    def html(self, url, *args, **kwargs):
        if self.book not in url:
            return self.upstream_html(url, *args, **kwargs)
        with self.lock:
            self.check_online(url)
            if url == self.detail_url:
                rows = "".join(
                    f'<a href="?chapter_slot={cid}"><div><span>{CHAPTERS[cid][0]}</span></div></a>'
                    for cid in reversed(CATALOGS[self.generation])
                )
                return ('<h1>船闸交接簿</h1><h2 class="comics-detail__author">河口测绘组</h2>'
                        '<p class="comics-detail__desc">三十八岁的测量工程师与四十六岁的船长核对疏浚合同和夜班水尺记录。</p>'
                        f'<div class="comics-chapters">{rows}</div>')
            cid = self.chapter_urls[url]
            items = "".join(
                f'<img class="comic-contain__item" src="{self.image_prefix}{cid}/{name}.png">'
                for name in CHAPTERS[cid][1]
            )
            return f'<div class="comic-contain"><div class="chapter-img">{items}</div></div>'

    def image(self, url, headers, *args, **kwargs):
        if not url.startswith(self.image_prefix):
            return self.upstream_image(url, headers, *args, **kwargs)
        with self.lock:
            self.check_online(url)
            cid, filename = url[len(self.image_prefix):].split("/")
            name = filename.removesuffix(".png")
            assert name in CHAPTERS[cid][1] and filename == name + ".png"
            self.transfers.append(f"{cid}/{name}")
            return SimpleNamespace(status_code=200, headers={"Content-Type": "image/png"}, content=self.pages[name])

    def evidence(self):
        with self.lock:
            return json.dumps({"transfers": self.transfers, "offline_attempts": self.offline_attempts})

    def join_worker(self):
        # A done task may still own its worker slot while unwinding. Only observe the real thread.
        from server.state import _manga_dl
        with _manga_dl._lock:
            thread = _manga_dl._threads.get(f"baozi:{self.book}")
        if thread is not None:
            thread.join(20)
            assert not thread.is_alive(), "测绘书下载线程未退出"

    def remember_subscription(self):
        # Keep this run's paths for teardown even if a regression drops the subscription ID.
        from server import manga_api, manga_auto_download, manga_inbox

        favorites = Path(manga_api.MANGA_FAV_FILE)
        token = json.loads(favorites.read_bytes())[f"baozi:{self.book}"]["inbox_subscription"]
        snapshot = manga_inbox.snapshot_path(favorites, "baozi", self.book, token)
        self.subscription_files = (snapshot, manga_auto_download.policy_path(snapshot))

    def remove_test_files(self):
        from server import state

        for path in self.subscription_files:
            path.unlink(missing_ok=True)
        cache = Path(state.MANGA_CACHE_DIR, "baozi", self.book)
        if cache.is_dir():
            shutil.rmtree(cache)

    def close(self):
        self.restore.close()
