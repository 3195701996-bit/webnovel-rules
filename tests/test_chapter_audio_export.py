"""Self-authored surveying chapters. The desktop acceptance produces the Android playback inputs."""
import array
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pcm_wave import read_pcm

import pytest

from engine import chapter_audio as audio, config
from novel_detail_web_actions import open_novel_tools
from server import novel_api, state
from test_novel_annotations import cache, write_catalog

KEY = "field-audio"
API = "/api/books/" + KEY + "/chapter-audio"
TITLES = ["北堤初读", "跳过的校准记录", "南堤复核", "无缓存"]
URLS = ["urn:survey:" + str(i) for i in range(1, 5)]


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    folder = tmp_path / "books" / KEY
    folder.mkdir(parents=True)
    for mod in (novel_api, state):
        monkeypatch.setattr(mod, "BOOKS_DIR", str(folder.parent))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    write_catalog(folder, [dict(name=n, url=u) for n, u in zip(TITLES, URLS)])
    cache(folder, URLS[0], "北堤初读\n清晨六点，北堤的水尺露出三格。两位测量员各自读数，留下手写记录。")
    cache(folder, URLS[1], "第二支仪器正在校准。")
    cache(folder, URLS[2], "\n".join(f"第{i}次复核，南堤背风处水面平稳，读数已写入潮表。" for i in range(1, 26)))
    return app.test_client(), folder


def test_unavailable_missing_changed_and_unselected(library, monkeypatch):
    client, folder = library
    monkeypatch.setattr(audio, "voices", lambda: ([], "没有可用本机声音"))
    catalog = client.get(API + "?voices=1").json
    assert catalog["voices"] == [] and "本机声音" in catalog["notice"]
    data = dict(edition=catalog["edition"], chapters=[URLS[0]], voice="本机")
    assert client.post(API, json=data).status_code == 503
    monkeypatch.setattr(audio, "voices", lambda: ([{"name": "本机", "locale": "zh_CN"}], ""))
    for extra, code in [({"chapters": [URLS[3]]}, 409), ({"chapters": [URLS[0]] * 2}, 409),
                        ({"voice": "远端"}, 400), ({"edition": "旧版"}, 409), ({"chapters": []}, 400)]:
        assert client.post(API, json={**data, **extra}).status_code == code
    started = client.post(API, json=data)
    if os.name == "nt":
        assert started.status_code == 503  # A copied desktop job cannot start a writer here.
        return
    job = started.json
    url = API + "/" + job["job"]
    assert client.get(url + "/2.m4b").status_code == 404
    cache(folder, URLS[0], "目录未动，正文已更新。")
    assert client.post(url + "/next", json={"attempt": job["attempt"]}).status_code == 409
    assert client.get(url).json["tracks"][0]["ready"] is False
    # An old tab's cancellation cannot revoke a newer retry.
    cache(folder, URLS[0], "北堤初读\n清晨六点，北堤的水尺露出三格。两位测量员各自读数，留下手写记录。")
    retry = client.post(API, json=data).json
    assert retry["job"] == job["job"] and retry["attempt"] != job["attempt"]
    assert client.post(url + "/cancel", json={"attempt": job["attempt"]}).status_code == 409
    assert client.post(url + "/cancel", json={"attempt": retry["attempt"]}).status_code == 200
    assert client.post(url + "/next", json={"attempt": retry["attempt"]}).status_code == 409


def test_selection_explains_missing_or_ambiguous_local_chapters(library, reader_browser, monkeypatch):
    from playwright.sync_api import expect

    _, folder = library
    # Different original URLs can resolve to one legacy cache filename.
    aliases = ["urn:local/a", "urn:local?a"]
    rows = [dict(name=n, url=u) for n, u in zip(TITLES, URLS)]
    write_catalog(folder, rows + [dict(name=f"异版{i}", url=u) for i, u in enumerate(aliases)])
    cache(folder, aliases[0], "同名缓存正文")
    monkeypatch.setattr(audio, "voices", lambda: ([{"name": "本机", "locale": "zh_CN"}], ""))
    base, page = reader_browser
    page.goto(base + "/books/" + KEY + "/chapter-audio")
    expect(page.get_by_role("checkbox", name="1 · 北堤初读")).to_be_enabled()
    missing = page.get_by_role("checkbox", name="4 · 无缓存 · 本地正文不可用")
    expect(missing).to_be_disabled()
    for i in range(2):
        expect(page.get_by_role("checkbox", name=f"{5+i} · 异版{i} · 缓存对应多个章节")).to_be_disabled()
    cache(folder, URLS[3], "已经补回的测量记录。")
    page.get_by_label("筛选章节").fill("无缓存")
    page.get_by_role("button", name="查找").click()
    page.get_by_role("checkbox", name="4 · 无缓存", exact=True).check()
    expect(page.get_by_role("button", name="生成所选章节")).to_be_enabled()


