# -*- coding: utf-8 -*-
"""回归：/urls 不得把"部分缓存"截断成"整章就这么多页"（离线）

用户报告："在线阅读时若在加载时刷新界面会导致后续未加载漫画不再加载"。

根因（本轮定位，实测复现）：/urls 开头的"完全本地"短路用
    _n0 = max(本地序号) + 1;  if len(本地序号) == _n0: 宣布整章就 _n0 页
只验证了"本地文件连续（0..max 无缺页）"，**没有**验证"是否整章"。阅读缓存里
只落了前 6~8 页时（加载中刷新、预热跑一半、网络慢）就被宣布成"整章 6~8 页"，
客户端根本不知道还有第 9 页 → 后续页面永远不再加载，且不可自愈。

修复契约：
  1. 阅读缓存目录（_cache/）里"连续但有权威页数且不足"→ 不得短路；
     必须返回完整页数（已缓存页 local + 其余 lazy），并触发预热；
  2. 混淆源（jm）缺页必须是 lazy 服务器通道，绝不能给浏览器直连 CDN
     的乱序图；
  3. 已下载目录（downloads/）无权威页数时仍保持原短路（整章下载语义，
     零源站请求）；在线阅读缓存无权威页数时必须有界回源并补齐旧下载清单；
  4. 两层 URL 缓存都没有权威页数时，宁可做一次有界回源，也不截断。
"""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 混淆源的真实处理版本（jm）：**跟着真实实现走**。服务端对真实源按 adapter_meta
# 的版本判定缓存新旧，用例里写死版本会在实现提升后立刻失效（0.65.0 就踩到）。
from engine.manga.jm import PROCESS_VERSION as JM_PV  # noqa: E402

CID = "399123"
CH1 = "300001"
N_PAGES = 20
PARTIAL = 6


class _ScrambledAd:
    """混淆源：images() 给 CDN 直链（浏览器直连会拿到乱序图）。

    0.61.0 起混淆源带**图片处理版本**（真实 jm 现为 PROCESS_VERSION=3，0.65.0 提升）：
    本地短路必须过版本判定，所以本文件凡是要验证"短路口径"的用例都需要
    先用 `_mark_current()` 把目录标成当前版本——真实链路由下载器写入该标记。
    """
    key = "jm"
    PROCESS_VERSION = JM_PV

    def unscramble_image(self, data, ep_id=None, url=None):
        return data

    def images(self, comic_id, chapter_id):
        return [f"https://cdn.invalid/jm/{chapter_id}/{i:05d}.jpg"
                for i in range(N_PAGES)]


class _PlainAd:
    def images(self, comic_id, chapter_id):
        return [f"https://cdn.invalid/plain/{chapter_id}/{i:05d}.jpg"
                for i in range(N_PAGES)]


def _touch_pages(d, n, ext=".jpg"):
    os.makedirs(d, exist_ok=True)
    for i in range(n):
        with open(os.path.join(d, f"{i:04d}{ext}"), "wb") as f:
            f.write(b"\xff\xd8\xff\xe0" + b"\x00" * 2048)
    return d


def _mark_current(d):
    """把章节目录标记为**当前处理版本**（0.61.0 起本地短路必须过版本判定）。

    真实链路上这一步由下载器/读图通道完成（`_processed.json`）；用例里手工造的
    目录没有标记，会被新规则判成"旧版缓存"而不再短路——所以凡是要验证
    "本地短路"的用例，都必须先把目录标成当前版本。
    """
    ver = JM_PV   # 与真实 jm 当前处理版本一致（服务端对真实源按 adapter_meta 判定）
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "_processed.json"), "w", encoding="utf-8") as f:
        json.dump({"jm": {"version": ver}}, f)
    return d


def _write_url_list(cache, ch, n=N_PAGES):
    p = os.path.join(str(cache), "jm", CID, f"{ch}_imgs.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"v": 2, "ts": time.time(),
                   "urls": [f"https://cdn.invalid/jm/{ch}/{i:05d}.jpg"
                            for i in range(n)]}, f)
    return p


