# -*- coding: utf-8 -*-
"""R78 回归：客户端**写请求 body** 的键 ↔ 服务端**真正读**的键（工具守卫）。

`tools/check_request_contract.py` 补的是一个**一直没人守的方向**：
此前所有核对都是"服务端发的键，客户端会不会读到"（响应方向）。反方向同样会静默坏，
而且坏起来更隐蔽 —— 用户点了按钮，什么都没发生，两边都不报错：

  · 客户端发 `{"latest": true}`、服务端读 `dir`/`files` → 弹窗承诺"恢复**最近一次**清理
    的源文件"，实际 `batch=None` 落到"遍历所有批次"，把用户**故意删掉**的源也带回来
    并解除墓碑（本文件写下的当天就是靠这个工具抓到的，见 `test_removed_restore_latest.py`）；
  · 这类漂移不会抛异常：服务端安静地用默认值，界面安静地显示"成功"。

守卫分三层：
  1. **真源跑绿**：工具对真实代码必须 0 问题、0 未解析（未解析=覆盖面漏洞，同样算失败）；
  2. **单元级**：四种 body 写法（内联链 / 转义 JSON 字面量 / 局部变量 / 形参+解构形参）
     都必须能抽出键 —— 抽不出来就会"看起来在核对，其实一个键都没核对"；
  3. **检测力**：用合成数据验证"客户端发 index、服务端读 idx"这类漂移**真的会被报出来**。
"""
import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import check_request_contract as T  # noqa: E402


def test_url_field_resolves_only_an_unambiguous_immutable_literal():
    field = 'private val route = "/api/manga/favorites/${source}/${edition}/auto-download"\n'
    def resolve(source):
        return T._client_path("route", source, len(source))
    assert resolve(field) == "/api/manga/favorites/*/*/auto-download"
    assert resolve(field.replace("val ", "var ")) == "route"
    assert resolve(field + 'fun submit(route: String) {') == "route"
    assert resolve(field + 'val route = "/api/tasks"') == "route"


def _run_checker(root):
    return subprocess.run([sys.executable, "-B", "tools/check_request_contract.py"],
                          cwd=root, capture_output=True, text=True, timeout=600,
                          env={**os.environ, "WR_TEST": "1", "WR_DISABLE_BACKGROUND": "1"})


def test_tool_is_green_on_real_sources():
    r = _run_checker(ROOT)
    tail = "\n".join(r.stdout.strip().split("\n")[-8:])
    assert r.returncode == 0, f"发现请求键漂移：\n{tail}\n\n{r.stderr[-800:]}"
    assert "发现问题 0 个" in r.stdout, tail
    assert "未解析 body 0 个" in r.stdout, (
        "有 body 解析不了 → 覆盖面的漏洞（宁可逼着补解析，也不许悄悄跳过）：\n" + tail)


# ── 单元级：四种 body 写法都要抽得出来 ────────────────────────────────

def _kt(text):
    """把一段 Kotlin 当"某文件正文"，按调用点方式解析 body 键。"""
    src = T.strip_comments(text)
    m = __import__("re").search(r"\.httpPost\(", src)
    args = T.call_args(src, m.end() - 1)
    body = args[2] if len(args) > 2 else None      # 没有第三个实参 = 没有 body
    return T._keys_from_expr(body, [src], same_file=src, before=m.start())


def test_inline_chain_multiline():
    assert _kt('x.httpPost(p, "/api/x", JSONObject().put("a", 1)\n'
               '    .put("b", 2).toString())') == ({"a", "b"}, True)


def test_same_object_helper_includes_input_and_conditional_connection_keys():
    code = '''fun ui() {
        fun scoped(body: JSONObject): JSONObject {
            connection?.let {
                body.put("connection", it).put("revision", revision)
            }
            return body
        }
        val args = JSONObject().put("url", url).put("query", query)
        x.httpPost(p, "/api/x", scoped(args).toString())
    }'''
    assert _kt(code) == ({"url", "query", "connection", "revision"}, True)
    # A misspelled helper key must remain visible to the contract comparison.
    keys, ok = _kt(code.replace('"revision"', '"revison"'))
    assert ok and 'revison' in keys and 'revision' not in keys


