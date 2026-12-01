"""Real routes; only the external museum transport is replaced."""

from copy import deepcopy
from io import BytesIO
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import pytest
from PIL import Image
from engine.manga import source_packages as pack

SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "static/manga-sources/cleveland-prints.manga-source.json"
)
API = "/api/manga-source-packages"


@pytest.fixture
def setup(tmp_path, monkeypatch, isolated_comic_library):
    client, root = isolated_comic_library
    monkeypatch.setattr(pack.config, "MANGA_DIR", str(tmp_path))
    calls = []
    item = dict(
        id=111654,
        title="凯风快晴",
        share_license_status="CC0",
        images={"web": {"url": "https://openaccess-cdn.clevelandart.org/test.jpg"}},
    )
    photo = BytesIO()
    Image.effect_noise((300, 220), 55).convert("RGB").save(photo, "JPEG")

    def transport(url, hosts, limit):
        pack.safe_url(url, hosts)
        calls.append(url)
        u = urlsplit(url)
        if u.hostname == "openaccess-cdn.clevelandart.org":
            return "image/jpeg", photo.getvalue()
        if u.path.endswith("/111654"):
            return "application/json", json.dumps(dict(data=item)).encode()
        assert parse_qs(u.query)["q"] == ["北斋 & Fuji"]
        return "application/json", json.dumps(
            dict(
                data=[item, dict(item, id=9, share_license_status="restricted")],
                info={"total": 2},
            )
        ).encode()

    monkeypatch.setattr(pack, "read_bytes", transport)
    # Existing isolated_comic_library deliberately rejects all online adapters.
    from server import state, manga_api

    monkeypatch.setattr(manga_api, "_manga_adapter", state._manga_adapter)
    monkeypatch.setattr(manga_api, "_manga_read_adapter", state._manga_read_adapter)
    return client, json.loads(SAMPLE.read_bytes()), calls, photo.getvalue()


def install(client, spec, enabled=True):
    preview = client.post(API + "/preview", json={"package": spec})
    assert preview.status_code == 200, preview.json
    data = preview.json
    return client.post(
        API + "/install",
        json=dict(
            package=spec,
            digest=data["digest"],
            expectedRevision=data["currentRevision"],
            enabled=enabled,
        ),
    )


def test_import_upgrade_disable_offline_and_restart(setup):
    client, p, calls, photo = setup
    assert client.get("/manga-source-packages").status_code == 200
    response = install(client, p)
    assert response.status_code == 201 and not calls
    first = response.json["item"]
    key = first["source"]
    assert any(
        row["key"] == key for row in client.get("/api/manga/sources").json["sources"]
    )
    found = client.get(
        "/api/manga/search", query_string=dict(source=key, q="北斋 & Fuji", page=1)
    )
    assert found.status_code == 200 and len(found.json["results"]) == 1, found.json
    book = f"/api/manga/{key}/111654"
    assert client.get(book).json["chapters"][0]["id"] == "main"
    pages = client.get(book + "/chapter/main/urls").json["images"]
    assert len(pages) == 1 and pages[0]["url"].startswith(book)
    assert client.get(pages[0]["url"]).data == photo
    new = deepcopy(p)
    new.update(name="北斋画册", version=2)
    upgraded = install(client, new).json["item"]
    assert upgraded["source"] == key and upgraded["name"] == "北斋画册"
    path = API + "/" + key + "/state"
    assert (
        client.post(
            path, json=dict(enabled=False, expectedRevision=first["revision"])
        ).status_code
        == 409
    )
    off = client.post(
        path, json=dict(enabled=False, expectedRevision=upgraded["revision"])
    ).json["item"]
    assert not off["enabled"]
    calls.clear()
    assert client.get(pages[0]["url"]).data == photo
    assert not client.get(
        "/api/manga/search", query_string=dict(source=key, q="北斋 & Fuji")
    ).json["results"]
    assert client.get(book + "/chapter/main/img/99?catalog=local").status_code == 404
    assert not calls
    assert client.post(
        path, json=dict(enabled=True, expectedRevision=off["revision"])
    ).json["item"]["enabled"]


def test_failed_validation_and_busy_never_publish(setup):
    client, p, calls, _ = setup
    old = install(client, p).json["item"]
    new = deepcopy(p)
    new["version"] = 2
    with pack.using(old["source"]):
        assert install(client, new).status_code == 409
    assert (
        client.post(
            API + "/preview", json={"package": dict(p, name="同版本修改")}
        ).status_code
        == 409
    )
    invalid = deepcopy(new)
    invalid["run"] = "anything"
    assert client.post(API + "/preview", json={"package": invalid}).status_code == 422
    assert (
        client.post(
            API + "/preview",
            data='{"package":{},"package":{}}',
            content_type="application/json",
        ).status_code
        == 400
    )
    assert client.get(API).json["items"] == [old] and not calls
    with pytest.raises(pack.PackageError):
        pack.safe_url("https://elsewhere.example/image.jpg", p["hosts"]["image"])