@pytest.fixture(autouse=True)
def _clean_state():
    import server.state as st
    import server.manga_api as ma
    with st._CHAPTER_IMAGES_LOCK:
        st._CHAPTER_IMAGES_CACHE.clear()
        st._CHAPTER_IMAGES_FETCHING.clear()
    # 预热器是同一轮改动引入的：缺失时不应让用例在 setup 阶段就 ERROR，
    # 而要让它跑到行为断言上（旧实现应因"整章被截断"而断言失败）
    if hasattr(ma, "_warm_lock"):
        with ma._warm_lock:
            ma._warm_inflight.clear()
            ma._warm_gen.clear()
    yield
    with st._CHAPTER_IMAGES_LOCK:
        st._CHAPTER_IMAGES_CACHE.clear()
        st._CHAPTER_IMAGES_FETCHING.clear()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    import server.state as st
    import server.manga_api as ma

    cache = tmp_path / "_cache"
    dl_dir = tmp_path / "downloads"
    (cache / "jm" / CID).mkdir(parents=True, exist_ok=True)
    (dl_dir / "jm" / CID).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(ma, "MANGA_CACHE_DIR", str(cache), raising=False)
    monkeypatch.setattr(ma, "MANGA_DOWNLOADS_DIR", str(dl_dir), raising=False)
    monkeypatch.setattr(st, "MANGA_CACHE_DIR", str(cache))
    monkeypatch.setattr(st, "MANGA_DOWNLOADS_DIR", str(dl_dir))
    monkeypatch.setattr(ma, "_prefetch_next_chapter_images", lambda *a, **k: None)
    warmed = []
    if hasattr(ma, "_warm_chapter_images"):
        monkeypatch.setattr(ma, "_warm_chapter_images",
                            lambda *a, **k: warmed.append(a) or True)
    ad = _ScrambledAd()
    monkeypatch.setattr(ma, "_manga_read_adapter", lambda src: ad)
    monkeypatch.setattr(ma, "_manga_read_images",
                        lambda a, s, c, ch: (a, a.images(c, ch)))
    import app
    app.app.config["TESTING"] = True
    return {"c": app.app.test_client(), "cache": cache, "dl": dl_dir,
            "ma": ma, "st": st, "warmed": warmed, "ad": ad,
            "monkeypatch": monkeypatch}


def _urls(env):
    r = env["c"].get(f"/api/manga/jm/{CID}/chapter/{CH1}/urls")
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def test_partial_reading_cache_not_truncated(env):
    """部分缓存 + 权威页数 20 → 必须返回 20 页（旧实现只返回 6 页）"""
    _mark_current(_touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), PARTIAL))
    _write_url_list(env["cache"], CH1)
    d = _urls(env)
    assert d["count"] == N_PAGES, f"整章被截断成 {d['count']} 页"
    # 已缓存页本地直出
    assert all(d["images"][i]["local"] for i in range(PARTIAL))
    # 缺页：混淆源必须走 lazy 服务器通道（直连 CDN 会拿到乱序图）
    for i in range(PARTIAL, N_PAGES):
        e = d["images"][i]
        assert e.get("lazy") and not e.get("local"), e
        assert e["url"].endswith(f"/img/{i}")
    assert env["warmed"], "缺页章节必须启动预热"


def test_partial_without_known_count_still_not_truncated(env):
    """两层 URL 缓存都没有权威页数 → 宁可有界回源，也不截断"""
    _touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), PARTIAL)
    d = _urls(env)                       # 只有本地文件，无 _imgs.json
    assert d["count"] == N_PAGES, f"无权威页数时被截断成 {d['count']} 页"


def test_complete_reading_cache_still_short_circuits(env):
    """整章都在本地且页数吻合 → 保持短路（不再回源、不触发预热）"""
    _mark_current(_touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), N_PAGES))
    _write_url_list(env["cache"], CH1)
    d = _urls(env)
    assert d["count"] == N_PAGES and d.get("local_only") is True
    assert env["warmed"] == []


