# -*- coding: utf-8 -*-
"""0.60.0 回归（离线）：正文净化补强 + "已下载内容"的重新净化。

用户反馈（原话）："以已导出的漫威心灵导师为例，里面存在大量的句末重复无意义生僻字
和广告如'换源'等"。对着**真实文件**取样后确认了两类污染：

  1. `【新章节更新迟缓的问题，在能换源的app上终于有了解决之道，这里下载huanyuanap】`
     —— 关键词里夹了"的"、下载域名写成 `huanyuanap`（单 p），旧规则（`换源app`、
     `huanyuanapp`）**都匹配不到**；
  2. `小书亭app` / `笔趣书阁` 这类"整行就是 App 名/站名"的广告；
  3. 纯 `─` 分隔线（实测该书导出文件里有 **5014 行**）——缓存里已经没有了，
     但**导出的 book.txt 是旧的**：净化改进了，导出文件不会自动跟着更新。

因此本文件锁两件事：

  A. 净化规则：上面两类必须清掉，同时**不能误伤作者正文**
     （"全都给我去下国家反诈APP！！！" 是作者原话，必须保留）；
  B. `POST /api/books/<key>/reclean`：能把**已经落盘**的章节缓存重新过一遍管线，
     先给 dry-run 数字、再真改；数字必须分得清"整行垃圾"与"行内改写"，
     且**幂等**（跑第二遍 0 改动），并重建全文导出。
"""
import json
import os
import shutil
import sys

import pytest

from novel_detail_web_actions import open_novel_tools

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.cleaner import clean_text  # noqa: E402

# 真实样本（取自用户导出的《在美漫当心灵导师的日子》book.txt 与章节缓存）
REAL_ADS = [
    '【新章节更新迟缓的问题，在能换源的app上终于有了解决之道，这里下载huanyuanap】',
    '【新章节更新迟缓的问题，在能换源的app上终于有了解决之道，这里下载huanyuanapp】',
    '小书亭app',
    '笔趣书阁',
    '言情小说吧免费阅读',
]
# 作者正文 / 正常句子：净化**必须保留**
MUST_KEEP = [
    '全都给我去下国家反诈APP！！！',
    '我打开了那个app看了看，觉得还行。',
    '他说：“这个 app 挺好用。”',
    '席勒重新拿起餐具，开始切割盘子上的食物，他说：“如果你对这个问题很好奇，那我们就先来谈谈西蓝花的问题。”',
]


# ── A. 净化规则 ───────────────────────────────────────────────────
@pytest.mark.parametrize("line", REAL_ADS)
def test_real_ad_lines_are_cleaned(line):
    assert clean_text(line).strip() == "", f"这条广告必须被清掉：{line!r}"


@pytest.mark.parametrize("line", MUST_KEEP)
def test_author_text_is_never_eaten(line):
    assert clean_text(line).strip() == line.strip(), f"正文被误删：{line!r}"


def test_standalone_title_line_is_removed_by_design():
    """整行章节标题属于"正文内标题残留"（分页站点会重复输出），净化按设计删除。
    缓存级另有保护：写回时**保留缓存首行标题**（见 reclean 用例）。"""
    assert clean_text("第一章 钱的问题").strip() == ""


def test_separator_lines_variants():
    for line in ('─' * 40, '── ─ ──', '━' * 10, '═══', '···', '※※※'):
        assert clean_text(line).strip() == "", f"分隔线必须清掉：{line!r}"


def test_separator_inside_text_keeps_content():
    out = clean_text("第一段正文。\n" + "─" * 20 + "\n第二段正文。")
    assert "第一段正文" in out and "第二段正文" in out
    assert "─" not in out


def test_inline_ad_removed_but_sentence_kept():
    """行内广告摘掉，句子本身留下（不能整句删）"""
    src = "他看着窗外，忽然想起【新章节更新迟缓的问题，在能换源的app上终于有了解决之道，这里下载huanyuanap】于是起身走了出去。"
    out = clean_text(src)
    assert "huanyuanap" not in out and "换源" not in out
    assert "他看着窗外" in out and "于是起身走了出去" in out


def test_cleaning_is_idempotent_on_clean_text():
    clean = ("席勒重新拿起餐具，开始切割盘子上的食物。\n"
             "“如果你对这个问题很好奇，那我们就先来谈谈西蓝花的问题。”")
    assert clean_text(clean_text(clean)).strip() == clean_text(clean).strip()


# ── B. reclean：已落盘内容的重新净化 ───────────────────────────────
@pytest.fixture(scope="module")
def client():
    import app
    app.app.config["TESTING"] = True
    return app.app.test_client()