@pytest.mark.parametrize('body', [
    'return JSONObject().put("other", 1)',
    'body.remove("url"); return body',
    'val alias = body; alias.put("hidden", 1); return body',
    'mutate(body); return body',
    'if (condition) return body; return body',
])
def test_unknown_object_helper_mutations_or_returns_remain_unresolved(body):
    code = ('fun scoped(body: JSONObject): JSONObject {\n' + body + '\n}\n'
            'x.httpPost(p, "/api/x", scoped(JSONObject().put("url", url)).toString())')
    assert not _kt(code)[1]


def test_shadowed_object_helper_is_not_resolved_as_an_unrelated_function():
    code = '''fun scoped(body: JSONObject): JSONObject { return body }
    fun submit(scoped: (JSONObject) -> JSONObject) {
        x.httpPost(p, "/api/x", scoped(JSONObject().put("url", url)).toString())
    }'''
    assert not _kt(code)[1]


def test_nullable_block_put_is_traced_before_serializing_the_same_object():
    code = '''fun submit() {
    val payload = JSONObject().put("name", name).put("auth", auth)
    previous?.let {
        payload.put("id", it.id).put("revision", it.revision)
    }
    x.httpPost(p, "/api/x", payload.toString())
    }'''
    assert _kt(code) == ({"name", "auth", "id", "revision"}, True)


def test_delegated_request_keys_use_the_selected_module_scope():
    functions = ast.parse('''
def handler():
    raw = request.get_json(silent=True)
    return _client(raw)
def _client(raw):
    return raw.get("connection"), raw.get("revision")
def unrelated(raw):
    return raw.get("secret_from_another_module")
''').body
    handler, own, unrelated = functions
    assert T._handler_keys(handler, {}, "POST", scope={"_client": own}) == {"connection", "revision"}
    assert T._handler_keys(handler, {}, "POST", scope={"unrelated": unrelated}) == set()


def test_engine_delegate_reads_inline_request_json_in_its_real_argument_slot():
    tree = ast.parse('''
from engine import opds_connections
def handler():
    return opds_connections.save(data_dir, request.get_json(silent=True))
''')
    assert T._handler_keys(tree.body[1], {}, "POST", module_imports=[tree.body[0]]) == {
        "id", "revision", "name", "url", "auth", "username", "secret"}


def test_escaped_json_literal():
    assert _kt('x.httpPost(p, "/api/x", "{\\"dry_run\\":false}")') == ({"dry_run"}, True)


def test_local_val_chain_uses_nearest_declaration():
    """同名变量出现两次时必须取**调用点之前最近**的那次（否则核对的键是别人的）。"""
    code = ('val body = JSONObject().put("first", 1).toString()\n'
            'x.httpPost(p, "/api/x", body)\n'
            'val body = JSONObject().put("second", 2).toString()\n'
            'x.httpPost(p, "/api/y", body)\n')
    src = T.strip_comments(code)
    first = src.index("/api/x")
    second = src.index("/api/y")
    k1, _ = T._keys_from_expr("body", [src], same_file=src, before=first)
    k2, _ = T._keys_from_expr("body", [src], same_file=src, before=second)
    assert k1 == {"first"} and k2 == {"second"}, (k1, k2)


def test_function_param_resolved_from_call_site():
    code = ('suspend fun doClear(body: JSONObject) {\n'
            '    x.httpPost(p, "/api/x", body.toString())\n'
            '}\n'
            'fun ui() { scope.launch { doClear(JSONObject().put("scope", "regen")) } }\n')
    assert _kt(code) == ({"scope"}, True)


