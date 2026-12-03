"""Field-level review of a single privately bound Markdown block."""
import hashlib
import json
import re

from . import annotation_topics as topics
from . import novel_annotations as marks
from .novel_locations import LocationError

NOTE = "**个人想法**"
TAGS = "**标签**"


def markdown(directory, state, exported, notes):
    if len(exported["items"]) != 1:
        raise LocationError("目录文件每次投递一条摘录")
    item = exported["items"][0]
    body = exported["markdown"].rstrip("\n")
    if notes and not item["note"]:
        body += "\n\n" + NOTE + "\n\n> "
    tags = marks.get_item(directory, state, item["id"]).get("tags", [])
    lines = ["- " + marks._markdown_literal(tag) for tag in tags]
    return body + "\n\n" + TAGS + "\n\n" + ("\n".join(lines) or "（无）") + "\n"


def _literal(line):
    return re.sub(r"\\([\\`*_#<>\[\]|~.)+=-])", r"\1", line).replace("&amp;", "&")


def _quoted(block):
    lines = block.split("\n")
    if not all(line == ">" or line.startswith("> ") for line in lines):
        raise ValueError
    return "\n".join(_literal(line[2:]) for line in lines if line != ">")


def _fields(block, token, notes):
    if not isinstance(block, str):
        raise TypeError
    lines = block.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if (lines[0] != f"<!-- webnovel:begin:v1:{token} -->" or
            lines[-1] != f"<!-- webnovel:end:v1:{token} -->"):
        raise ValueError
    parts = "\n".join(lines[1:-1]).split("\n\n")
    if len(parts) != (8 if notes else 6) or not parts[0].startswith("# ") or not parts[1].startswith("## "):
        raise ValueError
    if parts[-3] != TAGS or not parts[-1].startswith("[回到原文](<") or (notes and parts[3] != NOTE):
        raise ValueError
    tags = parts[-2].split("\n")
    if tags != ["（无）"] and not all(t.startswith("- ") for t in tags):
        raise ValueError
    fields = {"quote": _quoted(parts[2]), "tags": topics.labels([] if tags == ["（无）"] else [_literal(t[2:]) for t in tags])}
    if notes:
        fields["note"] = marks._string(_quoted(parts[4]), marks.MAX_NOTE, "个人想法", empty=True)
    return fields, (parts[0], parts[1], parts[-1])


def preview(key, item, baseline, disk, notes):
    if type(notes) is not bool:
        raise LocationError("想法选项无效")
    token = hashlib.sha256((key + "\0" + item["id"]).encode()).hexdigest()
    local = {"quote": item["quote"], "tags": item.get("tags", [])}
    if notes:
        local["note"] = item["note"].replace("\r\n", "\n").replace("\r", "\n")
    try:
        base, headers = _fields(baseline, token, notes)
        other, actual = _fields(disk, token, notes)
        if headers != actual or base["quote"] != local["quote"]:
            raise ValueError
    except (TypeError, ValueError):
        return {"copy_only": True, "reason": "无法核对共同基线、字段或回链。可以另存本机摘录。"}
    values, conflicts = {}, []
    for field in local.keys() - {"quote"}:
        left, right = local[field], other[field]
        if left != right and left != base[field] and right != base[field]:
            conflicts.append(field)
        else:
            values[field] = right if left == base[field] else left
    return {"copy_only": False, "revision": item["revision"], "base": base, "local": local, "disk": other,
            "values": values, "conflicts": sorted(conflicts), "restore_quote": local["quote"] != other["quote"]}


def apply(directory, state, ident, revision, fields, notes):
    if not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{32}", revision):
        raise LocationError("请重新核对批注修订", 409)
    if type(notes) is not bool or not isinstance(fields, dict) or set(fields) != ({"note", "tags"} if notes else {"tags"}):
        raise LocationError("仅允许合并标签和已选择的个人想法")
    tags = topics.labels(fields["tags"])
    if "note" in fields:
        marks._string(fields["note"], marks.MAX_NOTE, "个人想法", empty=True)
    # A lost reply must not create a second revision or overwrite a later edit.
    operation = json.dumps(["vault165", ident, revision, fields], ensure_ascii=False, sort_keys=True)
    landed = hashlib.sha256(operation.encode()).hexdigest()[:32]
    with marks._store(directory, write=True) as db:
        row = marks._row(db, marks.edition_id(directory.name, state), ident)
        if row["revision"] == landed:
            return landed
        if row["revision"] != revision:
            raise LocationError("批注在核对后已有新修订，请重新对照", 409)
        note = fields.get("note", row["note"])
        if row["note"].replace("\r\n", "\n").replace("\r", "\n") == note:
            note = row["note"]
        if tags == topics.stored(row) and note == row["note"]:
            return revision
        topics.write(db, ident, tags)
        db.execute("UPDATE annotations SET note=?,revision=? WHERE id=?", (note, landed, ident))
        return landed