@pytest.fixture()
def book(monkeypatch, tmp_path):
    """造一本"老缓存里带垃圾"的书：3 章缓存（1 章干净、2 章带广告与分隔线）"""
    import server.state as st
    from server.novel_api import BOOKS_DIR as API_BOOKS_DIR
    from engine.app_utils import cache_key_of

    books = tmp_path / "books"
    books.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(st, "BOOKS_DIR", str(books), raising=False)
    monkeypatch.setattr("server.novel_api.BOOKS_DIR", str(books), raising=False)
    assert API_BOOKS_DIR  # 存在性检查（import 失败会在这里暴露）
    key = "reclean_src_deadbeef"
    d = books / key
    d.mkdir(parents=True, exist_ok=True)
    chs = [{"name": f"第{i}章 测试", "url": f"https://t.example.com/b/{i}"} for i in (1, 2, 3)]
    with open(str(d / "_state.json"), "w", encoding="utf-8") as f:
        json.dump({"book": {"name": "净化测试书", "source_uid": "reclean_src",
                            "book_url": "https://t.example.com/b/"},
                   "chapters": chs,
                   "completed": [c["url"] for c in chs], "failed": {}}, f, ensure_ascii=False)
    bodies = {
        1: "第一章 测试\n\n这一章本来就很干净，不该被改动。",
        2: ("第二章 测试\n\n正文第一段，正常内容。\n"
            + "─" * 30 + "\n"
            "【新章节更新迟缓的问题，在能换源的app上终于有了解决之道，这里下载huanyuanap】\n"
            "小书亭app\n正文第二段，也要保留。"),
        3: ("第三章 测试\n\n全都给我去下国家反诈APP！！！\n"
            "他打开了那个app看了看。\n"),
    }
    for i, body in bodies.items():
        (d / (cache_key_of(chs[i - 1]["url"]) + ".cache")).write_text(body, encoding="utf-8")
    st.invalidate_book_state(str(d / "_state.json"))
    yield key, d, chs, bodies
    shutil.rmtree(str(books), ignore_errors=True)


def test_reclean_dry_run_reports_without_touching_files(client, book):
    key, d, chs, bodies = book
    r = client.post(f"/api/books/{key}/reclean?dry_run=1")
    assert r.status_code == 200
    o = r.get_json()
    assert o["dry_run"] is True and o["chapters"] == 3
    # 只有第 2 章带垃圾；第 1 章本来就干净、第 3 章是"作者正文"（含 app 字样但不该改）
    assert o["changed"] == 1, f"只有第 2 章需要净化（实际 {o['changed']}）"
    assert o["already_clean"] == 2
    # 整行垃圾：第 2 章的分隔线 + 广告句 + 小书亭app 共 3 行
    assert o["removed_lines"] == 3, o
    assert o["removed_chars"] > 0
    assert o["samples"], "必须给出被删内容样例（用户要核对删了什么）"
    assert o["txt_rebuilt"] is False, "dry-run 不许改任何东西"
    # 文件一个字都没动
    from engine.app_utils import cache_key_of
    p2 = d / (cache_key_of(chs[1]["url"]) + ".cache")
    assert p2.read_text(encoding="utf-8") == bodies[2]
    p3 = d / (cache_key_of(chs[2]["url"]) + ".cache")
    assert p3.read_text(encoding="utf-8") == bodies[3]


def test_reclean_rewrites_caches_and_keeps_author_text(client, book):
    key, d, chs, bodies = book
    from engine.app_utils import cache_key_of
    r = client.post(f"/api/books/{key}/reclean", json={"dry_run": False})
    assert r.status_code == 200
    o = r.get_json()
    assert o["dry_run"] is False and o["changed"] == 1 and o["failed"] == []

    p2 = d / (cache_key_of(chs[1]["url"]) + ".cache")
    t2 = p2.read_text(encoding="utf-8")
    assert "──────" not in t2 and "huanyuanap" not in t2 and "小书亭" not in t2
    assert "正文第一段" in t2 and "正文第二段" in t2, "正文段落不能被删"
    assert t2.startswith("第二章 测试"), "章节标题必须保留（净化不碰标题行）"

    p3 = d / (cache_key_of(chs[2]["url"]) + ".cache")
    t3 = p3.read_text(encoding="utf-8")
    assert "全都给我去下国家反诈APP！！！" in t3, "作者原话必须保留"
    assert "他打开了那个app看了看。" in t3

    # 干净的那章不许被改写（避免无谓写盘/指纹变化）
    p1 = d / (cache_key_of(chs[0]["url"]) + ".cache")
    assert p1.read_text(encoding="utf-8") == bodies[1]


def test_reclean_is_idempotent(client, book):
    key, d, chs, bodies = book
    client.post(f"/api/books/{key}/reclean", json={"dry_run": False})
    r2 = client.post(f"/api/books/{key}/reclean?dry_run=1").get_json()
    assert r2["changed"] == 0, "跑第二遍必须 0 改动（净化是幂等的）"
    assert r2["removed_lines"] == 0 and r2["removed_chars"] == 0


def test_reclean_rebuilds_export_without_source_or_network(client, book, monkeypatch):
    key, d, _, _ = book
    def forbidden(*args, **kwargs):
        raise AssertionError("本地重新净化不应依赖书源")
    monkeypatch.setattr("server.novel_api.get_by_uid", forbidden)
    (d / "book.txt").write_text("过期全文", encoding="utf-8")
    result = client.post(f"/api/books/{key}/reclean", json={"dry_run": False}).get_json()
    assert result["txt_rebuilt"] and not result["failed"]
    text = (d / "book.txt").read_text(encoding="utf-8")
    assert "正文第一段" in text and "过期全文" not in text and "huanyuanap" not in text


def test_reclean_reports_export_failure_and_keeps_old_export(client, book, monkeypatch):
    key, d, _, _ = book
    monkeypatch.setattr("server.novel_api._merge_book_txt", lambda *args: None)
    (d / "book.txt").write_text("原有全文", encoding="utf-8")
    result = client.post(f"/api/books/{key}/reclean", json={"dry_run": False}).get_json()
    assert not result["txt_rebuilt"]
    assert any(item["index"] == 0 and "全文" in item["reason"] for item in result["failed"])
    assert (d / "book.txt").read_text(encoding="utf-8") == "原有全文"


def test_reclean_missing_book_is_404(client, book):
    r = client.post("/api/books/no_such_book_zzz/reclean")
    assert r.status_code == 404


