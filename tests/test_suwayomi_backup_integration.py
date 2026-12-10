"""Restore and re-export with the official optional producer, never a user server."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
import requests
import test_mihon_import

library = test_mihon_import.library
libraries = test_mihon_import.libraries
pytestmark = pytest.mark.skipif(
    not os.getenv("WR_TEST_SUWAYOMI_JAR"), reason="requires the official Suwayomi 2.4.2373 JAR"
)


def test_real_producer_roundtrip_preserves_sparse_reads(library, tmp_path):
    jar = Path(os.environ["WR_TEST_SUWAYOMI_JAR"]).resolve(strict=True)
    assert hashlib.sha256(jar.read_bytes()).hexdigest() == "dd05d523cc785b7acf90c9feac0bc84c53d5fb3af5ab2a33653646e2076e5217"
    java = os.getenv("WR_TEST_SUWAYOMI_JAVA") or shutil.which("java")
    assert java, "Java 25 or newer is required"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = tmp_path / "producer"
    root.mkdir()
    prefix = "-Dsuwayomi.tachidesk.config.server."
    command = [java, "-Xmx512m", "-Djava.awt.headless=true", f"-Duser.home={root}",
               f"-Djava.io.tmpdir={root}", prefix + f"rootDir={root}", prefix + "ip=127.0.0.1",
               prefix + f"port={port}", prefix + "initialOpenInBrowserEnabled=false",
               prefix + "systemTrayEnabled=false", prefix + "webUIEnabled=false",
               prefix + "backupInterval=0", "-jar", str(jar)]
    client, reader_root = library
    with (root / "server.log").open("w") as log, requests.Session() as session:
        session.trust_env = False
        process = subprocess.Popen(command, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                                   env={"PATH": os.environ.get("PATH", ""), "LANG": "en_US.UTF-8"})
        try:
            base = f"http://127.0.0.1:{port}/api/v1/"
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    response = session.get(base + "settings/about", timeout=0.5)
                    if response.ok:
                        assert response.json()["version"] == "v2.4.2373"
                        break
                except requests.RequestException:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail(f"Temporary Suwayomi did not start. See {root / 'server.log'}")
            original = Path(__file__).with_name("fixtures") / "mihon-0.21.3-harbour.tachibk"
            response = session.post(base + "backup/import", data=original.read_bytes(), timeout=30)
            response.raise_for_status()
            # The producer reports an unavailable extension: the export really has no source name.
            assert "MangaDex" in str(response.json()["missingSources"])
            response = session.get(base + "backup/export", timeout=15)
            response.raise_for_status()
            conflict = response.content
            bad = test_mihon_import.upload(client, "preview", conflict)
            assert bad.status_code == 400 and "重新排列分组" in bad.json["error"]
            assert not list(reader_root.rglob("*.json"))
            # Use its public reorder operation; never edit the emitted protobuf or database.
            session.patch(base + "category/reorder", data={"from": 1, "to": 1}, timeout=5).raise_for_status()
            response = session.get(base + "backup/export", timeout=15)
            response.raise_for_status()
            actual = response.content
            (tmp_path / "actual-producer.tachibk").write_bytes(actual)
            first = test_mihon_import.upload(client, "preview", actual).json
            assert first["rows"][0]["status"] == "unmatched"
            assert not list(reader_root.rglob("*.json"))
            mapping = json.dumps({test_mihon_import.SUWAYOMI_SOURCE: "mangadex"})
            preview = test_mihon_import.upload(client, "preview", actual, source_map=mapping).json
            row, = preview["rows"]
            assert row["groups"] == ["Harbour Charts"] and row["read_count"] == 2
            result = test_mihon_import.upload(client, "apply", actual, source_map=mapping,
                revision=preview["revision"], selected=json.dumps([{k: row[k] for k in ("id", "version")}]),
                options=json.dumps(test_mihon_import.OPTIONS))
            assert result.json["rows"][0]["status"] == "imported", result.json
            from server import manga_api
            history, = json.loads(Path(manga_api.MANGA_HISTORY_FILE).read_text()).values()
            assert history["pos"] == "Tide 3 P2" and len(history["read_chapter_ids"]) == 2
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
