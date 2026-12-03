"""#080. Isolated desktop service restarts with real host files and a browser."""
import hashlib
import os
import subprocess
import sys
import time

import pytest

from engine.desktop_manga_cache import CacheLocations
from tools.runtime_server import LocalServer, ROOT


def snapshot(folder):
    result = {}
    for path in folder.rglob("*"):
        key = path.relative_to(folder).as_posix()
        if path.is_dir():
            result[key] = None
        else:
            with path.open("rb") as stream:
                result[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


@pytest.mark.parametrize("pending", [False, True], ids=["empty", "pending-copy"])
def test_import_app_leaves_cache_and_plan_untouched(tmp_path, pending):
    data = tmp_path / "library"
    data.mkdir()
    if pending:
        registry = CacheLocations(data)
        disk = tmp_path / "disk"
        disk.mkdir()
        ident = registry.grant(disk, "测绘缓存盘")
        registry.default.mkdir(parents=True)
        (registry.default / "old-page").write_bytes(b"original page")
        registry.start()
        registry.schedule(ident, True)
        registry.lease.close()  # Existing settings and lease DB from a stopped service.
        settings_mtime = registry.record.stat().st_mtime_ns

    before = snapshot(tmp_path)
    env = dict(os.environ, WR_PROFILE="desktop", WR_DATA_DIR=str(data),
               WR_SOURCES_DIR=str(tmp_path / "sources"), PYTHONDONTWRITEBYTECODE="1")
    env.pop("WR_TEST", None)
    env.pop("WR_DEFER_INIT", None)
    subprocess.run([sys.executable, "-c", "import app"], cwd=ROOT, env=env,
                   check=True, timeout=30)
    assert snapshot(tmp_path) == before
    if pending:
        assert registry.record.stat().st_mtime_ns == settings_mtime


@pytest.fixture
def disk(tmp_path):
    """Opt-in QA uses a real unmounted/remounted private macOS disk image."""
    mount = tmp_path / "disk"
    mount.mkdir()
    filesystem = os.environ.get("WR_TEST_080_DISK_IMAGE")
    if not filesystem:
        parked = tmp_path / "detached"
        yield mount, lambda: mount.rename(parked), lambda: parked.rename(mount)
        return
    image = tmp_path / "fixture.dmg"
    layout = ["-layout", "MBRSPUD"] if filesystem == "ExFAT" else []
    subprocess.run(["hdiutil", "create", "-quiet", "-size", "128m", "-fs", filesystem,
                    *layout, "-volname", "READER080", str(image)], check=True)
    def attach():
        mount.mkdir(exist_ok=True)
        subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", str(mount), str(image)], check=True)
    def detach():
        subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], check=True)
    attach()
    try:
        yield mount, detach, attach
    finally:
        if mount.is_mount():
            detach()


