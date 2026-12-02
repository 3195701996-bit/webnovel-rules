"""Device-local opt-in and pending chapter deliveries for one favorite subscription."""
import json
import threading

from engine.app_utils import atomic_write


# Toggle, unfollow and queue handoff share an order. The downloader never takes
# this lock, and handoff must run outside app_utils' non-reentrant JSON lock.
lock = threading.RLock()


def policy_path(snapshot_path):
    return snapshot_path.parent.parent / "_auto_download" / snapshot_path.name


def new_policy():
    return {"baseline_pending": True, "observed": [], "label_owners": {}, "pending": [], "last_error": ""}


def read(path):
    try:
        with path.open(encoding="utf-8") as stream:
            policy = json.load(stream)
    except FileNotFoundError:
        return None
    if (not isinstance(policy, dict) or type(policy.get("baseline_pending")) is not bool
            or not isinstance(policy.get("last_error"), str)
            or any(not isinstance(policy.get(key), list) or
                   any(not isinstance(cid, str) or not cid for cid in policy[key])
                   for key in ("observed", "pending"))):
        raise ValueError("自动下载记录无法读取")
    owners = policy.get("label_owners", {})
    if not isinstance(owners, dict) or any(not isinstance(owner, str) for owner in owners.values()):
        raise ValueError("自动下载章节名称记录无法读取")
    return policy


def view(policy, available, check_error=""):
    return dict(enabled=policy is not None, available=available,
                baseline_pending=bool(policy and policy["baseline_pending"]),
                pending_count=len(policy["pending"]) if policy else 0,
                last_error=(check_error or policy["last_error"]) if policy else "")


def deliver(path, policy, snapshot, label_key, downloaded, enqueue):
    """Journal newly detected IDs before dispatch. A replay checks the local media again."""
    revision = snapshot.get("release_revision", "")
    if policy.get("release_revision", "") != revision:
        policy = dict(new_policy(), release_revision=revision)
    events = snapshot["added"]
    observed = set(policy["observed"])
    chapters = snapshot["chapters"]
    # Keep the opt-in baseline even when the inbox has to rebuild a damaged
    # snapshot and a group disappears from the source for one check.
    retired = snapshot.get("retired", {})
    tracking_releases = "release_slots" in snapshot
    editions = {row.get("release_slot") or row["id"]: row["id"] for row in chapters}
    if tracking_releases:
        # Journal a chapter once, while resolving its chosen release ID at queue handoff.
        events = {slot: events[cid] for slot, cid in editions.items() if cid in events}
        retired = {slot: slot for slot in snapshot["release_slots"] if slot not in editions}
    seen_now = editions.keys() | events.keys() | retired.keys()
    # A renamed chapter keeps its old label reserved. Even after an inbox
    # rebuild, reissuing that label under a different ID needs manual review.
    owners = dict(policy.get("label_owners", {}))
    labels = ({slot: slot for slot in editions} if tracking_releases else
              {row["id"]: label_key(row["name"]) for row in chapters})
    retired_labels = retired if tracking_releases else {cid: label_key(name) for cid, name in retired.items()}
    for records in (labels, retired_labels):
        for cid, label in records.items():
            if label and owners.setdefault(label, cid) != cid:
                owners[label] = ""
    if policy["baseline_pending"]:
        atomic_write(path, dict(policy, baseline_pending=False, observed=sorted(seen_now), label_owners=owners))
        return

    candidates = set(policy["pending"]) | (events.keys() - observed)
    if not candidates:
        if not seen_now.issubset(observed) or owners != policy.get("label_owners"):
            atomic_write(path, dict(policy, observed=sorted(observed | seen_now), label_owners=owners))
        return
    eligible = [cid for cid, label in labels.items() if cid in candidates
                and events.get(cid, [""])[0] == "new" and owners.get(label) == cid]
    if eligible:
        complete = downloaded(chapters)
        eligible = [key for key in eligible if editions[key] not in complete]
    missing = [key for key in policy["pending"] if tracking_releases and key not in editions]
    current = dict(policy, observed=sorted(observed | seen_now), label_owners=owners, pending=eligible + missing,
                   last_error=policy["last_error"] if eligible else "")
    if current != policy:
        atomic_write(path, current)
    if not eligible:
        return

    try:
        status = enqueue([editions[key] for key in eligible])
    except Exception:
        status = "unavailable"
    if status == "accepted":
        atomic_write(path, dict(current, pending=missing, last_error=""))
    else:
        message = ("已有下载任务，待下次检查重试" if status == "busy"
                   else "新章未能加入下载，待下次检查重试")
        if current["last_error"] != message:
            atomic_write(path, dict(current, last_error=message))
