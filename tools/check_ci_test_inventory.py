"""Reject missing, duplicate, unfinished or failed CI pytest partitions."""
import argparse
import json
from pathlib import Path


def verify(directory, versions, count, revision):
    inventories = list(Path(directory).glob("**/inventory.json"))
    assert len(inventories) == len(versions) * count, "Missing or additional partition artifacts"
    runs = {}
    for path in inventories:
        row = json.loads(path.read_text(encoding="utf-8"))
        version, index = row["python"], row["index"]
        assert version in versions and 1 <= index <= count
        assert (version, index) not in runs, "Duplicate partition"
        assert row["count"] == count and row["revision"] == revision
        assert row.get("exitstatus") == 0, "Partition failed or never finished"
        all_ids, chosen = row["all_nodeids"], row["selected_nodeids"]
        assert all_ids and chosen and len(all_ids) == len(set(all_ids))
        assert len(chosen) == len(set(chosen)) and set(chosen) <= set(all_ids)
        reports = [json.loads(line) for line in (path.parent / "reports.jsonl").read_text(encoding="utf-8").splitlines()]
        assert {r["nodeid"] for r in reports} == set(chosen), "Selected tests did not all run"
        assert all(r["outcome"] in ("passed", "skipped") for r in reports), "A test phase failed"
        by_node = {nodeid: [] for nodeid in chosen}
        for report in reports:
            by_node[report["nodeid"]].append(report)
        for phases in by_node.values():
            assert len({r["phase"] for r in phases}) == len(phases), "Duplicate test phase"
            assert {r["phase"] for r in phases} >= {"setup", "teardown"}, "Incomplete test protocol"
            assert any(r["phase"] == "call" or (r["phase"] == "setup" and r["outcome"] == "skipped")
                       for r in phases), "No executed or explicitly skipped test"
        runs[version, index] = row
    totals = {}
    for version in versions:
        rows = [runs[version, index] for index in range(1, count + 1)]
        baseline = rows[0]["all_nodeids"]
        assert all(row["all_nodeids"] == baseline for row in rows), "Different full collections"
        selected = [nodeid for row in rows for nodeid in row["selected_nodeids"]]
        assert len(selected) == len(set(selected)), "Tests ran in multiple partitions"
        assert set(selected) == set(baseline), "Partitions omitted collected tests"
        totals[version] = len(selected)
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--versions", nargs="+", required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.directory, args.versions, args.count, args.revision), ensure_ascii=False))