def test_local_catalog_partial_is_strictly_local(env):
    d = _mark_current(_touch_pages(os.path.join(str(env["dl"]), "jm", CID, CH1), PARTIAL))
    _write_url_list(env["dl"], CH1)
    remote_calls = []
    env["monkeypatch"].setattr(env["ma"], "_manga_read_images",
                               lambda *a: remote_calls.append(a) or (env["ad"], []))
    r = env["c"].get(f"/api/manga/jm/{CID}/chapter/{CH1}/urls?catalog=local")
    assert r.status_code == 200, r.get_data(as_text=True)
    payload = r.get_json()
    assert payload["count"] == PARTIAL
    assert payload["local_only"] is True
    assert all(e["local"] and "catalog=local" in e["url"] for e in payload["images"])
    assert env["warmed"] == []
    assert remote_calls == []


def test_local_pages_preserve_original_numbers_when_middle_page_is_restored(env):
    directory = _mark_current(_touch_pages(os.path.join(str(env["dl"]), "jm", CID, CH1), 3))
    middle = os.path.join(directory, "0001.jpg")
    os.remove(middle)
    endpoint = f"/api/manga/jm/{CID}/chapter/{CH1}/urls?catalog=local"
    partial = env["c"].get(endpoint).get_json()
    assert partial["page_numbers"] == [1, 3]
    assert [e["url"].split("/img/")[1] for e in partial["images"]] == ["0?catalog=local", "2?catalog=local"]
    _touch_pages(directory, 3)
    filled = env["c"].get(endpoint).get_json()
    assert filled.get("page_numbers", [1, 2, 3]) == [1, 2, 3]
    assert partial["images"][1]["url"] == filled["images"][2]["url"]


def test_local_catalog_with_no_pages_returns_404_without_remote_fetch(env):
    remote_calls = []
    env["monkeypatch"].setattr(env["ma"], "_manga_read_images",
                               lambda *a: remote_calls.append(a) or (env["ad"], []))
    r = env["c"].get(f"/api/manga/jm/{CID}/chapter/{CH1}/urls?catalog=local")
    assert r.status_code == 404, r.get_data(as_text=True)
    assert remote_calls == []


def test_local_catalog_excludes_corrupt_numbered_image_files(env):
    """坏图片扩展名不能抬高本地目录页数或被返回为可读页。"""
    chapter_dir = _mark_current(_touch_pages(
        os.path.join(str(env["dl"]), "jm", CID, CH1), 3))
    with open(os.path.join(chapter_dir, "10000.jpg"), "wb") as bad:
        bad.write(b"<html>rate limited</html>")

    urls = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}/urls?catalog=local")
    assert urls.status_code == 200
    payload = urls.get_json()
    assert payload["count"] == 3
    assert all(not item["url"].endswith("/img/10000?catalog=local")
               for item in payload["images"])
    assert env["st"]._manga_local_page_dir(
        "jm", CID, CH1, 10000, downloaded_only=True) is None
    image = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}/img/10000?catalog=local")
    assert image.status_code == 404


def test_download_zip_omits_corrupt_image_payloads(env):
    import io
    import zipfile

    chapter_dir = os.path.join(str(env["dl"]), "jm", CID, CH1)
    os.makedirs(chapter_dir, exist_ok=True)
    with open(os.path.join(chapter_dir, "0000.webp"), "wb") as good:
        good.write(b"RIFF\x00\x00\x00\x00WEBP" + b"x" * 128)
    with open(os.path.join(chapter_dir, "0001.webp"), "wb") as bad:
        bad.write(b"<html>rate limited</html>")

    response = env["c"].get(f"/api/manga/jm/{CID}/zip")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        assert archive.namelist() == [f"{CH1}/0000.webp"]


def test_download_zip_without_valid_images_is_not_a_successful_empty_archive(env, tmp_path):
    import tempfile
    chapter_dir = os.path.join(str(env["dl"]), "jm", CID, CH1)
    os.makedirs(chapter_dir, exist_ok=True)
    with open(os.path.join(chapter_dir, "0000.jpg"), "wb") as image:
        image.write(b"<html>download failed</html>")
    real_temporary_file = tempfile.TemporaryFile
    created = []
    def tracked_tempfile(*args, **kwargs):
        kwargs['dir'] = str(tmp_path)
        result = real_temporary_file(*args, **kwargs)
        created.append(result)
        return result
    env['monkeypatch'].setattr(tempfile, 'TemporaryFile', tracked_tempfile)
    response = env['c'].get(f'/api/manga/jm/{CID}/zip')
    assert response.status_code == 404
    assert '有效图片' in response.get_json()['error']
    assert created and all(artifact.closed for artifact in created)
    assert os.path.isfile(os.path.join(chapter_dir, '0000.jpg'))