def test_reader_txt_preview_and_download_never_change_local_files(client, book):
    key, d, _, _ = book
    (d / 'book.txt').write_text('原始导出保留', encoding='utf-8')
    before = {path.name: path.read_bytes() for path in d.iterdir() if path.is_file()}
    preview = client.get(f'/api/books/{key}/txt/preview?clean=1&omit_promotions=0')
    assert preview.status_code == 200
    report = preview.get_json()
    assert report['exported_count'] == 3 and report['missing_count'] == 0
    response = client.get(f'/api/books/{key}/txt?layout=reader&clean=1&revision={report["revision"]}')
    assert response.status_code == 200
    text = response.get_data().decode('utf-8')
    assert '小书亭app' not in text and '正文第一段' in text
    assert response.headers['X-Export-Revision'] == report['revision']
    response.close()
    assert before == {path.name: path.read_bytes() for path in d.iterdir() if path.is_file()}


def test_reader_txt_stale_preview_or_changed_options_are_rejected(client, book):
    from engine.app_utils import cache_key_of
    key, d, chapters, _ = book
    report = client.get(f'/api/books/{key}/txt/preview').get_json()
    revision = report['revision']
    assert client.get(f'/api/books/{key}/txt?layout=reader&clean=0&revision={revision}').status_code == 409
    path = d / (cache_key_of(chapters[0]['url']) + '.cache')
    path.write_text(path.read_text() + '\n新正文。', encoding='utf-8')
    assert client.get(f'/api/books/{key}/txt?layout=reader&revision={revision}').status_code == 409
    assert client.get(f'/api/books/{key}/txt?layout=reader').status_code == 400
    assert client.get(f'/api/books/{key}/txt/preview?omit_promotions=maybe').status_code == 400


def test_epub_export_has_readable_navigation_and_format_bound_preview(client, book):
    import io
    from xml.etree import ElementTree as ET
    from zipfile import ZIP_STORED, ZipFile
    from engine.app_utils import cache_key_of

    key, directory, chapters, _ = book
    url = f'/api/books/{key}'
    path = directory / (cache_key_of(chapters[0]['url']) + '.cache')
    path.write_text('剧情 <甲> & 乙\x02。', encoding='utf-8')
    txt = client.get(f'{url}/txt/preview').get_json()
    assert client.get(f'{url}/epub?revision={txt["revision"]}').status_code == 409
    report = client.get(f'{url}/epub/preview').get_json()
    with client.get(f'{url}/epub?revision={report["revision"]}') as response:
        assert response.mimetype == 'application/epub+zip'
        with ZipFile(io.BytesIO(response.get_data())) as archive:
            first = archive.infolist()[0]
            assert first.filename == 'mimetype' and first.compress_type == ZIP_STORED
            assert archive.read(first) == b'application/epub+zip'
            rootfile = ET.fromstring(archive.read('META-INF/container.xml')).find('.//{*}rootfile')
            package = ET.fromstring(archive.read(rootfile.attrib['full-path']))
            manifest = {item.get('id'): item.get('href') for item in package.findall('.//{*}item')}
            spine = [manifest[item.get('idref')] for item in package.findall('.//{*}itemref')]
            navigation = ET.fromstring(archive.read('EPUB/' + manifest['nav'])).findall('.//{*}a')
            assert [link.get('href') for link in navigation] == spine
            assert [link.text for link in navigation] == [ch['heading'] for ch in report['chapters']]
            documents = [ET.fromstring(archive.read('EPUB/' + href)) for href in spine]
            assert '剧情 <甲> & 乙' in ''.join(documents[0].itertext())
    path.write_text('章节已更新。', encoding='utf-8')
    assert client.get(f'{url}/epub?revision={report["revision"]}').status_code == 409


def test_reclean_original_recovery_preview_and_explicit_restore(client, book):
    from engine.app_utils import cache_key_of
    key, d, chapters, bodies = book
    path = d / (cache_key_of(chapters[1]["url"]) + ".cache")
    client.post(f"/api/books/{key}/reclean", json={"dry_run": False})
    cleaned = path.read_bytes()
    listing = client.get(f"/api/books/{key}/reclean/recovery").get_json()
    assert listing["count"] == 1 and listing["items"][0]["restorable"]
    assert all("original" not in item for item in listing["items"])
    identity = listing["items"][0]["id"]
    preview = client.post(f"/api/books/{key}/reclean/restore", json={"ids": [identity]}).get_json()
    assert preview["dry_run"] and preview["restored"] == 0 and path.read_bytes() == cleaned
    result = client.post(f"/api/books/{key}/reclean/restore",
                         json={"ids": [identity], "dry_run": False}).get_json()
    assert result["restored"] == 1 and result["txt_rebuilt"] and not result["export_error"]
    assert path.read_text(encoding="utf-8") == bodies[2]
    assert client.get(f"/api/books/{key}/reclean/recovery").get_json()["items"][0]["already_original"]


def test_reclean_recovery_refuses_new_content_and_invalid_boolean(client, book):
    from engine.app_utils import cache_key_of
    key, d, chapters, _ = book
    client.post(f"/api/books/{key}/reclean", json={"dry_run": False})
    identity = client.get(f"/api/books/{key}/reclean/recovery").get_json()["items"][0]["id"]
    path = d / (cache_key_of(chapters[1]["url"]) + ".cache")
    path.write_text("用户后续下载的新内容", encoding="utf-8")
    result = client.post(f"/api/books/{key}/reclean/restore",
                         json={"ids": [identity], "dry_run": False}).get_json()
    assert not result["items"][0]["ok"] and result["restored"] == 0
    assert path.read_text() == "用户后续下载的新内容"
    assert client.post(f"/api/books/{key}/reclean/restore",
                       json={"ids": [identity], "dry_run": "false"}).status_code == 400


