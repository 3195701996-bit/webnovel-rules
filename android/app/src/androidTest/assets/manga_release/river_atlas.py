"""MangaDex upstream for one adult hydrographic atlas. The real adapter, queue and engine stay active."""
import base64
import json
from contextlib import ExitStack
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from engine.manga import downloader, mangadex


class RiverAtlas:
    def __init__(self, book, encoded, generation):
        self.book = book
        self.pages = {k: base64.b64decode(v) for k, v in json.loads(encoded).items()}
        self.generation = generation
        self.feeds = 0
        self.images = []
        self.lock = Lock()
        self.original_get = mangadex._get
        self.original_image = downloader._fetch_image_checked_unlimited
        self.restore = ExitStack()
        self.restore.enter_context(patch.object(mangadex, "_get", self.get))
        self.restore.enter_context(patch.object(downloader, "_fetch_image_checked_unlimited", self.image))

    def release_id(self, name):
        return str(uuid5(UUID(self.book), name))

    def publish(self, generation):
        assert generation == self.generation + 1
        self.generation = generation

    def rows(self):
        data = [("a1", "1", "zh", "first"), ("b1", "1", "zh", "second"), ("e1", "1", "en", "")]
        if self.generation >= 2:
            data.extend([("a2", "2", "zh", "first"), ("b2", "2", "zh", "second"),
                         ("e2", "2", "en", ""), ("b3", "3", "zh", "second")])
        if self.generation >= 3:
            data.extend([("b4", "4", "zh", "second"), ("e4", "4", "en", "")])
        return data

    def get(self, url, *args, **kwargs):
        path = urlsplit(url).path
        if path == "/manga/" + self.book:
            return {"data": {"id": self.book, "attributes": {"title": {"en": "河口水文图志"},
                        "description": {"en": "河口测绘组复核疏浚合同的水尺记录。"}}}}
        if path == f"/manga/{self.book}/feed":
            self.feeds += 1
            rows = []
            for key, chapter, lang, group in self.rows():
                rel = [{"type": "scanlation_group", "id": group,
                        "attributes": {"name": {"first": "河口译组", "second": "船厂译组"}[group]}}] if group else []
                rows.append({"id": self.release_id(key), "relationships": rel if self.generation else [],
                             "attributes": {"chapter": chapter, "volume": "1", "publishAt": "2020-02-01T00:00:00Z",
                                            "translatedLanguage": lang if self.generation else ""}})
            return {"data": rows, "total": len(rows), "offset": 0}
        for key, *_ in self.rows():
            release = self.release_id(key)
            if path == "/at-home/server/" + release:
                final = "handover" if key.startswith("b") else "benchmark"
                return {"baseUrl": "https://test.mangadex.network", "chapter":
                        {"hash": release.replace("-", ""), "data": ["soundings.png", final + ".png"]}}
        return self.original_get(url, *args, **kwargs)

    def image(self, url, *args, **kwargs):
        parts = urlsplit(url)
        if parts.hostname != "test.mangadex.network":
            return self.original_image(url, *args, **kwargs)
        _, _, digest, filename = parts.path.split("/")
        with self.lock:
            self.images.append(str(UUID(digest)) + "/" + filename)
        return SimpleNamespace(status_code=200, headers={"Content-Type": "image/png"},
                               content=self.pages[filename.removesuffix(".png")])

    def evidence(self):
        with self.lock:
            return json.dumps({"feeds": self.feeds, "images": self.images})

    def close(self):
        self.restore.close()