@pytest.mark.parametrize('failure', [None, 'pack', 'response'])
def test_download_zip_closes_temporary_artifact_on_completion_or_failure(env, tmp_path, failure):
    import tempfile
    import zipfile
    _touch_pages(os.path.join(str(env['dl']), 'jm', CID, CH1), 1)
    real_temporary_file = tempfile.TemporaryFile
    artifacts = []
    def tracked(*args, **kwargs):
        kwargs['dir'] = str(tmp_path)
        artifact = real_temporary_file(*args, **kwargs)
        artifacts.append(artifact)
        return artifact
    def fail(*args, **kwargs):
        raise OSError('isolated ZIP failure')
    env['monkeypatch'].setattr(tempfile, 'TemporaryFile', tracked)
    if failure == 'pack':
        env['monkeypatch'].setattr(zipfile.ZipFile, 'write', fail)
    elif failure == 'response':
        env['monkeypatch'].setattr('flask.send_file', fail)
    response = env['c'].get(f'/api/manga/jm/{CID}/zip')
    assert response.status_code == (500 if failure else 200)
    if not failure:
        assert response.get_data().startswith(b'PK')
    response.close()
    assert artifacts and all(artifact.closed for artifact in artifacts)
    assert os.path.isfile(os.path.join(str(env['dl']), 'jm', CID, CH1, '0000.jpg'))


def test_legacy_chapter_endpoint_honors_local_catalog_without_remote_fetch(env):
    _mark_current(_touch_pages(
        os.path.join(str(env["dl"]), "jm", CID, CH1), 3))
    remote_calls = []
    env["monkeypatch"].setattr(env["ma"], "_manga_read_images",
                               lambda *a: remote_calls.append(a) or (env["ad"], []))

    response = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}?catalog=local")
    assert response.status_code == 200, response.get_data(as_text=True)
    payload = response.get_json()
    assert payload["local_only"] is True
    assert payload["count"] == 3
    assert all("catalog=local" in image for image in payload["images"])
    assert remote_calls == []


def test_legacy_chapter_endpoint_local_catalog_missing_chapter_stays_offline(env):
    _mark_current(_touch_pages(
        os.path.join(str(env["cache"]), "jm", CID, CH1), 3))
    remote_calls = []
    env["monkeypatch"].setattr(env["ma"], "_manga_read_images",
                               lambda *a: remote_calls.append(a) or (env["ad"], []))

    response = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}?catalog=local")
    assert response.status_code == 404
    assert remote_calls == []


def test_local_catalog_does_not_promote_online_read_cache_to_download(env):
    """_cache 的在线阅读落盘仍可供完整目录复用，但不能进入书库本地目录。"""
    cached = _touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), 3)
    _mark_current(cached)
    r = env["c"].get(f"/api/manga/jm/{CID}/chapter/{CH1}/urls?catalog=local")
    assert r.status_code == 404, r.get_data(as_text=True)
    image = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}/img/0?catalog=local")
    assert image.status_code == 404, image.get_data(as_text=True)


@pytest.mark.parametrize("suffix", ["", "/urls"])
def test_disabled_source_keeps_read_cache_out_of_local_catalog(env, suffix):
    _mark_current(_touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), 3))
    path = f"/api/manga/jm/{CID}/chapter/{CH1}{suffix}"
    env["monkeypatch"].setattr(env["ma"], "_manga_read_adapter", lambda _source: None)
    assert env["c"].get(path + "?catalog=local").status_code == 404
    online = env["c"].get(path).get_json()
    assert online["count"] == 3
    item = online["images"][2]
    url = item["url"] if isinstance(item, dict) else item
    assert "catalog=cached" in url
    assert env["c"].get(url).status_code == 200
    (env["cache"] / "jm" / CID / CH1 / "0002.jpg").unlink()
    env["monkeypatch"].setattr(env["ma"], "_manga_read_adapter", lambda _source: env["ad"])
    assert env["c"].get(url).status_code == 404