@pytest.mark.parametrize("already_original", [False, True])
def test_recovery_listing_uses_catalog_order_and_keeps_unmapped_archives_last(client, book, already_original):
    from engine.app_utils import cache_key_of
    from engine.text_recovery import save_cleaned_cache, restore_cleaned_cache
    import server.state as st

    key, directory, _, _ = book
    records = []
    for index in range(4):
        chapter = {"name": "第一章（跨卷重置）", "url": f"https://t.example.com/order/{index}"}
        filename = cache_key_of(chapter["url"]) + ".cache"
        original = f"章节{index}\n原文与广告。"
        (directory / filename).write_text(original, encoding="utf-8")
        identity = save_cleaned_cache(str(directory), filename, original, f"章节{index}\n原文。")
        records.append((identity, chapter))
    # Deliberately oppose hash order so this cannot pass by coincidence or by
    # sorting repeated chapter titles rather than the real directory positions.
    records.sort(reverse=True, key=lambda record: record[0])
    first, second, third, historical = records
    if already_original:
        restore_cleaned_cache(str(directory), first[0], dry_run=False)
    invalid_id = "0" * 64
    (directory / ".reclean-originals" / (invalid_id + ".json")).write_text("{}", encoding="utf-8")
    state_path = directory / "_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["chapters"] = [first[1], second[1], first[1], third[1]]
    state_path.write_text(json.dumps(state), encoding="utf-8")
    st.invalidate_book_state(str(state_path))

    def snapshot():
        return {str(path.relative_to(directory)): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in directory.rglob("*") if path.is_file()}

    before = snapshot()
    response = client.get(f"/api/books/{key}/reclean/recovery")
    assert response.status_code == 200
    listing = response.get_json()
    ids = [item["id"] for item in listing["items"]]
    assert listing["count"] == 5
    assert ids[:3] == [first[0], second[0], third[0]]
    assert ids[3:] == sorted([historical[0], invalid_id])
    item = listing["items"][0]
    assert item["already_original"] is already_original
    assert item["label"] == "第1项 · 第一章（跨卷重置） / 第3项 · 第一章（跨卷重置）"
    assert next(item for item in listing["items"] if item["id"] == historical[0])["label"] == "历史章节（目录已变化）"
    assert next(item for item in listing["items"] if item["id"] == invalid_id)["conflict"]
    assert snapshot() == before
    assert client.get(f"/api/books/{key}/reclean/recovery").get_json() == listing

    state["chapters"] = [third[1], first[1], second[1]]
    state_path.write_text(json.dumps(state), encoding="utf-8")
    st.invalidate_book_state(str(state_path))
    before = snapshot()
    reordered = client.get(f"/api/books/{key}/reclean/recovery").get_json()
    assert [item["id"] for item in reordered["items"]][:3] == [third[0], first[0], second[0]]
    assert [item["id"] for item in reordered["items"]][3:] == ids[3:]
    assert snapshot() == before


def test_reclean_preview_reports_promotions_after_400_changes_without_writes(client, book):
    """预览必须扫完整本，不能把前400章的抽样冒充全书结论。"""
    from engine.app_utils import cache_key_of
    import server.state as st

    key, d, _, _ = book
    state_path = d / "_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    chapters = []
    before = {}
    for i in range(502):
        promo = i >= 401
        name = "推书《测试作品》" if promo else f"第{i + 1}章 测试"
        url = f"https://t.example.com/audit/{i}"
        chapters.append({"name": name, "url": url})
        body = ("《测试作品》\n求帮忙追读！" if promo else "正常剧情。")
        raw = name + "\n\n" + body + "\n小书亭app"
        path = d / (cache_key_of(url) + ".cache")
        path.write_text(raw, encoding="utf-8")
        before[path] = path.read_bytes()
    state["chapters"] = chapters
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    before[state_path] = state_path.read_bytes()
    st.invalidate_book_state(str(state_path))

    response = client.post(f"/api/books/{key}/reclean?dry_run=1")
    assert response.status_code == 200
    result = response.get_json()
    assert result["scanned"] == 502 and result["changed"] == 502
    assert result["review_count"] == 101
    assert len(result["review_items"]) == 100 and result["review_truncated"]
    assert result["review_items"][0]["index"] == 402
    assert all(item["review_only"] for item in result["review_items"])
    assert not result["txt_rebuilt"]
    assert all(path.read_bytes() == raw for path, raw in before.items())


def test_reclean_reports_truthful_totals(client, book):
    """释放量与实际差异必须对得上（不夸大也不藏）"""
    key, d, chs, bodies = book
    from engine.app_utils import cache_key_of
    r = client.post(f"/api/books/{key}/reclean?dry_run=1").get_json()
    diff = 0
    for i in (1, 2, 3):
        _p = d / (cache_key_of(chs[i - 1]["url"]) + ".cache")
        body = bodies[i]
        head, _s, rest = body.partition("\n")
        cleaned = clean_text(rest)
        if cleaned.strip() == rest.strip():
            continue          # 未改动的章节不计入（与端点同一判据）
        diff += max(0, len(rest) - len(cleaned))
    assert r["removed_chars"] == diff, f"报的 {r['removed_chars']} 与实际 {diff} 不符"


