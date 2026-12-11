"""CI-only file partitions with complete inventories and immediate failure evidence."""
import hashlib
import json
import os
from pathlib import Path
import sys

import pytest


def pytest_addoption(parser):
    group = parser.getgroup("reader-ci")
    group.addoption("--ci-shard", help="One-based partition, for example 1/2")
    group.addoption("--ci-results", help="New directory outside the checkout for CI evidence")


def pytest_configure(config):
    choice, output = config.getoption("ci_shard"), config.getoption("ci_results")
    if choice is None and output is None:
        return
    try:
        index, count = map(int, choice.split("/"))
        if not 1 <= index <= count <= 16 or not output:
            raise ValueError()
    except (AttributeError, ValueError):
        raise pytest.UsageError("Use --ci-shard INDEX/COUNT with --ci-results NEW_DIRECTORY") from None
    directory = Path(output).resolve()
    if directory.is_relative_to(config.rootpath.resolve()):
        raise pytest.UsageError("CI results must stay outside the checkout")
    directory.mkdir(parents=True, exist_ok=False)
    config.pluginmanager.register(Results(config, index, count, directory), "reader-ci-results")


class Results:
    def __init__(self, config, index, count, directory):
        self.config, self.directory = config, directory
        # Fault-injection tests replace Path.open/builtins.open globally. Open
        # our owned evidence streams before any test can patch those functions.
        self.inventory_stream = (directory / "inventory.json").open("w", encoding="utf-8")
        self.report_stream = (directory / "reports.jsonl").open("w", encoding="utf-8")
        self.inventory = dict(index=index, count=count, python=".".join(map(str, sys.version_info[:2])),
                              revision=os.environ.get("GITHUB_SHA", "local"))

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        nodeids = [item.nodeid for item in items]
        if len(nodeids) != len(set(nodeids)):
            raise pytest.UsageError("Duplicate collected test identities")
        selected, other = [], []
        for item in items:
            filename = item.path.relative_to(config.rootpath).as_posix()
            bucket = int.from_bytes(hashlib.sha256(filename.encode()).digest(), "big")
            (selected if bucket % self.inventory["count"] == self.inventory["index"] - 1 else other).append(item)
        self.inventory.update(all_nodeids=nodeids, selected_nodeids=[item.nodeid for item in selected])
        self.write_inventory()
        config.hook.pytest_deselected(items=other)
        items[:] = selected

    def write_inventory(self):
        self.inventory_stream.seek(0)
        self.inventory_stream.truncate()
        self.inventory_stream.write(json.dumps(self.inventory, ensure_ascii=False, indent=2) + "\n")
        self.inventory_stream.flush()

    def pytest_runtest_logreport(self, report):
        row = dict(nodeid=report.nodeid, phase=report.when, outcome=report.outcome,
                   duration=report.duration)
        if report.failed:
            row["traceback"] = report.longreprtext
        self.report_stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.report_stream.flush()
        if report.failed:
            terminal = self.config.pluginmanager.get_plugin("terminalreporter")
            if terminal is not None:
                terminal.write_sep("!", f"Failure now: {report.nodeid} ({report.when})")
                terminal.write_line(report.longreprtext)

    def pytest_sessionfinish(self, session, exitstatus):
        self.inventory["exitstatus"] = int(exitstatus)
        self.write_inventory()

    def pytest_unconfigure(self):
        self.inventory_stream.close()
        self.report_stream.close()