def test_legacy_partial_and_ordinary_read_cache_keep_separate_page_sets(env):
    book = env["cache"] / "jm" / CID
    directory = _mark_current(_touch_pages(str(book / CH1), 3))
    os.remove(os.path.join(directory, "0001.jpg"))
    (book / "_info.json").write_text(json.dumps({"chapters":[{"id":CH1, "name":"第一话", "download_page_count":3}]}))
    root = f"/api/manga/jm/{CID}/chapter/{CH1}"
    result = env["c"].get(root + "/urls?catalog=local").get_json()
    assert result["page_numbers"] == [1, 3]
    assert env["c"].get(result["images"][1]["url"]).status_code == 200
    # Old cache manifest removed; an independent download of P1 doesn't make
    # P3 in the online cache a downloaded page.
    (book / "_info.json").unlink()
    _mark_current(_touch_pages(os.path.join(str(env["dl"]), "jm", CID, CH1), 1))
    assert env["c"].get(root + "/img/2?catalog=local").status_code == 404


def test_local_catalog_image_missing_page_never_falls_back_online(env):
    d = _mark_current(_touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), 1))
    remote_calls = []
    env["monkeypatch"].setattr(env["ma"], "_serve_remote_image",
                               lambda *a: remote_calls.append(a))
    r = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}/img/9?catalog=local")
    assert r.status_code == 404, r.get_data(as_text=True)
    assert remote_calls == []


def test_wide_numeric_filenames_share_catalog_and_image_page_identity(env):
    """Page indexes wider than four digits must survive all local read APIs."""
    import server.state as st

    chapter_dir = os.path.join(str(env["dl"]), "jm", CID, CH1)
    os.makedirs(chapter_dir, exist_ok=True)
    with open(os.path.join(chapter_dir, "10000.jpg"), "wb") as image:
        image.write(b"\xff\xd8\xff\xe0" + b"x" * 2048)
    _mark_current(chapter_dir)

    # Local catalog and the legacy chapter listing expose the same true index.
    r = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}/urls?catalog=local")
    assert r.status_code == 200, r.get_data(as_text=True)
    payload = r.get_json()
    assert payload["count"] == 1
    assert payload["images"][0]["url"].endswith("/img/10000?catalog=local")
    chapter = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}?catalog=local")
    assert chapter.status_code == 200, chapter.get_data(as_text=True)
    assert chapter.get_json()["images"] == [
        f"/api/manga/jm/{CID}/chapter/{CH1}/img/10000?catalog=local"]

    # The page resolver and image endpoint must serve the original filename.
    assert st._manga_local_page_dir(
        "jm", CID, CH1, 10000, downloaded_only=True) == chapter_dir
    image = env["c"].get(
        f"/api/manga/jm/{CID}/chapter/{CH1}/img/10000?catalog=local")
    assert image.status_code == 200, image.get_data(as_text=True)
    assert image.data.startswith(b"\xff\xd8\xff")


def test_downloaded_chapter_short_circuits_without_url_cache(env):
    """已下载目录（无 URL 缓存）仍短路：零源站请求，页数=本地文件数"""
    _mark_current(_touch_pages(os.path.join(str(env["dl"]), "jm", CID, CH1), 12))
    d = _urls(env)
    assert d["count"] == 12 and d.get("local_only") is True
    assert all(e["local"] for e in d["images"])


def test_plain_source_partial_keeps_cdn_links(env):
    """非混淆源缺页仍可给 CDN 直链（浏览器直连更快），不必强制走服务器"""
    ad = _PlainAd()
    env["monkeypatch"].setattr(env["ma"], "_manga_read_adapter", lambda src: ad)
    env["monkeypatch"].setattr(env["ma"], "_manga_read_images",
                               lambda a, s, c, ch: (a, a.images(c, ch)))
    _touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), PARTIAL)
    _write_url_list(env["cache"], CH1)
    d = _urls(env)
    assert d["count"] == N_PAGES
    assert d["images"][PARTIAL]["url"].startswith("https://cdn.invalid/"), \
        "非混淆源缺页应保留 CDN 直链"