# ── R77（2026-09-18 逐源实测抓到的两类残留）────────────────────────────
# 来源：tools/probe_novel_sources.py --deep 对 16 个手机口径源抽"中段一章"检查，
# 在 精华书阁（夹在段落中间的换域名广告）与 啃书网（章节开头的导语推广）各抓到一处。
# 两条都要求"站方口吻词 + 动作词"同时出现，反例守护在下面。

def test_site_redirect_ad_inside_paragraph_is_removed():
    """换域名广告**夹在正文段落中间**（无换行）：实测原文

    「…相传为一位菩萨的悟道最快更新请浏览器输入-JHSSD.COM-到新笔趣阁进行查看可当陈平安…」
    """
    from engine.cleaner import clean_text
    raw = ("有一块大石，相传为一位菩萨的悟道"
           "最快更新请浏览器输入-JHSSD.COM-到新笔趣阁进行查看"
           "可当陈平安问了好几个人，竟然人人都说不知什么如去寺")
    out = clean_text(raw)
    assert "JHSSD" not in out and "新笔趣阁" not in out and "浏览器输入" not in out, out
    assert "相传为一位菩萨的悟道" in out, "广告前后的正文必须保留：%s" % out
    assert "可当陈平安问了好几个人" in out, "广告前后的正文必须保留：%s" % out


def test_promo_lead_line_is_removed():
    """章节开头的导语推广：实测原文「一秒记住♂ ，更新快，，免费读！」"""
    from engine.cleaner import clean_text
    raw = "一秒记住♂ ，更新快，，免费读！\n\n新书的重心在于构建一个光怪陆离的仙侠世界"
    out = clean_text(raw)
    assert "一秒记住" not in out and "免费读" not in out, out
    assert "新书的重心在于" in out, out


def test_normal_prose_with_similar_words_is_kept():
    """反例：正文里的普通叙述不得被误删（正则必须要求"站方口吻+动作词"同现）"""
    from engine.cleaner import clean_text
    for raw in ("他输入密码查看结果，发现一切正常。",
                "陈平安一秒钟记住了一百个字。",
                "她快速更新了名单，然后查看了一遍。"):
        out = clean_text(raw)
        assert raw.replace("，", "，") in out or len(out) >= len(raw) - 2, (
            "疑似误伤正文：%r → %r" % (raw, out))


# ── C. 0.74.14：本轮实测抓到的那几类垃圾，也必须能被 reclean 清掉 ──────────
# 背景：用户在手机上的动作是"设置 → 那本书 → 重新净化"。本轮新增的判据
# （整行 JUNK_LINE_RES / 行内 INLINE_JUNK_RES / L6 家族词）如果只在**新抓取**
# 生效、对**已落盘缓存**不生效，用户就得删书重下——所以这条路径要单独锁。
MEASURED_JUNK_BODIES = {
    # 实测原样（思路客第131章）：垃圾**粘在正文行尾**而不是独立行
    1: ("第一百三十一章 书生弟子\n\n"
        "傅玉叹了口气。吴鸢好像自言自语道。\n"
        "、更新快,会员同步书架,请关注\xa0gegegengxin\xa0(按住三秒复制)\xa0下载免费阅读器!!  "
        "章节错误,点此报送(免注册), 报送后维护人员会在两分钟内校正章节内容,请耐心等待。\n"
        "read3();\n"
        "本站重要通知:请使用本站的免费小说APP,无广告、破防盗版、"),
    # 实测原样（大帝书阁第130章）：JSON 残块 + JS 残句
    2: ("第一百三十章 山水少年\n\n"
        "杨老头犟不过，只好答应\n"
        "\",\"message\":\"已经订阅 先定个小目标，比如1秒记住：书客居手机版阅读网址：\n"
        "cambrian.render('body')\n('body')"),
}
MEASURED_JUNK_WORDS = ("按住三秒复制", "meinvmei", "报送后维护人员", "read3();",
                       "已经订阅", "先定个小目标", "书客居", "cambrian",
                       "免费小说APP", "破防盗版")


@pytest.fixture()
def junk_book(monkeypatch, tmp_path):
    """一本"老缓存里带本轮实测垃圾"的书（2 章带垃圾 + 1 章干净对照）"""
    import server.state as st
    from engine.app_utils import cache_key_of

    books = tmp_path / "books2"
    books.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(st, "BOOKS_DIR", str(books), raising=False)
    monkeypatch.setattr("server.novel_api.BOOKS_DIR", str(books), raising=False)
    key = "isiluke_deadbeef"
    d = books / key
    d.mkdir(parents=True, exist_ok=True)
    chs = [{"name": f"第{i}章 测试", "url": f"https://www.isiluke.la/read/1/{i}.html"}
           for i in (1, 2, 3)]
    with open(str(d / "_state.json"), "w", encoding="utf-8") as f:
        json.dump({"book": {"name": "剑来", "source_uid": "思路客_isiluke_la__www.isiluke.la",
                            "book_url": "https://www.isiluke.la/read/1/"},
                   "chapters": chs, "completed": [c["url"] for c in chs], "failed": {}},
                  f, ensure_ascii=False)
    clean = "第三章 测试\n\n这一章本来就很干净，不该被改动一个字符。"
    for i, body in MEASURED_JUNK_BODIES.items():
        (d / (cache_key_of(chs[i - 1]["url"]) + ".cache")).write_text(body, encoding="utf-8")
    (d / (cache_key_of(chs[2]["url"]) + ".cache")).write_text(clean, encoding="utf-8")
    st.invalidate_book_state(str(d / "_state.json"))
    yield key, d, chs, clean
    shutil.rmtree(str(books), ignore_errors=True)


