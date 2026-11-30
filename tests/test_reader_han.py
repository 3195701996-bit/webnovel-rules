from gzip import decompress
from importlib import resources

import pytest

from app import app
from server import reader_han


@pytest.mark.parametrize(("mode", "prefix"), [("s2t", "ST"), ("t2s", "TS")])
def test_reader_dictionary_is_the_packaged_opencc_data(mode, prefix):
    client = app.test_client()
    url = f"/api/reader/han/{mode}.tsv"
    plain = client.get(url, headers={"Accept-Encoding": "gzip;q=0"})
    assert plain.status_code == 200
    assert "Content-Encoding" not in plain.headers
    data = resources.files("opencc").joinpath("dictionary")
    parts = [data.joinpath(prefix + t + ".txt").read_text("utf-8").splitlines()
             for t in ("Characters", "Phrases")]
    assert plain.get_data(as_text=True).splitlines() == parts[0] + parts[1]
    compressed = client.get(url, headers={"Accept-Encoding": "gzip"})
    assert compressed.headers["Content-Encoding"] == "gzip"
    assert decompress(compressed.data) == plain.data
    assert compressed.get_etag() != plain.get_etag()
    assert "Accept-Encoding" in compressed.vary
    hit = client.get(url, headers={"Accept-Encoding": "gzip", "If-None-Match": compressed.headers["ETag"]})
    assert hit.status_code == 304 and not hit.data


def test_reader_dictionary_does_not_expose_other_package_resources():
    for item in ("original", "s2tw", "LICENSE", "other"):
        assert app.test_client().get(f"/api/reader/han/{item}.tsv").status_code == 404


def test_missing_reader_dictionary_is_retryable(monkeypatch):
    def unavailable(*args):
        raise FileNotFoundError
    reader_han._table.cache_clear()
    with monkeypatch.context() as m:
        m.setattr(reader_han.han_display, "table_bytes", unavailable)
        assert app.test_client().get("/api/reader/han/s2t.tsv").status_code == 503
    assert app.test_client().get("/api/reader/han/s2t.tsv").status_code == 200
