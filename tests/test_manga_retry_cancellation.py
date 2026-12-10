"""A user pause during network failure must stop further image retries."""
import io
import threading
from types import SimpleNamespace

import pytest
from PIL import Image

from engine.manga import downloader as module


class Adapter:
    key = "retry-cancellation"
    concurrent = 1

    def __init__(self):
        self.notes = []

    def image_headers(self, url):
        return {}

    def image_url(self, url):
        return url

    def note_image_result(self, url, seconds, ok):
        self.notes.append(ok)


def image_response():
    stream = io.BytesIO()
    Image.new("RGB", (1200, 1800), (40, 80, 120)).save(stream, format="JPEG")
    return SimpleNamespace(status_code=200, headers={"Content-Type": "image/jpeg"},
                           content=stream.getvalue())


@pytest.mark.parametrize("successful_response", [False, True])
def test_cancellation_during_transport_never_retries_or_writes_and_can_resume(
        tmp_path, monkeypatch, successful_response):
    adapter = Adapter()
    downloader = module.ImageDownloader(adapter, str(tmp_path), min_interval=0)
    cancelled = threading.Event()
    calls = []
    response = image_response()

    def transport(*args, **kwargs):
        calls.append(args[0])
        cancelled.set()
        if successful_response:
            return response
        raise ConnectionError("offline fixture")

    monkeypatch.setattr(module, "fetch_image_checked", transport)
    with pytest.raises(module.ImageRequestCancelled):
        downloader.get("https://fixture.example/page.jpg", "comic", "chapter", 0,
                       cancel_check=cancelled.is_set)
    assert len(calls) == 1
    assert not list(tmp_path.rglob("*.jpg"))
    assert adapter.notes == [], "User cancellation is not evidence of a bad source"
    assert downloader._flight == {}, "Cancellation must release the single-flight identity"

    cancelled.clear()
    monkeypatch.setattr(module, "fetch_image_checked", lambda *a, **kw: response)
    content, path = downloader.get("https://fixture.example/page.jpg", "comic", "chapter", 0,
                                   cancel_check=cancelled.is_set)
    assert content == response.content
    with Image.open(path) as page:
        page.verify()
    assert adapter.notes == [True]


def test_user_pause_interrupts_retry_backoff_without_another_network_attempt(tmp_path, monkeypatch):
    downloader = module.ImageDownloader(Adapter(), str(tmp_path), min_interval=0)
    cancelled = threading.Event()
    backoff = threading.Event()
    calls, errors = [], []
    original_wait = module._wait_image_retry

    def fail(*args, **kwargs):
        calls.append(args[0])
        raise ConnectionError("offline fixture")

    def wait(seconds, check):
        backoff.set()
        original_wait(seconds, check)

    def run():
        try:
            downloader.get("https://fixture.example/page.jpg", "comic", "chapter", 0,
                           cancel_check=cancelled.is_set)
        except Exception as error:
            errors.append(error)

    monkeypatch.setattr(module, "fetch_image_checked", fail)
    monkeypatch.setattr(module, "_wait_image_retry", wait)
    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert backoff.wait(2)
        cancelled.set()
        worker.join(1)
        assert not worker.is_alive(), "Pause must not wait for the entire 1.5s backoff"
        assert len(calls) == 1
        assert len(errors) == 1 and isinstance(errors[0], module.ImageRequestCancelled)
        assert not list(tmp_path.rglob("*.jpg"))
    finally:
        cancelled.set()
        worker.join(3)


def test_uncancelled_requests_keep_existing_three_attempt_policy(tmp_path, monkeypatch):
    downloader = module.ImageDownloader(Adapter(), str(tmp_path), min_interval=0)
    calls, sleeps = [], []

    def fail(*args, **kwargs):
        calls.append(args[0])
        raise ConnectionError("offline fixture")

    monkeypatch.setattr(module, "fetch_image_checked", fail)
    monkeypatch.setattr(module.time, "sleep", sleeps.append)
    with pytest.raises(module.MangaError, match="offline fixture"):
        downloader.get("https://fixture.example/page.jpg", "comic", "chapter", 0)
    assert len(calls) == 3
    assert sum(sleeps) == pytest.approx(4.5)
    assert all(0 < value <= 0.1 for value in sleeps)