def test_reclean_removes_measured_junk_from_disk(client, junk_book):
    """实测垃圾必须能从**已落盘**的缓存里清掉（不是只对新抓取生效）"""
    key, d, chs, clean = junk_book
    r = client.post(f"/api/books/{key}/reclean", json={"dry_run": False})
    j = r.get_json()
    assert j["changed"] == 2 and not j["failed"], j

    from engine.app_utils import cache_key_of
    for i in (1, 2):
        txt = (d / (cache_key_of(chs[i - 1]["url"]) + ".cache")).read_text(encoding="utf-8")
        hits = [w for w in MEASURED_JUNK_WORDS if w in txt]
        assert not hits, f"第{i}章仍有残留 {hits}"
        # 缓存首行标题不参与净化（否则 L3 会把标题本身删掉）
        assert txt.split("\n")[0].strip() == MEASURED_JUNK_BODIES[i].split("\n")[0].strip(), \
            "缓存标题行被破坏"
    t1 = (d / (cache_key_of(chs[0]["url"]) + ".cache")).read_text(encoding="utf-8")
    assert "傅玉叹了口气" in t1, "正文被误删"
    t2 = (d / (cache_key_of(chs[1]["url"]) + ".cache")).read_text(encoding="utf-8")
    assert "杨老头犟不过" in t2, "正文被误删"
    # 干净章必须逐字不变（reclean 只动需要动的）
    t3 = (d / (cache_key_of(chs[2]["url"]) + ".cache")).read_text(encoding="utf-8")
    assert t3 == clean, "干净章节被改动"


def test_reclean_on_measured_junk_is_idempotent(client, junk_book):
    key, _d, _chs, _clean = junk_book
    assert client.post(f"/api/books/{key}/reclean",
                       json={"dry_run": False}).get_json()["changed"] == 2
    second = client.post(f"/api/books/{key}/reclean", json={"dry_run": False}).get_json()
    assert second["changed"] == 0, f"不幂等：第二遍仍在改 {second}"
    assert second["already_clean"] == 3, second


def test_preview_rejects_changed_text_before_writing_any_chapter(client, book):
    from engine.app_utils import cache_key_of
    key, directory, chapters, _ = book
    path = f"/api/books/{key}/reclean"
    original = directory / (cache_key_of(chapters[1]["url"]) + ".cache")
    later = directory / (cache_key_of(chapters[-1]["url"]) + ".cache")
    old = original.read_bytes()
    edition = client.post(path).json
    assert len(edition["revision"]) == 64
    later.write_bytes(later.read_bytes().replace("他".encode(), "她".encode()))
    res = client.post(path, json={"dry_run": False, "revision": edition["revision"], "keep":[]})
    assert res.status_code == 409
    assert original.read_bytes() == old and not (directory / ".reclean-originals").exists()
    edition = client.post(path).json
    for bad in ({"keep":[True]}, {"keep":["other"]}, {"dry_run":[]}, {"dry_run":"false"}):
        assert client.post(path, json={"dry_run":False, "revision":edition["revision"], **bad}).status_code == 400
    assert original.read_bytes() == old


def test_protected_promo_survives_reorder_and_both_reader_exports(client, book):
    from engine.app_utils import cache_key_of
    from server.state import invalidate_book_state
    from io import BytesIO
    from zipfile import ZipFile
    key, directory, chapters, _ = book
    path = f"/api/books/{key}"
    statefile = directory / "_state.json"
    state = json.loads(statefile.read_text())
    state["chapters"][1]["name"] = "推书《测试作品》"
    statefile.write_text(json.dumps(state))
    invalidate_book_state(str(statefile))
    file = directory / (cache_key_of(chapters[1]["url"]) + ".cache")
    original = "推书《测试作品》\n\n《测试作品》\n求帮忙追读！\n小书亭app"
    file.write_text(original)
    edition = client.post(path + "/reclean").json
    item = next(r for r in edition["candidates"] if r["index"] == 2)
    opts = dict(dry_run=False, revision=edition["revision"], keep=[item["id"]])
    assert client.post(path + "/reclean", json=opts).json["kept_count"] == 1
    state["chapters"].reverse()
    state["chapters"][0], state["chapters"][1] = state["chapters"][1], state["chapters"][0]
    statefile.write_text(json.dumps(state)); invalidate_book_state(str(statefile))
    assert client.post(path + "/reclean", json=opts).status_code == 409
    new = client.post(path + "/reclean").json
    first = new["candidates"][0]
    assert (first["index"], first["id"], first["kept"]) == (1, item["id"], True)
    assert file.read_text() == original
    for fmt in ("txt", "epub"):
        query = dict(clean=1, omit_promotions=1)
        report = client.get(path + f"/{fmt}/preview", query_string=query).json
        assert report["omitted_count"] == 0 and report["kept_count"] == 1
        artifact = client.get(path + "/" + fmt, query_string=dict(query, revision=report["revision"], layout="reader"))
        if fmt == "epub":
            with ZipFile(BytesIO(artifact.data)) as archive:
                data = b"".join(archive.read(n) for n in archive.namelist() if n.endswith(".xhtml"))
        else:
            data = artifact.data
        assert "小书亭app".encode() in data
    cleared = client.post(path + "/reclean", json=dict(dry_run=False, revision=new["revision"], keep=[])).json
    assert cleared["changed"] == 1 and cleared["kept_count"] == 0 and "小书亭app" not in file.read_text()
    assert client.get(path + "/txt/preview?omit_promotions=1").json["omitted_count"] == 1