def test_stale_processed_chapter_not_short_circuited(env):
    """0.61.0（升级版 Venera 指南 §7）：处理版本陈旧的本地章节**不得短路**——
    否则旧算法写下的花图会被当作"完整章节"直出，修复后的算法没有机会跑。

    判据用"有没有回源"而不是"每页是否 local"：回源之后已缓存页仍可以给本地
    `/img/` 路径（那条路径逐张做版本判定、必要时重建），关键是**不再由
    /urls 宣布 local_only 把整章锁死**。
    """
    d = _touch_pages(os.path.join(str(env["cache"]), "jm", CID, CH1), N_PAGES)
    _write_url_list(env["cache"], CH1)
    with open(os.path.join(d, "_processed.json"), "w", encoding="utf-8") as f:
        json.dump({"jm": {"version": 1}}, f)          # 旧版本

    got = _urls(env)
    # 关键：不再由 /urls 宣布"完全本地"——客户端会逐张打 /img，
    # 而 /img 会对每张图做处理版本判定（旧版本不直出，回源重建整章）。
    assert got.get("local_only") is not True, "旧版本缓存不得宣告完全本地"
    assert got["count"] == N_PAGES
    for e in got["images"]:
        assert "/img/" in e["url"], \
            f"旧版本缓存的每一页都必须走服务器取图通道（逐张过版本判定）：{e}"


@pytest.mark.parametrize("mode", ["scroll", "paged", "double"])
def test_browser_resumes_same_original_image_after_filling_a_gap(env, tmp_path, mode, reader_browser):
    from PIL import Image
    from playwright.sync_api import expect
    base, page = reader_browser
    history = tmp_path / "history.json"
    env["monkeypatch"].setattr(env["ma"], "MANGA_HISTORY_FILE", str(history))
    root = env["dl"] / "jm" / CID
    chapter = root / CH1
    chapter.mkdir()
    _mark_current(str(chapter))
    for i in (0, 2):
        Image.new("RGB", (420, 1200), (20 * i, 90, 120)).save(chapter / f"{i:04d}.jpg")
    (root / "_info.json").write_text(json.dumps({"title":"样本", "source":"jm", "comic_id":CID,
                                                  "chapters":[{"id":CH1, "name":"第一话", "group":"", "download_page_count":3}]}))
    reader = base + f"/manga_reader?source=jm&cid={CID}&catalog=local"
    def saved():
        return json.loads(history.read_text())[f"jm:{CID}"]["pos"]
    page.add_init_script("localStorage.setItem('manga_reader_settings', " + json.dumps(json.dumps({"mode":mode})) + ")")
    page.goto(reader + "&ch=0&chapter_id=" + CH1 + "&pg=3")
    expect(page.locator("#reader-page-label")).to_contain_text("原第 3 页")
    expect(page.locator("#stage .chap-banner").first).to_contain_text("全章 3 页，本地 2 页")
    page.wait_for_function("() => [...document.querySelectorAll('#stage img')].some(i => i.src.includes('/img/2?') && i.naturalWidth > 0)")
    with page.expect_response(lambda res: res.request.method == "POST" and "/api/manga/history" in res.url):
        page.evaluate("saveProgress()")
    assert saved().endswith(" P3")
    page.goto("about:blank")
    page.goto(reader + "&ch=0&chapter_id=" + CH1 + "&pg=2")
    expect(page.locator("#open-available-page")).to_be_visible()
    page.evaluate("saveProgressBeacon()")
    assert saved().endswith(" P3")
    page.goto("about:blank")
    Image.new("RGB", (420, 1200), (130, 90, 120)).save(chapter / "0001.jpg")
    page.goto(reader)
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 2 屏 · 原第 3 页" if mode == "double" else "3 / 3")
    page.wait_for_function("() => [...document.querySelectorAll('#stage img')].some(i => i.src.includes('/img/2?') && i.naturalWidth > 0)")
    assert saved().endswith(" P3")


