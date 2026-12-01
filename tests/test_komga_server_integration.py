"""Verify account-scoped page exchange against a fresh, optional local Komga JAR."""

import io
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from zipfile import ZipFile

import pytest
import requests
from PIL import Image

pytestmark = pytest.mark.skipif(
    not os.getenv("WR_TEST_KOMGA_JAR"), reason="requires a local Komga JAR"
)


@pytest.fixture
def komga_server(tmp_path):
    jar = Path(os.environ["WR_TEST_KOMGA_JAR"]).resolve(strict=True)
    java = shutil.which("java")
    assert java, "Java 17 or newer is required for the optional Komga integration"
    log = tmp_path / "komga.log"
    with log.open("w") as output:
        command = [
            java,
            "-Xmx448m",
            f"-Duser.home={tmp_path}",
            "-jar",
            str(jar),
            "--server.address=127.0.0.1",
            "--server.port=0",
            f"--komga.config-dir={tmp_path / 'server'}",
            "--spring.main.banner-mode=off",
        ]
        process = subprocess.Popen(
            command,
            cwd=tmp_path,
            stdout=output,
            stderr=subprocess.STDOUT,
            env={
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(tmp_path),
                "LANG": "en_US.UTF-8",
            },
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and process.poll() is None:
                found = re.search(
                    r"Tomcat started on port ([0-9]+)",
                    log.read_text(encoding="utf-8", errors="replace"),
                )
                if found:
                    yield f"http://127.0.0.1:{found[1]}"
                    return
                time.sleep(0.1)
            pytest.fail(f"Temporary Komga did not start. See {log}")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def test_offline_page_only_returns_to_its_server_account(
    komga_server, tmp_path, monkeypatch
):
    from app import app
    from server import manga_api, state

    monkeypatch.setattr(state, "MANGA_STATE_DIR", str(tmp_path / "reader"))
    monkeypatch.setattr(manga_api, "MANGA_STATE_DIR", state.MANGA_STATE_DIR)
    monkeypatch.setattr(manga_api, "MANGA_HISTORY_FILE", str(tmp_path / "history.json"))
    app_client = app.test_client()
    series_folder = tmp_path / "library" / "Coastal surveys"
    series_folder.mkdir(parents=True)
    with ZipFile(series_folder / "Volume 1.cbz", "w") as archive:
        for index, color in enumerate(["teal", "orange", "navy"], 1):
            image = io.BytesIO()
            Image.new("RGB", (48, 72), color).save(image, "PNG")
            archive.writestr(f"page-{index}.png", image.getvalue())

    with requests.Session() as session:
        session.trust_env = False

        def api(method, path, **options):
            reply = session.request(
                method, komga_server + "/api/" + path, timeout=8, **options
            )
            reply.raise_for_status()
            return reply.json() if reply.content else None

        a = ("reader-a@example.invalid", secrets.token_hex(24))
        b = ("reader-b@example.invalid", secrets.token_hex(24))
        api(
            "POST",
            "v1/claim",
            headers={"X-Komga-Email": a[0], "X-Komga-Password": a[1]},
        )
        library = api(
            "POST",
            "v1/libraries",
            auth=a,
            json={"name": "Field library", "root": str(series_folder.parent)},
        )
        api(
            "POST",
            "v2/users",
            auth=a,
            json={
                "email": b[0],
                "password": b[1],
                "sharedAllLibraries": True,
                "roles": ["PAGE_STREAMING", "FILE_DOWNLOAD"],
            },
        )
        credentials = [
            api(
                "POST",
                "v2/users/me/api-keys",
                auth=user,
                json={"comment": "Test reader"},
            )["key"]
            for user in (a, b)
        ]

        def connect(key):
            response = app_client.post(
                "/api/home-libraries/connections",
                json={"name": "Home", "base_url": komga_server, "api_key": key},
            )
            assert response.status_code == 200
            return response.json["item"]["id"]

        ida, idb = map(connect, credentials)
        assert ida != idb
        deadline = time.monotonic() + 30
        series = book = None
        while time.monotonic() < deadline:
            series_page = api(
                "GET", "v1/series", auth=a, params={"library_id": library["id"]}
            )
            if series_page["content"]:
                series = series_page["content"][0]["id"]
                books = api("GET", f"v1/series/{series}/books", auth=a)["content"]
                if books and books[0]["media"]["pagesCount"] == 3:
                    book = books[0]["id"]
                    break
            time.sleep(0.2)
        assert series and book, "Komga did not finish indexing the synthetic CBZ"
        assert (
            app_client.delete("/api/home-libraries/connections/" + ida).status_code
            == 200
        )
        progress = dict(
            source="komga",
            comic_id=ida + "~" + series,
            chapter_id=book,
            pos="Survey P90 P2",
        )
        assert app_client.post("/api/manga/history", json=progress).json["ok"]

        def sync(connection):
            reply = app_client.post(f"/api/home-libraries/{connection}/sync-progress")
            assert reply.status_code == 200
            return reply.json["pending_progress"]

        def server_position(user):
            return api("GET", "v1/books/" + book, auth=user).get("readProgress")

        assert sync(idb) == 0
        assert server_position(a) is None and server_position(b) is None
        assert connect(credentials[0]) == ida
        deadline = time.monotonic() + 8
        while sync(ida) and time.monotonic() < deadline:
            time.sleep(0.1)
        read = server_position(a)
        assert read["page"] == 2 and not read["completed"]
        response = app_client.get(f"/api/home-libraries/{ida}/series/{series}/progress")
        assert response.status_code == 200
        assert [(v["book"], v["page"]) for v in response.json["items"]] == [(book, 2)]
        assert sync(ida) == 0 and server_position(a) == read
        assert server_position(b) is None