def test_chrome_compares_inline_edit_and_preserves_selected_chapter(client, book, reader_browser):
    from playwright.sync_api import expect
    from engine.app_utils import cache_key_of
    key, directory, chapters, _ = book
    base, page = reader_browser
    first, second = [directory / (cache_key_of(ch["url"]) + ".cache") for ch in chapters[:2]]
    first.write_text("他笑着说：“我在给朋友推书。”\n桥边🌧️ www.example.com 雨停了。")
    original = second.read_bytes()
    page.goto(base + f"/novel_detail?key={key}")
    open_novel_tools(page)
    page.locator("#clean-btn").click()
    dialog = page.get_by_role("dialog", name="清洗已下载正文")
    one = dialog.locator("section").filter(has_text="目录第 1 项")
    two = dialog.locator("section").filter(has_text="目录第 2 项")
    one.get_by_text("查看差异").click()
    expect(dialog.locator("pre").first.locator("mark")).to_contain_text("www.example.com")
    expect(dialog.locator("pre").last).to_contain_text("雨停了")
    expect(dialog.locator("pre").last).not_to_contain_text("www.example.com")
    expect(dialog.get_by_text("本章生效规则", exact=False)).to_be_visible()
    dialog.get_by_text("返回章节列表").click()
    two.get_by_role("checkbox").check()
    dialog.get_by_text("确认清洗（1 章）").click()
    expect(dialog.get_by_role("status")).to_contain_text("已清洗 1 章，保留 1 章")
    assert original == second.read_bytes() and "www.example.com" not in first.read_text()
    assert "我在给朋友推书。" in first.read_text()
    txt = client.get(f"/api/books/{key}/txt").data.decode("utf-8-sig")
    assert "我在给朋友推书。" in txt and "www.example.com" not in txt and "小书亭app" in txt
    dialog.get_by_text("关闭", exact=True).click()
    open_novel_tools(page)
    page.locator("#clean-btn").click()
    expect(two.get_by_role("checkbox")).to_be_checked()
    two.get_by_role("checkbox").uncheck()
    dialog.get_by_text("取消").click()
    assert original == second.read_bytes()
    assert client.post(f"/api/books/{key}/reclean").json["kept_count"] == 1


def test_thousand_chapter_filter_preserves_identity_and_cancel(book, reader_browser):
    from engine.app_utils import cache_key_of
    from server.state import invalidate_book_state
    key, directory, _, _ = book
    state_path = directory / "_state.json"
    state = json.loads(state_path.read_text())
    chapters = [{"name":f"第{i}章 雨夜", "url":f"https://sample.invalid/series/{i}"} for i in range(1, 1001)]
    state.update(chapters=chapters, completed=[c["url"] for c in chapters])
    state_path.write_text(json.dumps(state)); invalidate_book_state(str(state_path))
    for chapter in chapters:
        (directory / (cache_key_of(chapter["url"]) + ".cache")).write_text("雨夜读书。\n小书亭app")
    base, page = reader_browser
    page.set_viewport_size({"width":390, "height":780})
    page.goto(base + f"/novel_detail?key={key}")
    open_novel_tools(page)
    page.locator("#clean-btn").click()
    dialog = page.get_by_role("dialog", name="清洗已下载正文")
    search = dialog.get_by_role("searchbox")
    search.fill("1000")
    assert dialog.locator(".clean-chapter").count() == 1
    row = dialog.locator(".clean-chapter").filter(has_text="第1000章 雨夜")
    row.get_by_role("checkbox").check()
    row.get_by_text("查看差异").click()
    from playwright.sync_api import expect
    expect(dialog.locator("pre").first).to_contain_text("小书亭app")
    dialog.get_by_text("返回章节列表").click()
    expect(search).to_have_value("1000")
    expect(row.get_by_role("checkbox")).to_be_checked()
    expect(dialog.get_by_role("status")).to_contain_text("全书已选 999 章")
    dialog.get_by_text("取消").click()
    assert not (directory / ".reclean-originals").exists()
    assert not (directory.parent.parent / "novel_cleaning_exceptions.json").exists()


def test_large_diff_paging_and_keep_storage_corruption(client, book):
    from engine.app_utils import cache_key_of
    key, directory, chapters, _ = book
    path = f"/api/books/{key}/reclean"
    file = directory / (cache_key_of(chapters[0]["url"]) + ".cache")
    long_line = "剧情开场" * 800 + " www.example.com " + "下半段" * 900
    file.write_text(long_line)
    row = next(r for r in client.post(path).json["candidates"] if r["index"] == 1)
    diff_path = path + "/diff/" + row["id"]
    query = dict(version=row["version"])
    first = client.get(diff_path, query_string=query).json
    from engine.cleaner import clean_text
    assert first["total"] > 1 and "行内广告" in first["rules"]
    chunks = [client.get(diff_path, query_string=dict(query,page=i)).json["change"] for i in range(first["total"])]
    assert ''.join(chunk["before"] for chunk in chunks) == long_line
    assert ''.join(chunk["after"] for chunk in chunks) == clean_text(long_line)
    assert client.get(diff_path, query_string=dict(query,page=first["total"])).status_code == 400
    file.write_text("后续更新。")
    assert client.get(diff_path, query_string=query).status_code == 409
    keep_file = directory.parent.parent / "novel_cleaning_exceptions.json"
    keep_file.write_bytes(b'{damaged')
    assert client.post(path, json={"dry_run":False}).status_code == 409
    assert client.get(f"/api/books/{key}/epub/preview").status_code == 409
    assert keep_file.read_bytes() == b'{damaged'


