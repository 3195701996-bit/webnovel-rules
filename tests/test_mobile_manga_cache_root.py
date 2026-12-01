"""The Android host may relocate temporary manga media without moving downloads."""
import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("profile,selected", [("mobile", True), ("desktop", False)])
def test_manga_cache_location_is_mobile_only(tmp_path, profile, selected):
    data = tmp_path / "runtime"
    media = tmp_path / "chosen" / "pages"
    expected = media if selected else data / "manga" / "_cache"
    result = subprocess.run(
        [sys.executable, "-c", "from engine.config import MANGA_CACHE_DIR, MANGA_DOWNLOADS_DIR;"
         "print(MANGA_CACHE_DIR, MANGA_DOWNLOADS_DIR, sep='\\n')"],
        env=dict(os.environ, WR_DATA_DIR=str(data), WR_PROFILE=profile, WR_MOBILE_MANGA_CACHE=str(media)),
        capture_output=True, text=True, check=True,
    )
    assert result.stdout.splitlines() == [str(expected), str(data / "manga" / "downloads")]



def test_offline_reader_does_not_freeze_engine_paths_before_host_init(tmp_path):
    code = """
import sys
sys.path.insert(0, 'android/app/src/main/python')
import android_speech_segments
import android_scan_preview
assert 'engine.config' not in sys.modules
from server import mobile_entry
mobile_entry.get_runtime().initialize(sys.argv[1], manga_cache=sys.argv[2])
from engine import config
assert config.MANGA_CACHE_DIR == sys.argv[2]
"""
    subprocess.run([sys.executable, "-c", code, str(tmp_path / "runtime"), str(tmp_path / "media")],
                   check=True)
