"""API 35 fixture. Only MangaDex upstream JSON and image bytes are supplied."""
import hashlib
import json
import shutil
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from PIL import Image, ImageDraw

from engine.app_utils import update_json
from engine.manga import downloader, mangadex
from server import state


def sheet(chapter, page):
    """A numbered sounding sheet for the survey crew; equal chapter labels have distinct plates."""
    ink = (221, 57, 153) if (chapter, page) == ("n3", 3) else (42, 110, 115)
    image = Image.new("RGB", (160, 235), "#f9f3e4")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 159, 40), fill=ink)
    draw.text((8, 6), "HARBOUR SURVEY", fill="white")
    draw.text((8, 23), f"PLATE {chapter.upper()}  /  P{page}", fill="white")
    draw.text((8, 51), "Estuary cross-section", fill="#253c44")
    for y in range(80, 170, 15):
        draw.line((8, y, 152, y), fill="#d1c9b4")
    depths = [(10, 95 + page), (35, 107), (60, 120 + page * 5), (86, 145),
              (110, 133 - page * 4), (134, 111), (150, 100)]
    draw.polygon([*depths, (150, 167), (10, 167)], fill="#9ac4c2")
    draw.line(depths, fill="#254956", width=2)
    for x, y in depths:
        draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=ink)
    draw.text((8, 183), "Field log  /  3 sheets", fill="#253c44")
    draw.line((8, 203, 150, 203), fill=ink, width=2)
    draw.text((8, 210), f"Station {page} verified", fill="#253c44")
    data = BytesIO()
    image.resize((480, 705), Image.Resampling.NEAREST).save(data, format="PNG")
    return data.getvalue()


class Survey:
    rows = (
        ("n1", "1", "海堤", "1"), ("n2", "2", "", "1"),
        ("other3", "3", "河口", "1"), ("n3", "3", "河口", "2"),
        ("side", "3", "番外 夜测", "2"), ("vol", "第3卷", "", None),
        ("n5", "5", "返航", "2"),
    )

    def __init__(self, key, title, old_title):
        self.key, self.title = key, title
        self.cache = Path(state.MANGA_CACHE_DIR, "mangadex", key)
        base = Path(state.MANGA_DOWNLOADS_DIR)
        self.old, self.new = base / "baozi" / key, base / "mangadex" / key
        self.old.mkdir(parents=True)
        old_rows = [("a", "第1话 海堤"), ("c", "第03話 潮位"), ("v", "第3卷"), ("s", "第3话 番外"),
                    ("night", "3: 番外 夜测"), ("x", "海域附图")]
        (self.old / "_info.json").write_text(json.dumps({
            "id": key, "source": "baozi", "title": old_title,
            "chapters": [{"id": i, "name": name, "download_page_count": 3} for i, name in old_rows],
        }))
        self.pages = {f"{i}-{n}.png": sheet(i, n) for i, *_ in self.rows for n in range(1, 4)}
        for i, _ in old_rows:
            folder = self.old / i
            folder.mkdir()
            for n in range(3):
                (folder / f"{n:04}.png").write_bytes(sheet("old-" + i, n + 1))
        self.transferred = []
        self.offline = False
        self.network_after_disconnect = []
        self.patch = ExitStack()
        self.patch.enter_context(patch.object(mangadex, "_get", self.api))
        self.patch.enter_context(patch.object(downloader, "_fetch_image_checked_unlimited", self.image))
        # Only the original page count has been seen online; no target media exist yet.
        state._get_chapter_images(mangadex.MangaDex(), "mangadex", key, "n3")

    def old_digest(self):
        return {p.relative_to(self.old).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.old.rglob("*") if p.is_file()}

    def check(self, url):
        if self.offline:
            self.network_after_disconnect.append(url)
            raise OSError("测绘漫画源已断开")

    def api(self, url, **kwargs):
        self.check(url)
        path = urlsplit(url).path
        if path == f"/manga/{self.key}":
            return {"data": {"id": self.key, "attributes": {"title": {"zh": self.title}}}}
        if path == f"/manga/{self.key}/feed":
            data = [{"id": i, "attributes": {"chapter": n, "title": title, "volume": group}}
                    for i, n, title, group in self.rows]
            return {"data": data, "total": len(data), "offset": 0}
        prefix = "/at-home/server/"
        ident = path.removeprefix(prefix)
        assert path.startswith(prefix) and ident in {r[0] for r in self.rows}, path
        return {"baseUrl": "https://uploads.mangadex.org", "chapter": {
            "hash": "cab021", "data": [f"{ident}-{n}.png" for n in range(1, 4)]}}

    def image(self, url, headers, *args, **kwargs):
        self.check(url)
        base = "https://uploads.mangadex.org/data/cab021/"
        assert url.startswith(base), url
        filename = url[len(base):]
        self.transferred.append(filename)
        return SimpleNamespace(status_code=200, headers={"Content-Type": "image/png"},
                               content=self.pages[filename])

    def verify_download(self, ids):
        expected = ids.split(",")
        assert sorted(self.transferred) == sorted(f"{i}-{n}.png" for i in expected for n in range(1, 4)), self.transferred
        for i in expected:
            pages = sorted((self.new / i).glob("[0-9]*.*"))
            assert [p.read_bytes() for p in pages] == [
                self.pages[f"{i}-{n}.png"] for n in range(1, 4)]
        assert {p.name for p in self.new.iterdir() if p.is_dir()} == set(expected)

    def close(self):
        try:
            manager = state._manga_dl
            with manager._lock:
                worker = manager._threads.get(f"mangadex:{self.key}")
            if worker is not None:
                worker.join(20)
                assert not worker.is_alive()
            manager.delete(f"mangadex:{self.key}")
            from server import manga_api

            with manager._lock:
                update_json(manga_api.MANGA_LIBRARY_FILE, lambda rows: [
                    row for row in rows if (row.get("source"), row.get("comic_id")) != ("mangadex", self.key)
                ], [])
        finally:
            self.patch.close()
            for folder in (self.old, self.new, self.cache):
                if folder.exists():
                    shutil.rmtree(folder)
