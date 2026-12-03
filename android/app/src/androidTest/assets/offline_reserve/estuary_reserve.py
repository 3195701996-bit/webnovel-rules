"""Extend the shared test upstream with a multi-page river survey and a radio-controlled interruption."""
from time import monotonic, sleep

CHAPTERS = {str(n * 97): (f"第{n}话 水尺", ["soundings", "benchmark", "handover"])
            for n in range(1, 25)}
CATALOGS = [tuple(CHAPTERS), tuple(cid for cid in CHAPTERS if cid != str(21 * 97))]


class ReserveEstuary(EstuarySource):
    def __init__(self, book, encoded_pages, connectivity, hold):
        self.connectivity = connectivity
        self.hold = hold
        self.freeze_middle = False
        super().__init__(book, encoded_pages)

    def check_online(self, url):
        if self.connectivity.getActiveNetwork() is None:
            self.offline_attempts.append(url)
            raise OSError("测绘源随模拟器断网")

    def hold_middle(self):
        self.freeze_middle = True

    def image(self, url, *args, **kwargs):
        if self.freeze_middle and url == f"{self.image_prefix}{22 * 97}/benchmark.png":
            # Keep the middle page in flight while the surrounding pages reach permanent storage.
            deadline = monotonic() + 90
            while monotonic() < deadline:
                sleep(.1)
            raise TimeoutError("验收进程未按预期终止")
        if (self.hold and url.startswith(self.image_prefix + str(22 * 97) + "/")
                and not url.endswith("/soundings.png")):
            deadline = monotonic() + 45
            while self.connectivity.getActiveNetwork() is not None:
                if monotonic() > deadline:
                    raise TimeoutError("未收到设备断网事件")
                sleep(.05)
        return super().image(url, *args, **kwargs)

    def first_page_path(self, cid):
        from server.state import MANGA_DOWNLOADS_DIR
        return str(Path(MANGA_DOWNLOADS_DIR, "baozi", self.book, cid, "0000.png"))