@pytest.mark.parametrize("width", [320, 1280])
def test_picker_preview_cancel_upgrade_and_disable(
    reader_browser, tmp_path, monkeypatch, width
):
    from playwright.sync_api import expect

    monkeypatch.setattr(pack.config, "MANGA_DIR", str(tmp_path))
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 680})
    page.goto(base + "/sources")
    page.get_by_role("link", name="安装与管理漫画源包").click()
    page.get_by_role("button", name="预览 Cleveland CC0 版画源").click()
    page.get_by_role("button", name="取消", exact=True).click()
    expect(page.locator("#installed")).to_have_text("尚未安装漫画源包")
    with page.expect_file_chooser() as pick:
        page.locator("#file").click()
    pick.value.set_files(str(SAMPLE))
    page.get_by_role("button", name="确认安装").click()
    expect(page.locator("#installed")).to_contain_text("v1 · 已启用")
    page.get_by_role("button", name="停用", exact=True).click()
    expect(page.locator("#installed")).to_contain_text("已停用")
    spec = json.loads(SAMPLE.read_bytes())
    spec.update(name="Cleveland 木版画", version=2)
    page.get_by_text("粘贴 JSON", exact=True).click()
    page.get_by_label("漫画源声明").fill(json.dumps(spec, ensure_ascii=False))
    page.get_by_role("button", name="预览声明").click()
    page.get_by_role("button", name="确认更新").click()
    expect(page.locator("#installed")).to_contain_text("Cleveland 木版画 · v2 · 已停用")
    page.reload()
    page.get_by_role("button", name="启用", exact=True).click()
    expect(page.locator("#installed")).to_contain_text("v2 · 已启用")
    broken = dict(spec, version=3)
    broken["detail"] = dict(spec["detail"], root="other")
    page.locator("#file").set_input_files({
        "name": "upgrade.json", "mimeType": "application/json",
        "buffer": json.dumps(broken).encode(),
    })
    expect(page.get_by_role("status")).to_contain_text("身份已改变")
    expect(page.locator("#review")).to_be_hidden()
    page.locator("#file").set_input_files({
        "name": "encoding.json", "mimeType": "application/json",
        "buffer": SAMPLE.read_bytes().replace(b"Cleveland", b"\xff"),
    })
    expect(page.get_by_role("status")).to_contain_text("UTF-8")
    expect(page.locator("#review")).to_be_hidden()
    page.reload()
    expect(page.locator("#installed")).to_contain_text("v2 · 已启用")



def test_registry_corruption_keeps_builtin_sources_and_original_file(setup):
    from engine.manga.manager import list_adapters

    client, p, _, _ = setup
    install(client, p)
    store = Path(pack.config.MANGA_DIR) / "_source_packages.json"
    rows = json.loads(store.read_bytes())
    rows[next(iter(rows))]["digest"] = "invalid"
    raw = json.dumps(rows).encode()
    store.write_bytes(raw)
    assert client.get(API).status_code == 503
    assert not any(row["key"].startswith("ext_") for row in list_adapters())
    assert store.read_bytes() == raw


def test_queued_download_blocks_mutation_until_cancelled(setup):
    from engine.manga.download_manager import DownloadManager
    from engine.manga.manager import get_adapter

    client, p, _, _ = setup
    row = install(client, p).json["item"]
    key = row["source"]
    previous = get_adapter(key)
    manager = DownloadManager()
    task = key + ":111654"
    manager._tasks[task] = {"source": key, "comic_id": "111654", "status": "queued"}
    state = {"expectedRevision": row["revision"], "enabled": False}
    with pytest.raises(pack.PackageError) as exc:
        manager.change_source_package("state", state, key)
    assert exc.value.code == "source_busy"
    manager.cancel(task)
    assert (
        manager.change_source_package("state", state, key)[0]["item"]["enabled"]
        is False
    )
    assert manager.start(key, "111654", "北斋")[1] == "source_retired"
    from engine.manga.base import MangaError

    with pytest.raises(MangaError):
        previous.search("Hokusai")


def test_empty_rights_filtered_page_preserves_museum_pagination(setup, monkeypatch):
    client, p, _, _ = setup
    key = install(client, p).json["item"]["source"]

    def only_restricted(url, hosts, limit):
        return "application/json", json.dumps(
            {"info": {"total": 7}, "data": [{"share_license_status": "restricted"}]}
        ).encode()

    monkeypatch.setattr(pack, "read_bytes", only_restricted)

    def search(page):
        return client.get(
            "/api/manga/search", query_string=dict(q="版画", page=page, source=key)
        ).json

    result = search(1)
    assert result["results"] == [] and result["has_more"]
    assert not search(3)["has_more"]