@pytest.mark.skipif(os.name != "posix", reason="real server harness passes a POSIX listening descriptor")
def test_chrome_cold_switch_copy_retry_and_recovery(tmp_path, disk, reader_browser):
    mount, detach, attach = disk
    data = tmp_path / "library"
    cache = data / "manga" / "_cache"
    sources = tmp_path / "sources"
    sources.mkdir()
    cache.mkdir(parents=True)
    (cache / "survey" / "empty").mkdir(parents=True)
    (cache / "survey" / ".index").write_bytes("闭合差记录".encode())
    (cache / "survey" / "潮滩𠀀.bin").write_bytes(bytes(range(256)))
    os.utime(cache / "survey/.index", (1700000000, 1700000000))
    guard = data / "manga" / "downloads" / "survey" / "offline" / "001.bin"
    guard.parent.mkdir(parents=True)
    guard.write_bytes(b"self-authored offline page")
    progress = data / "book_progress.json"
    progress.write_text('{"survey":{"idx":4}}')
    protected = snapshot(guard.parents[2]), progress.read_bytes()
    original = snapshot(cache)
    env = dict(os.environ, WR_DATA_DIR=str(data), WR_SOURCES_DIR=str(sources), WR_DISABLE_BACKGROUND="1")
    registry = CacheLocations(data)
    _, initial = reader_browser
    page = initial.context.browser.new_page(viewport={"width": 1200, "height": 860})
    page.route("**/*", lambda route: route.continue_()
               if route.request.url.startswith("http://127.0.0.1:") else route.abort())
    page.set_default_timeout(5000)
    pids = []
    def service():
        return LocalServer(data, sources)
    def open_settings(server):
        pids.append(server.process.pid)
        page.goto(f"http://127.0.0.1:{server.port}/library?view=settings")
        page.get_by_role("link", name="漫画临时缓存位置").click()
    def choose(name, copy=True):
        page.get_by_role("radio", name=name).check()
        if not copy:
            page.get_by_label("仅切换位置，保留原位置的缓存").check()
        page.get_by_role("button", name="保存切换计划").click()
        assert page.get_by_role("heading", name="待重启切换").is_visible()
    def active(name):
        assert page.get_by_role("heading", name="当前使用").locator("..").locator("strong").inner_text() == name
    with service() as original_server:
        open_settings(original_server)
        active("书库默认位置")
        assert page.get_by_role("button", name="保存切换计划").is_disabled()
        subprocess.run([sys.executable, "-m", "engine.desktop_manga_cache", str(mount), "--name", "测绘缓存盘"],
                       env=env, cwd=ROOT, check=True)
        ident, = registry.read()["grants"]
        dest = registry.path(registry.read(), ident)
        (dest / "survey").mkdir()
        conflict = dest / "survey" / ".index"
        other = b"x" * (cache / "survey/.index").stat().st_size
        conflict.write_bytes(other)
        (dest / "extra").write_bytes(b"keep")
        page.reload()
        choose("测绘缓存盘")
        page.get_by_role("button", name="取消切换").click()
        assert registry.read()["pending"] is None
        choose("测绘缓存盘")
        # A second process joining this library while the first serves must not copy.
        with service() as worker:
            open_settings(worker)
            active("书库默认位置")
            assert "冲突" not in page.get_by_role("status").inner_text()
        assert snapshot(cache) == original and not (dest / "survey" / "empty").exists()
    # An offline engine tool may join the binding, but only a service startup applies plans.
    subprocess.run([sys.executable, "-c", "from engine.config import MANGA_CACHE_DIR; print(MANGA_CACHE_DIR)"],
                   cwd=ROOT, env=env, check=True)
    assert "冲突" not in registry.read()["notice"]
    with service() as blocked:
        open_settings(blocked)
        active("书库默认位置")
        assert "同名内容冲突" in page.get_by_role("status").inner_text()
        assert conflict.read_bytes() == other and snapshot(cache) == original
        conflict.unlink()  # The host owner resolves this fixture's conflicting file.
        previous = snapshot(dest)
    with service() as moved:
        open_settings(moved)
        active("测绘缓存盘")
        assert "复制并核对了 2 个文件" in page.get_by_role("status").inner_text()
        page.screenshot(path=str(tmp_path / "copied.png"), full_page=True)
        previous_target = dest
        dest = registry.path(registry.read(), ident)
        assert snapshot(previous_target) == previous
        assert abs((dest / "survey/.index").stat().st_mtime - 1700000000) <= 2
        copied = snapshot(dest)
        assert all(copied[name] == value for name, value in (previous | original).items())
        # A real production catalog writer in a separate engine joins the live binding.
        subprocess.run([sys.executable, "-c", 'from server.state import _manga_save_checked_catalog as save; '
                        'save("survey", "new", [{"id": "n", "name": "测站"}])'], cwd=ROOT, env=env, check=True)
        assert (dest / "survey/new/_favorites_catalog.json").is_file() and snapshot(cache) == original
        response = page.request.post(f"http://127.0.0.1:{moved.port}/api/storage/clear",
                                     data={"scope":"manga_cache","source":"survey","comic_id":"new"})
        assert response.ok and response.json()["freed_bytes"] > 0, response.text()
        assert not (dest / "survey/new").exists() and snapshot(cache) == original
        detach()
        page.reload()
        assert "磁盘当前不可用" in page.get_by_role("alert").inner_text()
        # A writer joining a still-live engine cannot recreate the removed mount.
        attempt = subprocess.run([sys.executable, "-c",
                                  'from server.state import _manga_save_checked_catalog as save; '
                                  'save("survey", "absent", [{"id":"n","name":"测站"}])'],
                                 cwd=ROOT, env=env, capture_output=True)
        assert attempt.returncode != 0 and not dest.parent.exists()
        assert page.request.post(f"http://127.0.0.1:{moved.port}/api/storage/clear",
                                 data={"scope": "manga_cache"}).status == 409
    with service() as fallback:
        open_settings(fallback)
        active("书库默认位置")
        assert "磁盘缺失" in page.get_by_role("status").inner_text()
        assert page.get_by_role("radio", name="测绘缓存盘").is_disabled()
        page.screenshot(path=str(tmp_path / "fallback.png"), full_page=True)
        assert not dest.exists()
    attach()
    with service() as recovered:
        open_settings(recovered)
        active("测绘缓存盘")
        assert not page.get_by_text("磁盘缺失").count()
        choose("书库默认位置", copy=False)
    with service() as returned:
        open_settings(returned)
        active("书库默认位置")
        assert snapshot(cache) == original and (dest / "extra").read_bytes() == b"keep"
        assert protected == (snapshot(guard.parents[2]), progress.read_bytes())
    print("browser", page.context.browser.version, "service PIDs", pids, "source SHA-256", original)
    page.close()