def test_destructured_lambda_param_resolved_from_pair():
    """`confirm?.let { (text, body) -> … }` 的键在 `confirm = … to …` 的赋值处。"""
    code = ('var confirm by remember { mutableStateOf<Pair<String, JSONObject>?>(null) }\n'
            'suspend fun doClear(body: JSONObject) {\n'
            '    x.httpPost(p, "/api/x", body.toString())\n'
            '}\n'
            'fun ui() {\n'
            '    confirm = "清理缓存？" +\n'
            '        "已下载内容不受影响。" to\n'
            '        JSONObject().put("scope", "regen")\n'
            '    confirm?.let { (text, body) -> scope.launch { doClear(body) } }\n'
            '}\n')
    assert _kt(code) == ({"scope"}, True)


def test_empty_and_missing_body_are_not_unresolved():
    assert _kt('x.httpPost(p, "/api/x")') == (set(), True)
    assert _kt('x.httpPost(p, "/api/x", "")') == (set(), True)


# ── 检测力：漂移必须被报出来 ──────────────────────────────────────────

def test_compare_flags_client_key_server_never_reads():
    routes = {"/api/x": ({"idx", "name"}, "/api/x")}
    calls = [("A.kt", 1, "httpPost", "/api/x", '"/api/x"', {"index"}, True, "")]
    problems, unresolved, _ = T.compare(routes, calls, optional={})
    assert problems and "index" in problems[0], problems
    assert not unresolved


def test_compare_flags_server_key_client_never_sends():
    routes = {"/api/x": ({"idx"}, "/api/x")}
    calls = [("A.kt", 1, "httpPost", "/api/x", '"/api/x"', {"name"}, True, "")]
    problems, _, _ = T.compare(routes, calls, optional={})
    kinds = " ".join(problems)
    assert "name" in kinds and "idx" in kinds, problems  # 两个方向都要报


def test_compare_accepts_registered_server_only_key():
    routes = {"/api/x": ({"idx", "uids"}, "/api/x")}
    calls = [("A.kt", 1, "httpPost", "/api/x", '"/api/x"', {"idx"}, True, "")]
    problems, _, _ = T.compare(routes, calls, optional={"/api/x uids": "网页端专用"})
    assert not problems, problems


def test_compare_rejects_stale_registration():
    """登记表里留着已不存在的路径/键 → 必须报（否则登记表会烂在手里）。"""
    routes = {"/api/x": ({"idx"}, "/api/x")}
    calls = [("A.kt", 1, "httpPost", "/api/x", '"/api/x"', {"idx"}, True, "")]
    problems, _, _ = T.compare(routes, calls, optional={"/api/gone key": "旧条目"})
    assert any("登记表过期" in p for p in problems), problems


def test_unresolved_body_counts_as_failure():
    """解析不了 body 也算失败：否则"看不懂就跳过"会把覆盖面悄悄缩小。"""
    calls = [("A.kt", 1, "httpPost", "/api/x", '"/api/x"', set(), False, "weirdBody()")]
    _problems, unresolved, _ = T.compare({"/api/x": (set(), "/api/x")}, calls, optional={})
    assert len(unresolved) == 1, unresolved


def test_empty_body_trigger_endpoint_is_explicitly_accounted():
    """无 body 的收藏更新触发接口是有意协议，不应被误报成解析漏洞。"""
    calls = [("A.kt", 1, "httpPost", "/api/manga/favorites/check-updates",
              '"/api/manga/favorites/check-updates"', set(), False, "")]
    problems, unresolved, _ = T.compare(
        {"/api/manga/favorites/check-updates": (set(), "/api/manga/favorites/check-updates")},
        calls, optional={})
    assert not problems and not unresolved, (problems, unresolved)


# ── 服务端侧：转发（处理函数把 body 交给下层函数）也要跟进去 ──────────────