def test_pause_after_staging_discards_late_page_and_processing_marker(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    adapter = Adapter()
    adapter.PROCESS_VERSION = 1
    adapter.unscramble_image = lambda content, chapter, url: content
    downloader = module.ImageDownloader(adapter, str(tmp_path), min_interval=0)
    cancelled = threading.Event()
    staged = threading.Event()
    release = threading.Event()
    response = image_response()
    monkeypatch.setattr(module, "fetch_image_checked", lambda *a, **kw: response)
    valid = module._valid_image_header

    def while_staged(path):
        result = valid(path)
        if str(path).endswith(".tmp"):
            staged.set()
            assert release.wait(5)
        return result

    monkeypatch.setattr(module, "_valid_image_header", while_staged)
    args = ("https://fixture.example/page.jpg", "comic", "chapter", 0)
    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(downloader.get, *args, cancel_check=cancelled.is_set)
        try:
            assert staged.wait(5)
            cancelled.set()
        finally:
            release.set()
        with pytest.raises(module.ImageRequestCancelled):
            old.result(timeout=5)
    assert list((tmp_path / "chapter").iterdir()) == []
    assert adapter.notes == []
    cancelled.clear()
    _, path = downloader.get(*args, cancel_check=cancelled.is_set)
    assert (tmp_path / "chapter" / module.PROCESS_MARKER).is_file()
    with Image.open(path) as page:
        page.verify()
    assert adapter.notes == [True]


def test_cancelled_follower_does_not_wait_for_an_unrelated_live_reader(tmp_path, monkeypatch):
    downloader = module.ImageDownloader(Adapter(), str(tmp_path), min_interval=0)
    started, release, joined, cancelled = (threading.Event() for _ in range(4))
    result = {}
    response = image_response()
    original_wait = module._ImageFlight.wait

    def transport(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return response

    def wait(flight, timeout=None):
        joined.set()
        return original_wait(flight, timeout)

    def get(name, check=None):
        try:
            result[name] = downloader.get("https://fixture.example/page.jpg", "comic", "chapter", 0, cancel_check=check)
        except Exception as exc:
            result[name] = exc

    monkeypatch.setattr(module, "fetch_image_checked", transport)
    monkeypatch.setattr(module._ImageFlight, "wait", wait)
    leader = threading.Thread(target=get, args=("reader",))
    follower = threading.Thread(target=get, args=("old-prefetch", cancelled.is_set))
    leader.start()
    try:
        assert started.wait(2)
        follower.start()
        assert joined.wait(2)
        cancelled.set()
        follower.join(0.5)
        assert not follower.is_alive(), "Leaving a chapter must cancel its own wait, not the active reader"
        assert isinstance(result["old-prefetch"], module.ImageRequestCancelled)
        assert leader.is_alive(), "The remaining reader still owns this transport"
    finally:
        release.set()
        leader.join(3)
        if follower.ident is not None:
            follower.join(3)
    assert result["reader"][0] == response.content and downloader._flight == {}


def test_live_followers_share_one_successor_after_cancelled_prefetch(tmp_path, monkeypatch):
    adapter = Adapter()
    downloader = module.ImageDownloader(adapter, str(tmp_path), min_interval=0)
    started, release, cancelled = (threading.Event() for _ in range(3))
    joined = threading.Barrier(5)
    calls, results = [], {}
    response = image_response()
    original_wait = module._ImageFlight.wait

    def transport(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
            module._check_image_cancelled(kwargs.get("cancel_check"))
        return response

    waiting = set()
    def wait(flight, timeout=None):
        name = threading.current_thread().name
        if name not in waiting:
            waiting.add(name)
            joined.wait(timeout=3)
        return original_wait(flight, timeout)

    def get(name, check=None):
        try:
            results[name] = downloader.get("https://fixture.example/page.jpg", "comic", "chapter", 0,
                                           priority="prefetch" if check else "interactive", cancel_check=check)
        except Exception as exc:
            results[name] = exc

    monkeypatch.setattr(module, "fetch_image_checked", transport)
    monkeypatch.setattr(module._ImageFlight, "wait", wait)
    leader = threading.Thread(target=get, args=("old-prefetch", cancelled.is_set))
    followers = [threading.Thread(target=get, args=(str(i),), name=f"visible-{i}") for i in range(4)]
    leader.start()
    try:
        assert started.wait(2)
        for worker in followers:
            worker.start()
        joined.wait(timeout=3)
        cancelled.set()
        release.set()
        for worker in (leader, *followers):
            worker.join(3)
            assert not worker.is_alive()
        assert isinstance(results["old-prefetch"], module.ImageRequestCancelled)
        assert all(isinstance(results[str(i)], tuple) for i in range(4)), results
        assert len(calls) == 2, "Four live readers must share a single replacement, not four retries"
        assert adapter.notes == [True] and downloader._flight == {}
    finally:
        release.set()
        for worker in (leader, *followers):
            if worker.ident is not None:
                worker.join(4)


def test_pause_while_waiting_for_downloader_slot_releases_flight(tmp_path, monkeypatch):
    downloader = module.ImageDownloader(Adapter(), str(tmp_path), min_interval=0, concurrency=1)
    cancelled = threading.Event()
    errors, calls = [], []
    monkeypatch.setattr(module, "fetch_image_checked", lambda *a, **k: calls.append(a))
    assert downloader._sem.acquire(False)

    def get():
        try:
            downloader.get("https://fixture.example/page.jpg", "comic", "chapter", 0, cancel_check=cancelled.is_set)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=get)
    worker.start()
    try:
        deadline = module.time.monotonic() + 2
        while module.time.monotonic() < deadline and not downloader._flight:
            worker.join(0.01)
        assert downloader._flight
        cancelled.set()
        worker.join(0.5)
        assert not worker.is_alive(), "Pause must not require another transfer to release its slot"
        assert len(errors) == 1 and isinstance(errors[0], module.ImageRequestCancelled)
        assert not calls and downloader._flight == {}
    finally:
        downloader._sem.release()
        worker.join(3)


@pytest.mark.parametrize("backend", ["requests", "curl"])
def test_cancelled_request_does_not_wait_for_a_full_session_pool(tmp_path, monkeypatch, backend):
    pool_name = "_req_session_pool" if backend == "requests" else "_session_pool"
    locks_name = "_req_session_locks" if backend == "requests" else "_session_pool_locks"
    ensure_name = "_ensure_requests_pool" if backend == "requests" else "_ensure_pool"
    lock = threading.Lock()
    lock.acquire()
    monkeypatch.setattr(module, pool_name, [object()])
    monkeypatch.setattr(module, locks_name, [lock])
    monkeypatch.setattr(module, ensure_name, lambda: None)
    monkeypatch.setattr(module, "_curl_engine_available", lambda: backend == "curl")
    cancelled = threading.Event()
    waiting = threading.Event()
    errors = []
    condition = module._req_pool_avail if backend == "requests" else module._pool_avail
    wait = condition.wait

    def observed(timeout=None):
        waiting.set()
        return wait(timeout)

    monkeypatch.setattr(condition, "wait", observed)
    def get():
        try:
            module.fetch_image_checked("https://fixture.example/page.jpg", {}, timeout=1, cancel_check=cancelled.is_set)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=get)
    worker.start()
    try:
        assert waiting.wait(2)
        cancelled.set()
        worker.join(0.5)
        assert not worker.is_alive(), "Pause must leave the session queue before another transfer releases its lease"
        assert len(errors) == 1 and isinstance(errors[0], module.ImageRequestCancelled)
        assert lock.locked(), "Cancelling a waiter must not release somebody else's leased session"
    finally:
        if lock.locked():
            lock.release()
        with condition:
            condition.notify_all()
        worker.join(3)
