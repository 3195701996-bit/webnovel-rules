import json

import pytest


@pytest.mark.parametrize("content", [[{"legacy": "保留的未知结构"}], "原始收藏", None, 7])
@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_wrong_shape_favorites_are_not_replaced(tmp_path, monkeypatch, content, method):
    import app
    import server.manga_api as api
    favorite = tmp_path / "favorites.json"
    favorite.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    original = favorite.read_bytes()
    monkeypatch.setattr(api, "MANGA_FAV_FILE", str(favorite))
    client = app.app.test_client()
    if method == "POST":
        response = client.post("/api/manga/favorites", json={"source": "mangadex", "comic_id": "guard"})
    else:
        response = client.delete("/api/manga/favorites/mangadex/guard")
    assert response.status_code == 500
    assert response.get_json()["error"]
    assert favorite.read_bytes() == original


@pytest.mark.parametrize("payload", [[1], "invalid", 42, {"source": ["mangadex"], "comic_id": "one"},
                                      {"source": "mangadex", "comic_id": {"id": "one"}}])
def test_invalid_favorite_request_is_rejected_without_writing(tmp_path, monkeypatch, payload):
    import app
    import server.manga_api as api
    favorite = tmp_path / "favorites.json"
    monkeypatch.setattr(api, "MANGA_FAV_FILE", str(favorite))
    response = app.app.test_client().post("/api/manga/favorites", json=payload)
    assert response.status_code == 400
    assert not favorite.exists()


def test_download_reports_auto_favorite_failure_without_overwriting_bad_store(tmp_path, monkeypatch):
    import app
    import server.manga_api as api
    favorite = tmp_path / "favorites.json"
    original = b'["keep-original"]'
    favorite.write_bytes(original)
    monkeypatch.setattr(api, "MANGA_FAV_FILE", str(favorite))
    starts = []
    def start(*args, **kwargs):
        starts.append((args, kwargs))
        return "mangadex:one", "queued"
    monkeypatch.setattr(api._manga_dl, "start", start)
    response = app.app.test_client().post("/api/manga/mangadex/one/download", json={"chapters": ["chapter-1"]})
    assert response.status_code == 200
    result = response.get_json()
    assert result["ok"] and result["status"] == "queued"
    assert result["favorited"] is False and result["favorite_warning"]
    assert len(starts) == 1 and starts[0][1]["chapters"] == ["chapter-1"]
    assert favorite.read_bytes() == original


def test_quick_membership_uses_only_saved_identity_and_refreshes_on_same_size_replace(tmp_path, monkeypatch):
    import os
    import app
    import server.manga_api as api

    path = tmp_path / "favorites.json"
    monkeypatch.setattr(api, "MANGA_FAV_FILE", str(path))
    def forbidden(*args, **kwargs):
        pytest.fail("opening a quick action must not scan downloads or contact the source")
    for name in ("_manga_adapter", "_manga_stats_request", "_manga_stats_get", "_local_cover_path"):
        monkeypatch.setattr(api, name, forbidden)
    client = app.app.test_client()
    def membership(source, key):
        resp = client.get(f"/api/manga/favorites/{source}/{key}")
        assert resp.status_code == 200 and resp.cache_control.no_store
        return resp.json["favorite"]
    assert membership("copymanga", "harbor") is False
    assert not path.exists()
    old = {"copymanga_web:harbor": {"title": "测绘"}, "jm:JM123": {"title": "测绘"}}
    path.write_text(json.dumps(old))
    assert membership("copymanga", "harbor")
    assert membership("jm", "123")
    assert not membership("mangadex", "harbor")
    st = path.stat()
    replacement = tmp_path / "replacement"
    replacement.write_bytes(path.read_bytes().replace(b"harbor", b"island"))
    os.utime(replacement, ns=(st.st_atime_ns, st.st_mtime_ns))
    replacement.replace(path)
    assert not membership("copymanga", "harbor") and membership("copymanga", "island")


@pytest.mark.parametrize("broken", [b'{"copy', b'{"copymanga:one": 7}'])
def test_unreadable_favorites_survive_open_add_and_remove(tmp_path, monkeypatch, broken):
    import app
    import server.manga_api as api
    path = tmp_path / "favorites.json"
    path.write_bytes(broken)
    monkeypatch.setattr(api, "MANGA_FAV_FILE", str(path))
    client = app.app.test_client()
    assert client.get("/api/manga/favorites/copymanga/one").status_code == 409
    assert client.post("/api/manga/favorites", json={"source": "copymanga", "comic_id": "one"}).status_code >= 400
    assert client.delete("/api/manga/favorites/copymanga/one").status_code >= 400
    assert path.read_bytes() == broken