def test_server_keys_follow_delegation_into_other_module():
    routes = T.server_routes()
    keys = routes["/api/storage/clear"][0]
    # 键在 server/storage.py::clear(target) 里读，不在路由处理函数里
    assert {"scope", "source", "comic_id"} <= keys, keys


def test_server_keys_cover_tasks_and_progress():
    routes = T.server_routes()
    assert {"book_url", "source_uid"} <= routes["/api/tasks"][0]
    assert {"idx", "pct", "name"} <= routes["/api/books/*/progress"][0]


def test_volume_export_preview_and_save_contracts_in_real_sources():
    novel = "/api/books/*/volume-export"
    preview = novel + "/preview"
    manga = "/api/manga/*/*/volume-export"
    choices = {"catalog", "volumes", "formats", "clean", "omit_promotions", "vertical", "keep_missing"}
    routes = T.server_routes()
    assert routes[preview][0] == choices
    assert routes[novel][0] == choices | {"revision"}
    assert routes[manga][0] == {"volumes", "formats", "revision"}
    calls = [call for call in T.client_calls() if call[3] == preview]
    assert len(calls) == 1
    assert T.compare({preview: routes[preview]}, calls, optional={}) == ([], [], {preview: choices})


def test_offline_reserve_settings_and_reader_send_their_own_keys():
    base = "/api/manga/*/*/offline-reserve"
    expected = {base: {"enabled"}, base + "/advance": {"chapter_id", "next_ids", "title", "cover"}}
    routes = T.server_routes()
    assert {path: routes[path][0] for path in expected} == expected
    calls = [call for call in T.client_calls() if call[0] == "MangaOfflineReserve.kt"]
    assert len(calls) == 2 and all(call[6] for call in calls)
    assert {call[3]: call[5] for call in calls} == expected


def test_release_preferences_match_the_keys_read_by_the_validator():
    path = "/api/manga/mangadex/*/release-preference"
    keys = {"language", "group_id", "allow_fallback"}
    assert T.server_routes()[path][0] == keys
    calls = [call for call in T.client_calls() if call[3] == path]
    assert len(calls) == 1 and calls[0][6] and calls[0][5] == keys


def test_reading_priority_daily_plan_and_alias_search_contracts_in_real_sources():
    expected = {
        "/api/manga/*/*/download/reading-priority": ("MangaScreens.kt", {"chapter_id", "next_id", "reader_position"}),
        "/api/books/*/daily-plan": ("NovelDailyPlanDialog.kt", {"action", "day", "revision", "target_chars"}),
        "/api/books/*/text-search": ("NovelLocationsDialog.kt", {"q", "cursor", "han", "aliases"}),
    }
    routes = {p: r for p, r in T.server_routes().items() if p in expected}
    calls = [c for c in T.client_calls() if c[3] in expected]
    keys_by_path = {path: keys for path, (_, keys) in expected.items()}

    assert {path: keys for path, (keys, _) in routes.items()} == keys_by_path
    assert {c[3] for c in calls} == expected.keys()
    for filename, _, method, path, _, keys, resolved, _ in calls:
        assert (filename, keys) == expected[path]
        assert method == "httpPost" and resolved
    assert T.compare(routes, calls, optional={}) == ([], [], keys_by_path)


def test_typed_builder_checks_conditional_wire_key_and_ignores_nested_keys():
    src = 'fun post(hint: Priority) { x.httpPost(p, "/api/x", hint.json()) }'
    model = ('class Priority {\n'
             '    fun json(): String = JSONObject().put("chapter", JSONObject().put("id", 1))\n'
             '        .apply { if (next != null) put("nexxt", next) }.toString()\n'
             '    fun unrelated() = JSONObject().put("next", 1)\n'
             '}\n')
    files = [src, model, model.replace("class Priority", "class Other").replace("nexxt", "next")]
    def resolve(sources):
        return T._keys_from_expr("hint.json()", sources, same_file=src, before=src.index(".httpPost"))

    keys, resolved = resolve(files)
    assert resolved and keys == {"chapter", "nexxt"}
    calls = [("A.kt", 1, "httpPost", "/api/x", '"/api/x"', keys, resolved, "hint.json()")]
    problems, unresolved, _ = T.compare({"/api/x": ({"chapter", "next"}, "/api/x")}, calls, optional={})
    assert not unresolved
    assert any("服务端不读" in p and "nexxt" in p for p in problems)
    assert any("读 next，" in p for p in problems)
    assert resolve([src, model.replace('"nexxt"', 'computedKey')]) == (set(), False)
    assert resolve([src, model, model]) == (set(), False)


