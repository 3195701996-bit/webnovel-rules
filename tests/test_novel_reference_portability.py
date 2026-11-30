"""Desktop half of NovelReferencePortabilityTest. Both runners consume the same frozen vectors."""
import json
import runpy
from pathlib import Path
from urllib.parse import quote

import pytest

from engine.novel_locations import visible_lines

ASSETS = (Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/paragraph_reference")


def checked(response):
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


@pytest.mark.parametrize("existing_bookmarks", [False, True], ids=["no-bookmarks-file", "existing-bookmarks"])
def test_desktop_emits_north_and_resolves_apk_south(tmp_path, monkeypatch, existing_bookmarks):
    from app import app
    from server import novel_api

    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "books"))
    if existing_bookmarks:
        (tmp_path / "novel_bookmarks.json").write_text('{"其他图册":{"saved":{"note":"旧书签"}}}', encoding="utf-8")

    raw = (ASSETS / "survey.json").read_text(encoding="utf-8")
    survey = json.loads(raw)
    mount = runpy.run_path(str(ASSETS / "survey_fixture.py"))["mounted_survey"]
    with mount(raw), app.test_client() as client:
        root = "/api/books/" + quote(survey["bookKey"], safe="")
        detail = checked(client.get(root))
        assert detail["key"] == survey["bookKey"]
        entry, = detail["chapters"]
        chapter = checked(client.get(f"{root}/chapter/{entry['index']}"))
        assert entry["downloaded"] and chapter["downloaded"]
        assert chapter["url"] == entry["url"] == survey["state"]["chapters"][0]["url"]
        assert chapter["content"] == survey["content"].strip()
        lines = visible_lines(chapter)

        # Desktop emits the northern reading from the live chapter URL and revision.
        north = survey["desktop"]
        paragraph = north["paragraph"]
        start = lines[paragraph].index(north["quote"])
        assert start == north["start"]
        created = checked(client.post(root + "/references", json={"anchor": {
            "url": chapter["url"], "revision": chapter["revision"], "paragraph": paragraph, "start": start,
        }}))
        assert created["reference"] == north["reference"]
        assert (created["paragraph"], created["quote"]) == (paragraph, north["quote"])

        # The APK must produce these exact bytes for its separate southern reading.
        south = survey["apk"]
        resolved = checked(client.post(root + "/references/resolve", json={"reference": south["reference"]}))
        assert (resolved["mode"], resolved["missing"], resolved["next"]) == ("exact", 0, "")
        hit, = resolved["items"]
        assert (hit["url"], hit["index"], hit["revision"], hit["title"]) == (
            chapter["url"], chapter["index"], chapter["revision"], chapter["name"])
        assert (hit["paragraph"], hit["start"], hit["quote"]) == (south["paragraph"], south["start"], south["quote"])
        assert lines[hit["paragraph"]][hit["start"]:] == hit["quote"]
        assert checked(client.get(root + "/bookmarks"))["items"] == []