@pytest.mark.skipif(sys.platform != "darwin", reason="Requires an installed macOS offline speech voice")
@pytest.mark.timeout(300)
def test_chrome_cancel_mid_speech_resume_and_play_files(library, reader_browser, tmp_path):
    from playwright.sync_api import expect
    from mutagen.mp4 import MP4

    client, folder = library
    available = audio.voices()[0]
    selected = next((v["name"] for v in available if v["name"].startswith("Tingting")), None)
    if not selected:
        pytest.skip("Chinese offline fixture voice is not installed")
    base, page = reader_browser
    page.goto(base + "/novel_detail?key=" + KEY + "&catalog=local")
    open_novel_tools(page)
    page.get_by_role("link", name="导出离线有声副本").click()
    page.get_by_label("本机声音").select_option(selected)
    for i in [2, 0]:
        page.get_by_role("checkbox", name=f"{i + 1} · {TITLES[i]}").check()
    with page.expect_response(lambda r: r.url.endswith(API) and r.request.method == "POST") as started:
        page.get_by_role("button", name="生成所选章节").click()
    job = started.value.json()["job"]
    dest = tmp_path / "chapter_audio_exports" / audio.digest(KEY) / job
    url = API + "/" + job
    expect(page.get_by_role("status")).to_contain_text("正在生成 0003", timeout=60_000)
    # Interrupt the real host synthesizer after it opens the second chapter's intermediate audio.
    until = time.monotonic() + 12
    while not any(p.stat().st_size for p in dest.glob("stage-*/spoken.aiff")):
        assert time.monotonic() < until and not (dest / "3.m4b").exists()
        time.sleep(.01)
    first = dest / "1.m4b"
    identity = (first.stat().st_ino, first.stat().st_mtime_ns, hashlib.sha256(first.read_bytes()).digest())
    page.get_by_role("button", name="取消生成").click()
    expect(page.get_by_role("status")).to_contain_text("已取消")
    assert client.get(url + "/3.m4b").status_code == 404
    until = time.monotonic() + 12
    while list(dest.glob("stage-*")):
        assert time.monotonic() < until
        time.sleep(.05)
    assert sorted(p.name for p in dest.glob("*.m4b")) == ["1.m4b"]
    page.reload()
    expect(page.get_by_role("link", name="下载 0001 · 北堤初读.m4b")).to_be_visible()
    expect(page.get_by_role("checkbox", name="2 · " + TITLES[1])).not_to_be_checked()
    page.get_by_role("button", name="继续生成未完成章节").click()
    expect(page.get_by_role("status")).to_have_text("所选章节已完成。", timeout=180_000)
    assert identity == (first.stat().st_ino, first.stat().st_mtime_ns, hashlib.sha256(first.read_bytes()).digest())
    assert client.get(url + "/2.m4b").status_code == 404
    for index in (1, 3):
        title = f"{index:04} · {TITLES[index-1]}"
        with page.expect_download() as download:
            page.get_by_role("link", name="下载 " + title + ".m4b").click()
        assert download.value.suggested_filename == title + ".m4b"
        path = tmp_path / download.value.suggested_filename
        download.value.save_as(path)
        assert path.read_bytes() == (dest / f"{index}.m4b").read_bytes()
        tags = MP4(path)
        assert tags["\xa9nam"] == [title] and tags["trkn"] == [(index, 0)] and tags["\xa9alb"] == ["同名的书"]
        wav = tmp_path / f"{index}.wav"
        subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16", str(path), str(wav)], check=True)
        with read_pcm(wav) as pcm:
            samples = array.array("h", pcm.readframes(pcm.getframerate() * 3))
            assert pcm.getsampwidth() == 2 and max(samples) - min(samples) > 1024
        began = time.monotonic()
        subprocess.run(["/usr/bin/afplay", "-v", "0.02", "-t", "1.5", str(path)], check=True, timeout=10)
        elapsed = time.monotonic() - began
        assert elapsed >= 1
        print(f"{path.name} sha256={hashlib.sha256(path.read_bytes()).hexdigest()} seconds={tags.info.length:.3f} "
              f"pcm_range={max(samples)-min(samples)} afplay={elapsed:.2f}s")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="清理本书导出暂存").click()
    expect(page.get_by_role("status")).to_have_text("本书的导出音频暂存已清理。")
    assert not list(dest.glob("*.m4b"))
    assert len(list(tmp_path.glob("*.m4b"))) == 2