def test_all_body_removed_is_retained_in_cache_and_reader_editions(client, book):
    from io import BytesIO
    from zipfile import ZipFile
    from engine.app_utils import cache_key_of

    key, directory, chapters, _ = book
    first = chapters[0]
    file = directory / (cache_key_of(first["url"]) + ".cache")
    original = (first["name"] + "\n\n小书亭app").encode()
    file.write_bytes(original)
    path = f"/api/books/{key}"
    preview = client.post(path + "/reclean").json
    item = next(row for row in preview["candidates"] if row["index"] == 1)
    assert not item["changed"] and "全部正文" in item["review_reason"]
    result = client.post(path + "/reclean", json=dict(dry_run=False, revision=preview["revision"], keep=[]))
    assert result.status_code == 200 and file.read_bytes() == original
    for fmt in ("txt", "epub"):
        report = client.get(path + "/" + fmt + "/preview").json
        assert report["auto_retained"] == [dict(source_index=1, name=first["name"])]
        response = client.get(path + "/" + fmt, query_string=dict(layout="reader", revision=report["revision"]))
        assert response.status_code == 200
        data = response.data
        if fmt == "epub":
            with ZipFile(BytesIO(data)) as archive:
                data = b"".join(archive.read(n) for n in archive.namelist() if n.endswith(".xhtml"))
        assert "小书亭app".encode() in data


def test_malformed_directory_and_shared_legacy_cache_refuse_reviewed_write(book):
    from engine.app_utils import cache_key_of
    from engine.cleaning_review import ReviewError, reclean

    _, directory, chapters, _ = book
    suffix = "x" * 60
    for prefix in ("one/", "two/"):
        chapters.append(dict(name="旧版缓存", url=prefix + suffix))
    path = directory / (cache_key_of(suffix) + ".cache")
    path.write_text("小书亭app\n那天我们一起离开。", encoding="utf-8")
    chapters.extend([None, {"url": ["invalid"]}])
    before = {p: p.read_bytes() for p in directory.iterdir()}
    preview = reclean(directory, chapters, dry=True)
    assert [item["index"] for item in preview["failed"]] == [4, 5, 6, 7]
    with pytest.raises(ReviewError, match="部分章节无法核对"):
        reclean(directory, chapters, dry=False, revision=preview["revision"], keep=[])
    assert all(path.read_bytes() == data for path, data in before.items())


def test_concurrent_confirms_apply_only_the_reviewed_edition(book):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from engine.cleaning_review import ReviewError, reclean

    _, directory, chapters, _ = book
    preview = reclean(directory, chapters, dry=True)
    start = Barrier(2)

    def confirm():
        start.wait(timeout=5)
        try:
            return reclean(directory, chapters, dry=False, revision=preview["revision"], keep=[])["changed"]
        except ReviewError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: confirm(), range(2))) == [preview["changed"], 409]


def test_numbered_references_at_start_of_prose_survive_next_to_real_headers():
    paragraphs = [
        "第1000章第1段，故事里的人继续寻找前面的路。",
        "第三章的结尾，他写道：“走吧。”",
        "番外篇里两个人重逢",
        "后记里她写下了 new ideas，留待明日。",
    ]
    source = "\n".join(["第十一章 来信", *paragraphs, "小书亭app"])
    assert clean_text(source).splitlines() == paragraphs


def test_vertical_epub_preserves_spine_and_combines_only_short_numbers(client, book):
    from io import BytesIO
    from zipfile import ZipFile
    from lxml import etree
    from engine.app_utils import cache_key_of

    key, directory, chapters, _ = book
    url = f'/api/books/{key}/epub'
    sentence = '今日は12月3日。2026年・A23B・全角１２・<本文> & 続き。'
    (directory / (cache_key_of(chapters[0]['url']) + '.cache')).write_text(sentence)
    horizontal = client.get(url + '/preview').json
    vertical = client.get(url + '/preview?vertical=1').json
    assert horizontal['vertical'] is False and vertical['vertical'] is True
    assert horizontal['revision'] != vertical['revision']
    assert client.get(url, query_string={'revision': vertical['revision']}).status_code == 409
    assert client.get(url + '/preview?vertical=true').status_code == 400
    assert client.get(f'/api/books/{key}/txt/preview?vertical=1').status_code == 400
    with client.get(url, query_string={'vertical': 1, 'revision': vertical['revision']}) as response:
        assert response.status_code == 200
        with ZipFile(BytesIO(response.data)) as archive:
            opf = etree.fromstring(archive.read('EPUB/package.opf'))
            spine = opf.find('{*}spine')
            assert spine.get('page-progression-direction') == 'rtl'
            nav = etree.fromstring(archive.read('EPUB/nav.xhtml'))
            hrefs = [a.get('href') for a in nav.findall('.//{*}a')]
            assert hrefs == [item.get('idref') + '.xhtml' for item in spine]
            for path in ['nav.xhtml', *hrefs]:
                root = etree.fromstring(archive.read('EPUB/' + path))
                assert root.find('.//{*}link').get('href') == 'vertical.css'
            css = archive.read('EPUB/vertical.css').decode()
            assert 'writing-mode: vertical-rl' in css and 'text-combine-upright: all' in css
            p = etree.fromstring(archive.read('EPUB/' + hrefs[0])).find('.//{*}p')
            assert ''.join(p.itertext()) == sentence
            assert [s.text for s in p.findall('{*}span')] == ['12', '3']
    with client.get(url, query_string={'revision': horizontal['revision']}) as response:
        with ZipFile(BytesIO(response.data)) as archive:
            assert 'EPUB/vertical.css' not in archive.namelist()
            assert b'class="tcy"' not in archive.read('EPUB/chapter-1.xhtml')
