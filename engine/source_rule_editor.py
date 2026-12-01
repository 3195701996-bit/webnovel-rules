"""Preview one Legado rule group on one sample, then explicitly update that group."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import requests

from engine import adapters, opds, source_mgr, source_versions
from engine.fetcher import decode_response_bytes
from engine.rules import RuleEngine, normalize_url, parse_rule_document
from engine.urlsec import DNSResolveUnavailable

# The keys are the ones actually consulted by Crawler's four rule-driven entry points.
STAGES = {
    "search": (
        "搜索",
        "ruleSearch",
        {
            "bookList": "作品列表",
            "name": "书名",
            "bookUrl": "作品链接",
            "author": "作者",
            "intro": "简介",
            "kind": "分类",
            "coverUrl": "封面",
        },
    ),
    "detail": (
        "详情",
        "ruleBookInfo",
        {
            "name": "书名",
            "author": "作者",
            "intro": "简介",
            "coverUrl": "封面",
            "kind": "分类",
            "lastChapter": "最新章节",
            "wordCount": "字数",
            "updateTime": "更新时间",
            "tocUrl": "目录链接",
        },
    ),
    "toc": (
        "目录",
        "ruleToc",
        {
            "chapterList": "章节列表",
            "chapterName": "章节名",
            "chapterUrl": "章节链接",
            "nextTocUrl": "目录下一页",
        },
    ),
    "content": (
        "正文",
        "ruleContent",
        {"content": "正文", "nextContentUrl": "正文下一页"},
    ),
}
SAMPLE_LIMIT = 1024 * 1024
ROW_LIMIT = 64
REQUIRED = {
    "search": ("name", "bookUrl"),
    "detail": ("name",),
    "toc": ("chapterUrl",),
    "content": ("content",),
}
LIST_FIELD = {"search": "bookList", "toc": "chapterList"}


class EditorError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _source(uid):
    if source_mgr._safe_uid(uid) != uid:
        raise EditorError("书源标识无效。")
    entries = source_mgr._source_files_with_uid(uid)
    if not entries:
        raise EditorError("这个书源已移除。", 404)
    if len(entries) != 1:
        raise EditorError("发现多个相同标识的规则文件，请先在书源管理中核对。", 409)
    path, row = entries[0]
    if Path(path).resolve().parent != Path(source_mgr.SOURCES_DIR).resolve():
        raise EditorError("书源文件位置无效。")
    return path, dict(row, uid=uid)


def _stage(source, stage, patch):
    if not isinstance(stage, str) or stage not in STAGES or not isinstance(patch, dict):
        raise EditorError("请选择试跑阶段并填写该阶段的规则。")
    _, group, fields = STAGES[stage]
    original = source.get(group) or {}
    if not isinstance(original, dict):
        raise EditorError("此规则组使用了无法编辑的数据格式。", 422)
    rules = original.copy()
    for key, value in patch.items():
        if key not in fields or not isinstance(value, str) or len(value) > 16384:
            raise EditorError("该阶段包含无法识别的字段或过长的规则。")
        if value:
            rules[key] = value
        else:
            rules.pop(key, None)
    return group, fields, rules


def describe(source):
    result = []
    for stage, (label, _, _) in STAGES.items():
        _, fields, rules = _stage(source, stage, {})
        result.append(
            {
                "id": stage,
                "label": label,
                "fields": [
                    {"key": key, "label": name, "rule": rules.get(key, "")}
                    for key, name in fields.items()
                ],
            }
        )
    return {
        "uid": source["uid"],
        "name": source.get("bookSourceName") or source["uid"],
        "base_url": source.get("bookSourceUrl") or "",
        "revision": source_versions.digest(source_versions.rules(source)),
        "adapter": adapters.has_dedicated_adapter(source),
        "stages": result,
    }


def load(uid):
    return describe(_source(uid)[1])


def save(uid, payload):
    with source_mgr._WRITE_LOCK:
        path, source = _source(uid)
        current = describe(source)
        if payload.get("revision") != current["revision"]:
            raise EditorError("书源已在其他窗口修改，请核对最新规则后再保存。", 409)
        if current["adapter"]:
            raise EditorError("此书源使用内置适配器，采集规则随应用更新。", 422)
        group, _, rules = _stage(source, payload.get("stage"), payload.get("rules"))
        if rules == (source.get(group) or {}):
            return current
        source_versions.write(path, uid, source, {**source, group: rules})
        return load(uid)


def _sample(url, pasted):
    if not isinstance(url, str) or len(url) > 4096 or not url.strip():
        raise EditorError("请填写样本页面的完整地址。")
    url = url.strip()
    try:
        parts = urlsplit(url)
        port = parts.port
        valid = (
            parts.scheme in ("http", "https")
            and parts.hostname
            and not (
                parts.username is not None
                or parts.password is not None
                or port == 0
                or re.search(r"[\s\\]", url)
            )
        )
    except ValueError:
        valid = False
    if not valid:
        raise EditorError("样本地址应为有效的 HTTP 或 HTTPS 页面。")
    if pasted is not None:
        if not isinstance(pasted, str) or not pasted.strip():
            raise EditorError("粘贴的样本为空。")
        try:
            size = len(pasted.encode("utf-8"))
        except UnicodeEncodeError:
            raise EditorError("样本含有无效的 Unicode 字符。") from None
        if size > SAMPLE_LIMIT:
            raise EditorError("样本超过 1 MiB，请截取与规则有关的部分。", 413)
        return url, pasted
    if not opds.address("", url):
        raise EditorError("在线试跑需要公开的 HTTP 或 HTTPS 地址，也可粘贴响应。")
    try:
        with opds.resource(url, SAMPLE_LIMIT, 15, include_charset=True) as (
            final,
            mime,
            body,
        ):
            media = mime.partition(";")[0].strip().lower()
            if not (
                media.startswith("text/")
                or media in ("application/json", "application/xml")
                or media.endswith(("+json", "+xml"))
                or not media
            ):
                raise EditorError(
                    "样本不是文本页面，请选择 HTML、XML 或 JSON 响应。", 422
                )
            return final, decode_response_bytes(body.read(), mime)
    except EditorError:
        raise
    except opds.CatalogUnavailable as exc:
        message = str(exc)
        if "非公网" in message:
            raise EditorError(
                "域名解析到了非公网地址。请核对网络的 DNS 规则，或粘贴页面响应。", 502
            ) from None
        code = re.search(r"HTTP ([0-9]{3})", message)
        if code:
            raise EditorError(
                f"样本站点返回 HTTP {code[1]}，可核对地址或粘贴响应。", 502
            ) from None
        raise EditorError("样本站点读取失败或超时，可重新试跑。", 502) from None
    except DNSResolveUnavailable:
        raise EditorError("无法解析样本域名，请检查 DNS 后重新试跑。", 502) from None
    except (requests.RequestException, OSError, ValueError) as exc:
        raise EditorError(
            "样本读取失败，请核对地址和网络，或直接粘贴页面响应。", 502
        ) from exc


def _snippet(node):
    if hasattr(node, "text_content"):
        value = node.text_content()
    elif isinstance(node, (dict, list)):
        value = json.dumps(node, ensure_ascii=False)
    else:
        value = str(node)
    return value[:480].strip()


def preview(uid, payload):
    _, source = _source(uid)
    stage = payload.get("stage")
    group, fields, rules = _stage(source, stage, payload.get("rules"))
    for key, label in fields.items():
        if rules.get(key) is not None and not isinstance(rules[key], str):
            raise EditorError(f"「{label}」需要一条文本规则，请先修改该字段。", 422)
    url, text = _sample(payload.get("url"), payload.get("sample"))
    engine = RuleEngine({**source, group: rules})
    document = text if stage == "search" else parse_rule_document(text)
    list_field = LIST_FIELD.get(stage)
    list_issues = []
    nodes = (
        engine.get_elements(
            rules.get(list_field, ""), document, diagnose=list_issues.append
        )
        if list_field
        else [document]
    )
    inspected = nodes[:ROW_LIMIT]
    valid_rows = set(range(len(inspected)))
    steps = []
    for key, label in fields.items():
        rule = rules.get(key, "")
        if not rule and stage == "toc":
            rule = {"chapterName": "text", "chapterUrl": "href"}.get(key, "")
        if not rule and key != list_field and key not in REQUIRED[stage]:
            continue
        issues = list_issues if key == list_field else []
        if key == list_field:
            values = [_snippet(node) for node in inspected[:4]]
            count = len(nodes)
        else:
            page_field = key in ("nextTocUrl", "nextContentUrl")
            inputs = [document] if page_field else inspected
            matches = []
            results = [
                engine.get_string(
                    rule,
                    node,
                    base_url=url,
                    join_matches=key == "content",
                    on_match=matches.append,
                    diagnose=issues.append,
                )
                for node in inputs
            ]
            if key in REQUIRED[stage]:
                valid_rows.intersection_update(
                    i for i, value in enumerate(results) if value
                )
            base = (
                source.get("bookSourceUrl", "").rstrip("/")
                if stage == "search"
                else url
            )
            if key in (
                "bookUrl",
                "chapterUrl",
                "tocUrl",
                "nextContentUrl",
                "nextTocUrl",
            ):
                results = [normalize_url(v, base) if v else "" for v in results]
            hits = [value for value in results if value]
            values = [value[:480] for value in hits[:4]]
            count = sum(matches) if not list_field or page_field else len(hits)
        error = ""
        if not rule:
            error = "尚未填写此字段的规则。"
        elif issues and not count:
            error = issues[0]
        elif count and not values:
            error = "已命中节点，但提取或清洗后没有可用文本。"
        elif not count:
            error = (
                "本引擎无法执行此脚本规则。"
                if re.search(r"(?i)@(?:web)?js:|<js>", rule)
                else "此规则在样本中没有命中。"
            )
        steps.append(
            {
                "field": key,
                "label": label,
                "count": count,
                "values": values,
                "error": error,
            }
        )
    return {
        "stage": stage,
        "ok": bool(valid_rows),
        "steps": steps,
        "sample_url": url,
        "inspected": len(inspected),
        "matched_rows": len(valid_rows),
    }