def test_missing_voice_is_visible_without_starting_job(library, reader_browser, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(audio, "voices", lambda: ([], "当前主机没有可用的离线导出声音。"))
    base, page = reader_browser
    page.goto(base + "/books/" + KEY + "/chapter-audio")
    expect(page.get_by_role("status")).to_contain_text("没有可用的离线导出声音")
    expect(page.get_by_role("button", name="生成所选章节")).to_be_disabled()
    assert not (library[1].parent.parent / "chapter_audio_exports").exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="Requires the native desktop speech exporter")
@pytest.mark.timeout(300)
def test_service_killed_between_tracks_resumes_in_a_new_process(library, tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}" + API
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(path="", body=None, timeout=90):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url + path, data, headers={"Content-Type": "application/json"})
        with local.open(req, timeout=timeout) as response:
            return json.load(response)

    def kill(process):
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(10)

    @contextmanager
    def service():
        env = dict(os.environ, WR_DATA_DIR=str(tmp_path), WR_DISABLE_BACKGROUND="1")
        args = [sys.executable, "app.py", "--host", "127.0.0.1", "--port", str(port)]
        with (tmp_path / "server.log").open("ab") as log:
            process = subprocess.Popen(args, cwd=Path(__file__).resolve().parents[1], env=env,
                                       stdout=log, stderr=log, start_new_session=True)
            try:
                until = time.monotonic() + 30
                while True:
                    try:
                        call(timeout=1)
                        break
                    except OSError:
                        assert time.monotonic() < until and process.poll() is None, (tmp_path / 'server.log').read_text(errors='replace')
                        time.sleep(.1)
                yield process
            finally:
                kill(process)

    with service() as process:
        catalog = call("?voices=1")
        voice = next((v["name"] for v in catalog["voices"] if v["name"].startswith("Tingting")), None)
        if not voice:
            pytest.skip("Chinese offline fixture voice is not installed")
        selection = dict(edition=catalog["edition"], chapters=[URLS[2], URLS[0]], voice=voice)
        started = call(body=selection)
        job = "/" + started["job"]
        attempt = {"attempt": started["attempt"]}
        assert [t["ready"] for t in call(job + "/next", attempt)["tracks"]] == [True, False]
        folder = tmp_path / "chapter_audio_exports" / audio.digest(KEY) / started["job"]
        first = folder / "1.m4b"

        def first_identity():
            return first.stat().st_ino, first.stat().st_mtime_ns, hashlib.sha256(first.read_bytes()).digest()

        identity = first_identity()
        with ThreadPoolExecutor() as workers:
            active = workers.submit(call, job + "/next", attempt)
            until = time.monotonic() + 12
            while not any(p.stat().st_size for p in folder.glob("stage-*/spoken.aiff")):
                assert time.monotonic() < until and not active.done()
                time.sleep(.01)
            kill(process)
            assert isinstance(active.exception(timeout=10), OSError)
    assert not (folder / "3.m4b").exists()
    with service():
        assert [t["ready"] for t in call(job)["tracks"]] == [True, False]
        retry = call(body=selection)
        assert retry["job"] == started["job"] and retry["attempt"] != started["attempt"]
        assert all(t["ready"] for t in call(job + "/next", {"attempt": retry["attempt"]})["tracks"])
        assert identity == first_identity()
        assert not list(folder.glob("stage-*"))
