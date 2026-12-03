from contextlib import nullcontext
import hashlib

from engine import translation_packs as models
from server import state


def test_model_install_is_explicit_verified_and_confined_to_library(tmp_path, monkeypatch):
    from app import app

    client = app.test_client()
    data = tmp_path / "library"
    monkeypatch.setattr(state, "DATA_DIR", str(data))
    asset = dict(hash=hashlib.sha256(b"file").hexdigest(), size=4, location="public-model")
    monkeypatch.setattr(models, "manifest", lambda: {"enzh": {"model": asset}})
    calls = []
    payload = b"oops"

    class Response:
        status_code = 200

        def iter_content(self, size):
            yield payload

    def download(url, **options):
        calls.append(url)
        return nullcontext(Response())

    monkeypatch.setattr(models.requests, "get", download)
    route = "/api/translation-models"
    assert not client.get(route).json["enzh"]["ready"]
    assert client.get(route + "/enzh/model").status_code == 404
    assert client.post(route + "/unknown/install").status_code == 404
    assert client.post(route + "/enzh/install", environ_base={"REMOTE_ADDR": "192.0.2.1"}).status_code == 403
    assert not calls and not data.exists()
    assert client.post(route + "/enzh/install").status_code == 503
    assert not list((data / "translation-models").iterdir())
    payload = b"file"
    assert client.post(route + "/enzh/install").json["ok"]
    assert client.get(route).json["enzh"]["ready"]
    assert client.get(route + "/enzh/model").data == payload
    assert client.post(route + "/enzh/install").json["ok"]
    assert calls == [models.CDN + "public-model"] * 2
    models.local_file(data, asset).write_bytes(b"lost")
    assert not client.get(route).json["enzh"]["ready"]
    assert client.post(route + "/enzh/install").json["ok"]
