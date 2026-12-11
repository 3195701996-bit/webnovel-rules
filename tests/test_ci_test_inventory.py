"""Exercise the CI reporter with real pytest subprocesses; reject incomplete runs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from tools.check_ci_test_inventory import verify

ROOT = Path(__file__).resolve().parents[1]
VERSION = ".".join(map(str, sys.version_info[:2]))


def invoke(suite, results, shard, extra=()):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               PYTHONDONTWRITEBYTECODE="1", GITHUB_SHA="fixture-revision")
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "tools.pytest_ci_shard",
                           "--ci-shard", shard, "--ci-results", str(results),
                           "-q", "-p", "no:cacheprovider", *extra], cwd=suite, env=env,
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)


@pytest.fixture
def complete(tmp_path):
    suite = tmp_path / "suite"
    suite.mkdir()
    # Both file buckets get a real parametrized test and an explicit skip.
    names = {}
    for index in range(32):
        name = f"test_sample_{index}.py"
        bucket = int.from_bytes(hashlib.sha256(name.encode()).digest(), "big") % 2
        names.setdefault(bucket, name)
    assert set(names) == {0, 1}
    for name in names.values():
        (suite / name).write_text("import pytest\n@pytest.mark.parametrize('x',[1,2])\n"
                                 "def test_ok(x): assert x>0\n"
                                 "def test_skip(): pytest.skip('independent service absent')\n")
    output = tmp_path / "results"
    for index in (1, 2):
        result = invoke(suite, output / str(index), f"{index}/2")
        assert result.returncode == 0, result.stdout
    return suite, output


def test_real_partitions_cover_all_identities_and_keep_skips_explicit(complete):
    _, output = complete
    assert verify(output, [VERSION], 2, "fixture-revision") == {VERSION: 6}
    rows = [json.loads(p.read_text()) for p in output.glob("*/inventory.json")]
    assert not set(rows[0]["selected_nodeids"]) & set(rows[1]["selected_nodeids"])
    records = [json.loads(line) for p in output.glob("*/reports.jsonl") for line in p.read_text().splitlines()]
    assert sum(row["outcome"] == "skipped" for row in records) == 2


@pytest.mark.parametrize("damage", ["missing", "unfinished", "revision", "overlap", "collection", "reports", "phase"])
def test_incomplete_or_mixed_runs_cannot_pass(complete, damage):
    _, output = complete
    path = output / "2/inventory.json"
    row = json.loads(path.read_text())
    if damage == "missing":
        shutil.rmtree(path.parent)
    elif damage == "reports":
        (path.parent / "reports.jsonl").write_text("")
    elif damage == "phase":
        records = path.parent / "reports.jsonl"
        records.write_text(records.read_text().splitlines()[0] + "\n")
    else:
        if damage == "unfinished":
            row.pop("exitstatus")
        elif damage == "revision":
            row["revision"] = "different-source"
        elif damage == "overlap":
            row["selected_nodeids"] = json.loads((output / "1/inventory.json").read_text())["selected_nodeids"]
        elif damage == "collection":
            row["all_nodeids"].append("test_missing.py::test_unverified")
        path.write_text(json.dumps(row))
    with pytest.raises(AssertionError):
        verify(output, [VERSION], 2, "fixture-revision")


def test_failure_has_immediate_traceback_and_original_failure_exit(tmp_path):
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_failure.py").write_text("def test_fail():\n assert False, 'failure-before-later-tests'\n")
    result = invoke(suite, tmp_path / "results", "1/1")
    assert result.returncode == 1
    assert "Failure now: test_failure.py::test_fail (call)" in result.stdout
    assert "failure-before-later-tests" in result.stdout
    records = [json.loads(line) for line in (tmp_path / "results/reports.jsonl").read_text().splitlines()]
    failure, = [row for row in records if row["outcome"] == "failed"]
    assert "failure-before-later-tests" in failure["traceback"]
    with pytest.raises(AssertionError):
        verify(tmp_path / "results", [VERSION], 1, "fixture-revision")


def test_collection_only_is_not_a_completed_test_run(tmp_path):
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_ok.py").write_text("def test_ok(): pass\n")
    result = invoke(suite, tmp_path / "results", "1/1", ["--collect-only"])
    assert result.returncode == 0
    with pytest.raises((AssertionError, FileNotFoundError)):
        verify(tmp_path / "results", [VERSION], 1, "fixture-revision")


def test_fault_injection_cannot_replace_reporter_file_handles(tmp_path):
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_patch.py").write_text(
        "from pathlib import Path\n"
        "def test_replaced_open(monkeypatch):\n"
        " monkeypatch.setattr(Path, 'open', lambda *a, **k: object())\n")
    result = invoke(suite, tmp_path / "results", "1/1")
    assert result.returncode == 0, result.stdout
    assert verify(tmp_path / "results", [VERSION], 1, "fixture-revision") == {VERSION: 1}