def test_txt_chapter_posts_match_each_flask_handler_in_real_sources():
    prefix = "/api/books/*/txt-chapters/"
    expected = {prefix + "preview": {"rule"}, prefix + "apply": {"rule", "revision"}}
    routes = {path: route for path, route in T.server_routes().items() if path.startswith(prefix)}
    calls = [call for call in T.client_calls() if call[3].startswith(prefix)]

    assert {path: keys for path, (keys, _) in routes.items()} == expected
    assert {path for _, _, _, path, *_ in calls} == expected.keys()
    for _, _, method, path, _, keys, resolved, _ in calls:
        assert method == "httpPost" and resolved and keys == expected[path], (path, keys)
    problems, unresolved, sent = T.compare(routes, calls, optional={})
    assert (problems, unresolved, sent) == ([], [], expected)


def test_swapped_txt_chapter_requests_flag_revision_on_both_routes():
    preview = "/api/books/*/txt-chapters/preview"
    apply = "/api/books/*/txt-chapters/apply"
    routes = T.server_routes()
    swapped = [
        (file, line, method, apply if path == preview else preview, raw, keys, resolved, body)
        for file, line, method, path, raw, keys, resolved, body in T.client_calls()
        if path in (preview, apply)
    ]
    problems, unresolved, _ = T.compare({p: routes[p] for p in (preview, apply)}, swapped, optional={})
    assert not unresolved
    assert any(preview in p and "服务端不读" in p and "revision" in p for p in problems)
    assert any(routes[apply][1] in p and "读 revision" in p for p in problems)


def test_shared_suffix_resolves_only_unique_literal_constant():
    expr = "mangaPath(source, comic, PRIORITY_SUFFIX)"
    const = 'internal const val PRIORITY_SUFFIX = "/download/reading-priority"'
    path = "/api/manga/*/*/download/reading-priority"
    assert T._client_path(expr, files=[const]) == path
    assert T._client_path(expr, files=[const, "fun send(PRIORITY_SUFFIX: String) {}"]) == expr
    assert T._client_path(expr, files=[const, const]) == expr
    assert T._client_path(expr, files=[const.replace('"/download/reading-priority"', 'chooseRoute()')]) == expr


def test_bounded_request_body_keeps_nested_edition_keys_out_of_batch_contract():
    routes = T.server_routes()
    prefix = "/api/content-advisories/"
    assert routes[prefix + "preferences"][0] == {"topics", "previous"}
    assert routes[prefix + "personal"][0] == {"kind", "source", "id", "topics", "previous"}
    assert routes[prefix + "evaluate"][0] == {"works"}


def test_daily_schedule_contracts_in_production_sources():
    base = "/api/books/*"
    schedule = base + "/daily-plan/schedule"
    location = base + "/locations/resolve"
    expected = {
        schedule: {"action", "day", "revision", "page", "number", "start_on"},
        location: {"anchor", "read"},
    }
    calls = [c for c in T.client_calls() if c[0] == "NovelDailySchedule.kt"]
    assert len(calls) == 2
    assert {c[3]: c[5] for c in calls if c[2] == "httpPost" and c[6]} == expected
    routes = T.server_routes()
    assert routes[schedule][0] == expected[schedule]
    assert routes[location][0] == expected[location] | {"cursor"}
    assert routes[base + "/daily-plan"][0] == {"action", "day", "revision", "target_chars"}


