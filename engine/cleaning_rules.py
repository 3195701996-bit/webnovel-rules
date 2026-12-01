"""Versioned, ordered plain-text rules shared by books with the same external source UID."""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .app_utils import atomic_write
from .txt_catalog import catalog_change


class ReviewError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_rules(version, rules):
    if type(version) is not int or version != 1:
        raise ReviewError("仅支持版本 1 的正文替换规则")
    if not isinstance(rules, list) or len(rules) > 128:
        raise ReviewError("rules 必须是数组，最多 128 条规则")
    seen = {}
    for i, rule in enumerate(rules, 1):
        prefix = f"第 {i} 条规则"
        if not isinstance(rule, dict) or set(rule) != {"kind", "find", "replace"}:
            raise ReviewError(prefix + "需要 kind、find 和 replace 三个字段")
        kind, find, replace = rule["kind"], rule["find"], rule["replace"]
        if kind not in ("literal", "line", "line_prefix"):
            raise ReviewError(prefix + "的匹配类型无效")
        if not isinstance(find, str) or not find or not isinstance(replace, str):
            raise ReviewError(prefix + "需要非空查找文本和字符串替换值")
        for value in (find, replace):
            if len(value) > 4096 or "\x00" in value:
                raise ReviewError(prefix + "的文本过长或含有空字符")
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ReviewError(prefix + "的文本不是有效 UTF-8") from exc
        if kind != "literal" and ("\n" in find or "\r" in find):
            raise ReviewError(prefix + "的整行匹配条件不能包含换行")
        if kind != "line_prefix" and find == replace:
            raise ReviewError(prefix + "的查找和替换相同，不会改变正文")
        if (kind, find) in seen:
            raise ReviewError(f"{prefix}与第 {seen[kind, find]} 条匹配条件重复或冲突")
        seen[kind, find] = i


@dataclass(frozen=True)
class RuleScope:
    directory: Path
    kind: str
    key: str
    label: str

    @classmethod
    def for_book(cls, directory, state=None):
        directory = Path(directory)
        if state is None:
            try:
                with (directory / "_state.json").open(encoding="utf-8") as stream:
                    state = json.load(stream)
            except FileNotFoundError:
                state = {}
            except (ValueError, OSError) as exc:
                raise ReviewError("书籍来源无法读取，请重新打开详情", 409) from exc
        if not isinstance(state, dict) or not isinstance(state.get("book", {}), dict):
            raise ReviewError("书籍来源记录异常", 409)
        book = state.get("book") or {}
        uid = book.get("source_uid")
        if (isinstance(uid, str) and uid.strip() and uid.strip() != "local"
                and state.get("local_import") is None
                and not str(book.get("book_url") or "").startswith("urn:webnovel:local:")):
            uid = uid.strip()
            name = book.get("source_name")
            label = f"{name}（{uid}）" if name and name != uid else uid
            return cls(directory, "source", uid, "书源 · " + label)
        return cls(directory, "book", directory.name, "仅本书 · " + str(book.get("name") or directory.name))

    @property
    def path(self):
        return self.directory.parent.parent / "novel_cleaning_rules" / (_digest([self.kind, self.key]) + ".json")

    def read(self):
        path = self.path
        if path.is_symlink() or path.parent.is_symlink():
            raise ReviewError("清洗规则存储路径异常", 409)
        try:
            with path.open(encoding="utf-8") as stream:
                record = json.load(stream)
        except FileNotFoundError:
            record = {"version": 1, "generation": 0, "rules": []}
        except (ValueError, OSError) as exc:
            raise ReviewError("清洗规则无法读取，请检查存储", 409) from exc
        try:
            if not isinstance(record, dict) or type(record.get("generation")) is not int or record["generation"] < 0:
                raise ValueError()
            validate_rules(record.get("version"), record.get("rules"))
        except ValueError as exc:
            raise ReviewError("已保存的清洗规则损坏，请检查备份", 409) from exc
        return record

    def describe(self, record):
        return {
            "ok": True, "scope": self.kind, "scope_label": self.label, "version": 1, "rules": record["rules"],
            "revision": _digest([self.kind, self.key, record]),
        }

    def save(self, *, revision, version, rules):
        if not isinstance(revision, str) or not revision:
            raise ReviewError("请提供当前规则 revision、version 和 rules")
        validate_rules(version, rules)
        # Sibling books and independent engine processes must compare and publish under
        # the same lock. Book mutation routes always acquire their own catalog lock first.
        with catalog_change(self.directory.parent):
            record = self.read()
            if self.describe(record)["revision"] != revision:
                raise ReviewError("规则已由其他操作修改，请重新读取后保存", 409)
            if record["rules"] != rules:
                record = {"version": 1, "generation": record["generation"] + 1, "rules": rules}
                atomic_write(self.path, record)
            return self.describe(record)


def apply_rules(text, rules, hits):
    """One forward pass per rule. No regex, recursion or implicit whitespace matching."""
    limit = max(8_000_000, len(text) * 4)
    for i, rule in enumerate(rules):
        find, replace, kind = rule["find"], rule["replace"], rule["kind"]
        if find not in text:
            continue
        if kind == "literal":
            count = text.count(find)
            if len(text) + count * (len(replace) - len(find)) > limit:
                raise ReviewError(f"第 {i + 1} 条规则替换后正文过长")
            if count:
                text = text.replace(find, replace)
        else:
            kept = []
            count = size = 0
            for line in text.splitlines(keepends=True):
                content = line.rstrip("\r\n")
                matched = content == find if kind == "line" else content.startswith(find)
                if matched:
                    count += 1
                    if not replace:
                        continue
                    line = replace + line[len(content):]
                size += len(line)
                if size > limit:
                    raise ReviewError(f"第 {i + 1} 条规则替换后正文过长")
                kept.append(line)
            if count:
                text = "".join(kept)
        hits[i] += count
    return text