@pytest.mark.skipif(os.name != "posix", reason="requires a killable child process")
def test_killed_copy_resumes_without_partial_published_files(tmp_path):
    registry = CacheLocations(tmp_path / "data")
    disk = tmp_path / "disk"
    disk.mkdir()
    ident = registry.grant(disk, "disk")
    source = registry.default
    source.mkdir(parents=True)
    with (source / "survey.bin").open("wb") as stream:
        stream.truncate(32 << 20)
    dest = registry.path(registry.read(), ident)
    registry.schedule(ident, True)
    pending = registry.read()["pending"]
    scratch = dest.parent / (".wr-cache-" + pending["token"]) / "part"
    env = dict(os.environ, WR_DATA_DIR=str(registry.data), WR_SOURCES_DIR=str(tmp_path / "sources"),
               WR_DISABLE_BACKGROUND="1")
    with subprocess.Popen([sys.executable, "app.py", "--port", "0"], cwd=ROOT, env=env) as child:
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and child.poll() is None:
                if scratch.exists():
                    child.kill()
                    break
                time.sleep(.001)
            assert child.wait(timeout=3) < 0
        finally:
            if child.poll() is None:
                child.kill()
    assert not (dest / "survey.bin").exists() and registry.read()["pending"] == pending
    with LocalServer(registry.data, tmp_path / "sources"):
        assert registry.read()["bound"] == ident and registry.read()["pending"] is None
        assert snapshot(source) == snapshot(registry.path(registry.read(), ident))
        assert not scratch.exists() and not (dest / "survey.bin").exists()


def test_only_owner_can_schedule_an_existing_approved_location(tmp_path, monkeypatch):
    from app import app
    from engine import config
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    url = "/settings/manga-cache"
    client = app.test_client()
    assert client.get(url, environ_overrides={"REMOTE_ADDR":"192.0.2.1"}).status_code == 403
    assert client.post(url, data={"mode":"copy", "current":"default", "location":str(tmp_path)}).status_code == 400
    assert not CacheLocations(tmp_path).record.exists()
    assert client.post(url, headers={"Origin":"https://other.invalid"}).status_code == 403
    monkeypatch.setattr(config, "IS_MOBILE", True)
    assert client.get(url).status_code == 404


def test_unavailable_second_volume_falls_back_to_retained_first_volume(tmp_path):
    data = tmp_path / "library"
    registry = CacheLocations(data)
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    first_id = registry.grant(first, "第一块盘")
    second_id = registry.grant(second, "第二块盘")

    def boot():
        current = CacheLocations(data)
        current.start()
        current.lease.close()
        return current

    registry.schedule(first_id, False)
    current = boot()
    origin = current.path(current.read(), first_id) / "测站"
    origin.write_bytes(b"first")
    current.schedule(second_id, True)
    assert boot().bound == second_id
    second.rename(tmp_path / "removed")
    fallback = boot()
    assert fallback.bound == first_id and fallback.read()["active"] == second_id
    assert "第一块盘" in fallback.read()["notice"] and origin.read_bytes() == b"first"
    fallback.schedule("default", True)
    returned = boot()
    assert returned.bound == "default"
    assert returned.path(returned.read(), "default").joinpath("测站").read_bytes() == origin.read_bytes()
    env = dict(os.environ, WR_DATA_DIR=str(data))
    actual = subprocess.check_output([sys.executable, "-c", "from engine.config import MANGA_CACHE_DIR; "
                                      "print(MANGA_CACHE_DIR)"], env=env, cwd=ROOT, text=True)
    assert actual.strip() == returned.directory