def test_forwarded_object_counts_only_its_own_wire_keys_before_serialization():
    code = ('fun send(command: JSONObject) {\n'
            '    command.put("day", JSONObject().put("nested", 1))\n'
            '        .put("revision", rev)\n'
            '    x.httpPost(p, "/api/x", command.toString())\n'
            '    command.put("too_late", 1)\n}\n'
            'fun mark() = send(JSONObject().put("number", n))\n'
            'fun rewind() = send(JSONObject().put("start_on", day))\n'
            'fun unrelated(command: JSONObject) { command.put("other", 1) }\n')
    assert _kt(code) == ({"day", "revision", "number", "start_on"}, True)
    for changed in (code.replace('"revision"', 'dynamicKey'),
                    code.replace('"number"', 'dynamicKey'),
                    code.replace('command.put("day"', 'alias(command)\n    command.put("day"')):
        assert _kt(changed) == (set(), False)


_CLIENT = Path(T.CLIENT_DIR).relative_to(ROOT)
_SCHEDULE_KT = _CLIENT / "NovelDailySchedule.kt"


@pytest.mark.parametrize(("file", "original", "replacement", "diagnostics"), [
    (_CLIENT / "MangaSourceMigration.kt", '.put("selected", selected)', '.put("checked", selected)',
     ("source-migration/apply 发了服务端不读的键 ['checked']", "source-migration/apply 读 selected，")),
    ("server/manga_source_migration.py", 'body.get("cursor")', 'body.get("bookmark")',
     ("source-migration/apply 发了服务端不读的键 ['cursor']", "source-migration/apply 读 bookmark，")),
    (_CLIENT / "ReadingPosition.kt", '"/api/reading-position/preview"', '"/api/reading-position/history"',
     ("reading-position/history 发了服务端不读的键 ['previous']",)),
    ("server/reading_position.py", 'old = work_of(body.get("previous"))', 'old = work_of(body.get("old_copy"))',
     ("服务端不读的键 ['previous']", "reading-position/apply 读 old_copy，")),
    (_CLIENT / "WorkRetention.kt", '"/api/storage/retention/apply"', '"/api/storage/retention/preview"',
     ("retention/preview 发了服务端不读的键 ['chapter_ids', 'revision']",)),
    (_SCHEDULE_KT, '.put("page", snapshot.page)', '.put("paging", snapshot.page)',
     ("服务端不读的键 ['paging']", "读 page，")),
    (_SCHEDULE_KT, '.put("revision", snapshot.revision)', '',
     ("daily-plan/schedule 读 revision，",)),
    (_SCHEDULE_KT, 'command.put("day", day)', 'command.put(day, day)',
     ("未解析 body 1 个", "command.toString()")),
    (_SCHEDULE_KT, '"$book/locations/resolve"', '"$book/locations/typo"',
     ("/api/books/*/locations/typo 不在服务端路由表里",)),
    (_SCHEDULE_KT, '"$book/daily-plan/schedule"', '"$book/daily-plan"',
     ("daily-plan 发了服务端不读的键 ['number', 'page', 'start_on']",)),
    (_CLIENT / "NovelDailyScheduleDialog.kt", 'DailyScheduleApi(gateway, ep.port, bookPath(bookKey), day)',
     'DailyScheduleApi(gateway, ep.port, bookKey, day)', ("不在服务端路由表里",)),
    ("engine/novel_daily_schedule.py", 'params["page"]', 'params["paging"]',
     ("服务端不读的键 ['page']", "daily-plan/schedule 读 paging，")),
    (_SCHEDULE_KT, 'path, command.toString()', 'path, JSONObject().toString()',
     ("daily-plan/schedule 读 action，", "daily-plan/schedule 读 day，")),
    ("server/novel_api.py", 'params.get("day") if command is not None', 'params.get("write_day") if command is not None',
     ("daily-plan/schedule 发了服务端不读的键 ['day']", "daily-plan/schedule 读 write_day，")),
    ("server/novel_api.py", 'defaults={"calendar": True}', 'defaults={"calendar": False}',
     ("daily-plan/schedule 发了服务端不读的键 ['number', 'page', 'start_on']",
      "daily-plan/schedule 读 target_chars，")),
], ids=["migration-client-rename", "migration-delegated-read", "position-preview-sent-to-history", "position-delegated-read", "retention-apply-sent-to-preview", "typo-in-chain", "missing-revision", "dynamic-key", "wrong-location",
        "wrong-existing-route", "one-unproven-constructor-argument", "engine-read", "empty-object", "get-only-day", "wrong-flask-default"])