def test_different_catalogs_allow_the_same_title_work_and_chapter_id(
    setup, monkeypatch
):
    client, first, _, first_image = setup
    second = deepcopy(first)
    second["packageId"] = "org.example.volcanic-prints"
    second["name"] = first["name"]
    second["hosts"]["catalog"] = ["catalog.example.org"]
    second["hosts"]["image"] = ["prints.example.org"]
    for field in ("search", "detail"):
        second[field]["url"] = second[field]["url"].replace(
            "openaccess-api.clevelandart.org", "catalog.example.org"
        )
    second_image = BytesIO()
    Image.new("RGB", (250, 140), "teal").save(second_image, "PNG")
    original_transport = pack.read_bytes

    def transport(url, hosts, limit):
        host = urlsplit(pack.safe_url(url, hosts)).hostname
        if host == "catalog.example.org":
            row = {
                "id": 111654,
                "title": "山麓图录",
                "share_license_status": "CC0",
                "images": {"web": {"url": "https://prints.example.org/view.png"}},
            }
            return "application/json", json.dumps(
                {"data": row if urlsplit(url).path.endswith("/111654") else [row]}
            ).encode()
        if host == "prints.example.org":
            return "image/png", second_image.getvalue()
        return original_transport(url, hosts, limit)

    monkeypatch.setattr(pack, "read_bytes", transport)
    a, b = [install(client, p).json["item"] for p in (first, second)]
    assert a["source"] != b["source"]
    for item, title, data in [
        (a, "凯风快晴", first_image),
        (b, "山麓图录", second_image.getvalue()),
    ]:
        query = client.get(
            "/api/manga/search",
            query_string={"q": "北斋 & Fuji", "source": item["source"]},
        ).json["results"]
        assert [(row["title"], row["sources"][0]["id"]) for row in query] == [
            (title, "111654")
        ]
        book = "/api/manga/" + item["source"] + "/111654"
        assert client.get(book).json["title"] == title
        url = client.get(book + "/chapter/main/urls").json["images"][0]["url"]
        assert url.startswith(book + "/") and client.get(url).data == data

    takeover = deepcopy(second)
    takeover.update(packageId=first["packageId"], version=2)
    rejected = client.post(API + "/preview", json={"package": takeover})
    assert (rejected.status_code, rejected.json["code"]) == (409, "identity_conflict")
    assert client.get(API).json["items"] == [a, b]
    assert (
        client.post(
            f"{API}/{a['source']}/state",
            json=dict(enabled=False, expectedRevision=a["revision"]),
        ).status_code
        == 200
    )
    assert (
        client.get("/api/manga/" + b["source"] + "/111654").json["title"] == "山麓图录"
    )


def test_competing_previews_do_not_overwrite_first_committed_upgrade(setup):
    client, p, _, _ = setup
    current = install(client, p).json["item"]
    specs = [dict(p, version=2, name="第一版式"), dict(p, version=3, name="第二版式")]
    writes = []
    for spec in specs:
        pr = client.post(API + "/preview", json={"package": spec}).json
        writes.append(
            dict(
                package=spec,
                digest=pr["digest"],
                expectedRevision=pr["currentRevision"],
                enabled=True,
            )
        )
    assert (
        writes[0]["expectedRevision"]
        == writes[1]["expectedRevision"]
        == current["revision"]
    )
    accepted = client.post(API + "/install", json=writes[0])
    assert accepted.status_code == 200
    rejected = client.post(API + "/install", json=writes[1])
    assert (rejected.status_code, rejected.json["code"]) == (409, "conflict")
    assert client.get(API).json["items"] == [accepted.json["item"]]

def test_installed_metadata_in_stdlib_only_process(setup, tmp_path, monkeypatch):
    client, spec, _, _ = setup
    manga = tmp_path / "manga"
    manga.mkdir()
    monkeypatch.setattr(pack.config, "MANGA_DIR", str(manga))
    key = install(client, spec).json["item"]["source"]
    code = """
import sys
from engine.manga.manager import adapter_meta, get_adapter, list_adapters, local_only_work

key = sys.argv[1]
assert key in {row['key'] for row in list_adapters()}
assert adapter_meta(key)['registered']
assert not local_only_work(key, '111654')
assert get_adapter(key).key == key
assert sys.modules.keys().isdisjoint({'engine.opds', 'engine.app_utils', 'lxml', 'requests', 'opencc'})
"""
    subprocess.run(
        [sys.executable, "-B", "-S", "-c", code, key],
        cwd=SAMPLE.parents[2],
        env={**os.environ, "WR_DATA_DIR": str(tmp_path)},
        check=True,
    )