def test_browser_page_mark_targets_second_image_of_sparse_spread(env, tmp_path, reader_browser):
    from PIL import Image
    from playwright.sync_api import expect
    base, page = reader_browser
    history = tmp_path / "_history.json"
    env["monkeypatch"].setattr(env["ma"], "MANGA_DIR", str(tmp_path))
    env["monkeypatch"].setattr(env["ma"], "MANGA_HISTORY_FILE", str(history))
    root = env["dl"] / "jm" / CID
    chapter = root / CH1
    _mark_current(chapter)
    for i in (0, 2):
        Image.new("RGB", (420, 1200), (20 * i, 90, 120)).save(chapter / f"{i:04d}.jpg")
    (root / "_info.json").write_text(json.dumps({"source":"jm", "comic_id":CID, "title":"样本",
                                                 "chapters":[{"id":CH1,"name":"第一话","group":""}]}))
    url = base + f"/manga_reader?source=jm&cid={CID}&catalog=local&ch=0&chapter_id={CH1}&pg=1"
    page.add_init_script("""localStorage.setItem('manga_reader_settings', '{"mode":"double"}')""")
    panel = page.locator("#manga-page-marks")
    def open_panel():
        if page.locator(".toc-btn").evaluate("b => !!b.closest('.hidden')"):
            page.mouse.click(590, 385)
        page.locator(".toc-btn").click()
        page.locator("#open-page-marks").click()
        expect(panel).to_be_visible()
    def original():
        return json.loads(history.read_text())[f"jm:{CID}"]["pos"].split(" P")[-1]
    page.goto(url)
    page.wait_for_function("() => [...document.querySelectorAll('#stage img')].filter(i => i.naturalWidth > 0).length === 2")
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/manga/history" in r.url):
        page.evaluate("saveProgress()")
    open_panel()
    expect(panel.get_by_text("收藏第 1 页")).to_be_enabled()
    panel.get_by_text("收藏第 3 页").click()
    expect(panel.get_by_text("已保存第 3 页")).to_be_visible()
    panel.get_by_text("备注", exact=True).click()
    panel.locator("textarea").fill("保留这个分镜")
    panel.get_by_text("保存备注").click()
    expect(panel.get_by_text("备注已保存")).to_be_visible()
    panel.get_by_text("收藏第 3 页").click()
    expect(panel.get_by_text("已保存第 3 页")).to_be_visible()
    expect(panel.locator("li")).to_have_count(1)
    assert original() == "1"
    page.goto("about:blank")
    Image.new("RGB", (420, 1200)).save(chapter / "0001.jpg")
    page.goto(url)
    page.wait_for_function("() => [...document.querySelectorAll('#stage img')].filter(i => i.naturalWidth > 0).length === 2")
    open_panel()
    expect(panel.get_by_text("保留这个分镜")).to_be_visible()
    panel.get_by_text("从这里阅读").click()
    expect(panel).not_to_be_visible()
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 2 屏 · 原第 3 页")
    img = page.locator("#stage img[src*='/img/2?']")
    expect(img).to_be_in_viewport()
    page.wait_for_function("() => document.querySelector('#stage img')?.naturalWidth > 0")
    assert original() == "3"

    path = base + f"/api/manga/jm/{CID}/bookmarks"
    response = page.request.post(path, data={"chapter_id":"removed", "page":42, "label":"下架章节"})
    assert response.ok
    open_panel()
    orphan = panel.locator("li").filter(has_text="下架章节")
    orphan.get_by_text("从这里阅读").click()
    expect(panel.get_by_role("status")).to_contain_text("当前目录无法唯一定位")
    assert original() == "3"
    page.once("dialog", lambda dialog: dialog.accept())
    orphan.get_by_text("移除").click()
    expect(orphan).to_have_count(0)
    expect(panel.locator("li")).to_have_count(1)
    assert original() == "3"


def test_missing_tail_uses_download_manifest_after_url_cache_expires(env):
    folder = env["dl"] / "jm" / CID
    _mark_current(_touch_pages(folder / CH1, 4))
    (folder / "_info.json").write_text(json.dumps({"chapters": [{"id": CH1, "download_page_count": 5}]}))
    local = env["c"].get(f"/api/manga/jm/{CID}/chapter/{CH1}/urls?catalog=local").get_json()
    assert local["partial_local"] and local["expected_count"] == 5
    assert local["page_numbers"] == [1, 2, 3, 4]
    assert not env["warmed"]