def test_cli_rejects_one_real_source_mutation(tmp_path, file, original, replacement, diagnostics):
    # Mutate a private copy. The CLI scans the same production inputs as CI.
    root = Path(ROOT)
    (tmp_path / "tools").mkdir()
    shutil.copy(root / "tools/check_request_contract.py", tmp_path / "tools")
    for directory in (Path("server"), Path("engine"), _CLIENT):
        shutil.copytree(root / directory, tmp_path / directory, ignore=shutil.ignore_patterns("__pycache__"))
    target = tmp_path / file
    source = target.read_text(encoding="utf-8")
    assert source.count(original) == 1
    target.write_text(source.replace(original, replacement), encoding="utf-8")
    result = _run_checker(tmp_path)
    assert result.returncode == 1, (result.stdout, result.stderr)
    for diagnostic in diagnostics:
        assert diagnostic in result.stdout, result.stdout

def test_tuple_factory_distinguishes_request_object_from_version_metadata_and_later_response():
    module = ast.parse("""
def payload():
    row = request.get_json(silent=True)
    return row, identity(row.get('work'))
def page(data):
    return data.get('offset')
def caller():
    data = response()
    title = data.get('title')
    data, identity = payload()
    caption = identity.get('key')
    offset = page(data)
    data = fetch(offset)
    return data.get('items')
""")
    functions = {f.name: f for f in module.body}
    assert T._tuple_request_keys(functions["caller"], functions) == {"work", "offset"}


def test_response_rebinding_keeps_only_request_reads_and_retained_aliases():
    tree = ast.parse("""
def route():
    data = request.get_json() or {}
    ok, data = True, data
    original = data
    src = data.get("source_uid")
    ok, data = fetch(src, data["book_url"])
    return data.get("chapters"), data["name"], original.get("edition")
""").body[0]
    assert T._handler_keys(tree, {}, "POST") == {"source_uid", "book_url", "edition"}
    assert T.server_routes()["/api/search-toc"][0] == {"source_uid", "book_url"}


def test_mind_map_request_verifies_selection_in_both_directions():
    path = "/api/books/*/mind-map"
    required = {"edition", "chapters", "topics"}
    route = T.server_routes()[path]
    calls = [call for call in T.client_calls() if call[3] == path]
    assert route[0] == required
    assert len(calls) == 1
    call = calls[0]
    assert call[5:7] == (required, True)
    for key in required:
        changed = (*call[:5], required - {key}, *call[6:])
        problems, unresolved, _ = T.compare({path: route}, [changed], optional={})
        assert not unresolved and any(key in problem for problem in problems)


def test_attachment_must_check_the_input_it_returns():
    model = """class F(private val original: String) {
      fun body(): String {
          val doc = JSONObject(original)
          doc.get("edition")
          return original
      }
    }"""
    caller = "fun upload(file: F) = file.body()"
    for body, expected in [(model, ({"edition"}, True)),
                           (model.replace("return original", "return other"), (set(), False)),
                           (model.replace('doc.get("edition")', 'other.get("edition")'), (set(), False))]:
        assert T._typed_builder_keys([body, caller], caller, len(caller), "file", "body") == expected
