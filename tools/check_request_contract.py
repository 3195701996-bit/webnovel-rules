"""客户端**写请求 body** 的键 ↔ 服务端**真正读**的键（静态核对，不需要起服务）。

为什么需要：`tools/check_client_server_contract.py` 守的是**响应方向**（服务端发的键，
客户端会不会读到）。反方向一直没有工具，而它同样会静默坏：

  · 客户端 POST `{"index": N}` 而服务端读 `body.get("idx")` → 用户输入被**悄悄丢掉**，
    功能表现为"点了没反应/进度不保存"，两边都不报错；
  · 服务端读 `{"source_uid":"..."}` 而客户端发 `{"source":"..."}` → 建任务失败或建错源；
  · 客户端多发一个服务端根本不读的键 → 维护者以为改这个键有用。

做法（纯静态、可回归、无需夹具）：
  1. 扫 `server/*.py`，按 `@bp.route(...)` 分组，抽出该处理函数从 request JSON 里读的键
     （`x = request.get_json(...)` 之后的 `x.get("k")` / `x["k"]`，以及内联
     `request.get_json(...).get("k")`）；
  2. 扫 `android/.../mobile/*.kt`，抽出每个 `gateway.httpPost/httpDelete/httpPut` 调用点的
     **规范化路径**与 **body 的键**；body 支持四种形态：内联 `JSONObject()` 链、
     转义 JSON 字面量（`"{\"dry_run\":false}"`）、本文件的 `val body = ...` 变量、
     `EngineData.<fn>()` 助手（进 `EngineData.kt` 解析）；
  3. 双向核对：
     · 客户端发了、服务端不读 → **问题**（用户输入被静默丢弃）；
     · 服务端读了、客户端从不发 → 必须在 `REQUEST_OPTIONAL` 登记**且写明理由**，
       否则 **问题**（否则工具会退化成橡皮图章）；
  4. 解析不了的 body（新写法）**计为未解析并判失败** —— 宁可逼着补解析，
     也不许"看不懂就跳过"把覆盖面悄悄缩小。

用法：
  PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python tools/check_request_contract.py
"""
import ast
import os
import re
import sys
from copy import deepcopy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIENT_DIR = os.path.join(ROOT, "android", "app", "src", "main", "java",
                          "com", "webnovel", "mobile")
SERVER_DIR = os.path.join(ROOT, "server")

# ── 服务端"读了但客户端按设计不发"的键：每条必须写明**为什么**────────────────
# 键格式： "<规范化路径> <键>"；"*" 表示该段是变量
REQUEST_OPTIONAL = {
    "/api/opds/stream connection": "私人 OPDS 不支持远端逐页；服务端读取此键只为拒绝该请求，客户端仅取回完整文件",
    "/api/opds/stream revision": "与 connection 一起校验后拒绝私人逐页请求；客户端不向此接口发送私人连接",
    "/api/audiobooks/*/progress writer": "Web 播放器可标识离页并发保存会话，Android 仅使用 revision",
    "/api/audiobooks/*/progress sequence": "Web 与 writer 成对使用以核对同会话写入顺序",
    "/api/manga/*/*/chapters/delete identity_mode": "可选删除身份模式：旧目录入口省略以保留名称兼容映射；"
        "独立本地缓存管理入口显式传disk，不应更改旧入口默认值",
    "/api/tasks source": "服务端兼容别名：老网页端发 source，客户端统一发 source_uid（服务端先读 source_uid）",
    "/api/tasks url": "服务端兼容别名：老网页端发 url，客户端发 book_url",
    "/api/sources/bulk-enabled uids": "网页端按 uid 列表批量操作；安卓端只用 enabled+filter（按筛选条件批量）",
    "/api/sources/verify uids": "网页端按 uid 列表验证；安卓端用 limit+skip_* 走队列",
    "/api/sources/verify include_disabled": "网页端可含已停用源；安卓端只验证启用源",
    "/api/sources/verify keyword": "网页端按关键词筛源；安卓端不筛",
    "/api/sources/verify offset": "网页端分页偏移；安卓端只发 limit",
    "/api/net/proxy timeout": "网页端可指定探测超时；安卓端用服务端默认",
    "/api/storage/clear comic_id": "网页端清**单个作品**的漫画临时缓存（source+comic_id）；"
                                   "安卓端那个按钮的文案就是「清理「<源>」的临时缓存」，只发 source",
    "/api/storage/clear files": "网页端按文件清单精简清理；安卓端只用 scope（按分类清理）",
    "/api/storage/clear dir": "同上（网页端单目录清理用）",
    "/api/manga/*/*/download source": "服务端从 URL 路径取 source；body 里的 source 只有网页端会带",
    "/api/manga/*/*/download comic_id": "同一原因：URL 路径已含 comic_id",
    "/api/manga/*/*/download idx": "整本下载不传起始话；按范围下载才带（客户端另有带 idx 的调用点）",
    "/api/manga/*/*/download pos": "同上（范围下载的起始页）",
    "/api/manga/*/*/download chapter_id": "同上（按话下载用 chapter_id/chapter_label）",
    "/api/manga/*/*/download chapter_label": "同上",
    "/api/manga/*/*/download new_chapters": "网页端「只下新增话」用；安卓端用 check-updates-download",
    "/api/sources/removed/restore dir": "网页端按**指定批次**恢复；安卓端只发 latest（恢复最近一批）",
    "/api/sources/removed/restore files": "网页端按**文件名**逐个恢复；安卓端不挑文件",
    "/api/sources/verify skip_tested_days": "网页端可跳过「最近测过」的源（tested 与 verified 是两个概念）；"
                                            "安卓端只用 skip_verified_days",
    "/api/manga/sources/verify keys": "网页端按源 key 列表验证；安卓端用 limit 走队列",
    "/api/manga/sources/verify keyword": "网页端按关键词筛源；安卓端不筛",
    "/api/manga/sources/verify offset": "网页端分页偏移；安卓端只发 limit",
    "/api/net/proxy/test timeout": "网页端可指定探测超时；安卓端用服务端默认",
    "/api/books/*/progress name": "客户端会发 name（章名）；此处登记为可选是因为存在不带 name 的调用点",
}

# 客户端调用点里路径段是变量、无法静态确定时，登记它可能命中的具体端点。
# 每条同样必须写明理由（否则"对不上"会被这里吞掉）。
DYNAMIC_PATH_TARGETS = {
    "/api/tasks/*/*": ["/api/tasks/*/pause", "/api/tasks/*/resume",
                       "/api/tasks/*/stop"],
}


def strip_comments(text):
    """去 // 与 /* */ 注释（保留字符串字面量），避免注释里的字样被当代码。"""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith('"""', i):
            j = text.find('"""', i + 3)
            j = n if j < 0 else j + 3
            out.append(text[i:j]); i = j; continue
        if text[i] == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1]); i = j + 1; continue
        if text.startswith("//", i):
            j = text.find("\n", i); i = n if j < 0 else j; continue
        if text.startswith("/*", i):
            j = text.find("*/", i); i = n if j < 0 else j + 2; continue
        out.append(text[i]); i += 1
    return "".join(out)


def call_args(src, open_paren):
    parsed = _call_parts(src, open_paren)
    return parsed[0] if parsed else None


def _call_parts(src, open_paren):
    """顶层逗号切分实参（跳过字符串/嵌套括号）。

    从 `open_paren + 1` 开始扫、**depth 从 1 起**：开括号本身不能进第一个实参，
    而 depth 必须体现"我们已经在这层括号里面"，否则嵌套调用的右括号（如
    `mangaPath(a, b, "/x")` 的那个 `)`）会被当成实参列表的结束，逗号也跟着错位。
    （第一版从 `open_paren` 起把 `(` 塞进首个实参 —— 调用点那边习惯性丢掉第一个
    参数（端口）所以没暴露，形参解析一用 args[0] 就撞上。）
    """
    depth, args, cur, i = 1, [], [], open_paren + 1
    while i < len(src):
        c = src[i]
        if c == '"':
            j = i + 1
            while j < len(src) and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            cur.append(src[i:j + 1]); i = j + 1; continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append("".join(cur))
                return [a.strip() for a in args], i + 1
        elif c == "," and depth == 1:
            args.append("".join(cur)); cur = []; i += 1; continue
        cur.append(c); i += 1
    return None


# ── 服务端 ─────────────────────────────────────────────────────────────

_SERVER_SRC = {}


def _server_file(fn):
    if fn not in _SERVER_SRC:
        with open(os.path.join(SERVER_DIR, fn), encoding="utf-8") as f:
            _SERVER_SRC[fn] = f.read()
    return _SERVER_SRC[fn]


def _def_body(text, fname):
    """取 `def <fname>(...)` 的函数体（按缩进，Python 用缩进定界）。"""
    m = re.search(r'\ndef\s+' + re.escape(fname) + r'\s*\(', text)
    if not m:
        return None
    lines = text[m.end():].split("\n")
    body, started = [], False
    for ln in lines:
        if not started:
            if ln.strip().endswith(":") or ln.rstrip().endswith(":"):
                started = True
                continue
            if ":" in ln:                      # 单行签名 `def f(a):`
                started = True
                rest = ln.split(":", 1)[1]
                if rest.strip():
                    body.append(rest)
                continue
            continue
        if ln.strip() and not ln.startswith((" ", "\t")):
            break
        body.append(ln)
    return "\n".join(body)


def _read_keys(text, var):
    name = r'\b' + re.escape(var)
    return (set(re.findall(name + r'\.get\(\s*"([^"]+)"', text))
            | set(re.findall(name + r'\[\s*"([^"]+)"\s*\]', text)))


def _keys_in_text(text, param=None):
    """抽一段函数体里从 request JSON 读的键。

    `param`：形参名（跨函数时用）—— `storage.clear(target)` 这类**转发**很常见：
    处理函数把 body 交给下层函数，键在下层读。只看处理函数体会误报
    "客户端发的键服务端不读"，所以必须跟着走一层（见 `_delegated_keys`）。
    """
    keys = set()
    vars_ = set()
    for vm in re.finditer(r'(\w+)\s*=\s*request\.get_json\([^)]*\)(?:\s*or\s*\{)?',
                          text):
        var = vm.group(1)
        vars_.add(var)
        seg = text[vm.end():]
        keys |= _read_keys(seg, var)
        # A combined POST/GET handler may select its input before reading it.
        alias = re.search(rf'\b(\w+)\s*=\s*{var}\s+if\s+{var}\s+is not None else request\.args\b', seg)
        if alias:
            keys |= _read_keys(seg[alias.end():], alias.group(1))
    keys |= set(re.findall(r'request\.get_json\([^)]*\)[^.\n]*\.get\(\s*"([^"]+)"', text))
    if param:                                  # 跨函数：形参当成"已解析的 body"
        vars_.add(param)
        keys |= _read_keys(text, param)
    return keys, vars_


def _imported_engine_keys(tree, body_vars, module_imports=()):
    """Follow a positional body argument into a directly imported engine function."""
    keys = set()
    bindings = [*module_imports, *ast.walk(tree)]
    imports = {name.asname or name.name: (node.module, name.name)
               for node in bindings if isinstance(node, ast.ImportFrom)
               and node.module and node.module.startswith("engine.")
               for name in node.names}
    modules = {name.asname or name.name: "engine." + name.name
               for node in bindings if isinstance(node, ast.ImportFrom) and node.module == "engine"
               for name in node.names}
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        func = call.func
        if isinstance(func, ast.Name) and func.id in imports:
            module, name = imports[func.id]
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in modules:
            module, name = modules[func.value.id], func.attr
        else:
            continue
        for index, arg in enumerate(call.args):
            if not ((isinstance(arg, ast.Name) and arg.id in body_vars) or _json_request(arg)):
                continue
            with open(os.path.join(ROOT, *module.split(".")) + ".py", encoding="utf-8") as f:
                functions = ast.parse(f.read()).body
            for fn in functions:
                if isinstance(fn, ast.FunctionDef) and fn.name == name and index < len(fn.args.args):
                    flags = {param.arg: arg.value for param, arg in zip(fn.args.args, call.args)
                             if isinstance(arg, ast.Constant) and isinstance(arg.value, bool)}
                    branch = _WriteBranch(flags).visit(fn)
                    keys |= _parameter_keys(branch, fn.args.args[index].arg)
    return keys


def _json_request(node):
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and len(node.values) == 2:
        node, fallback = node.values
        if not isinstance(fallback, ast.Dict) or fallback.keys:
            return False
    return isinstance(node, ast.Call) and ast.unparse(node.func) == "request.get_json"


def _parameter_keys(fn, *params, inline_request=False):
    keys = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            obj, key = node.value, node.slice
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "get" and node.args):
            obj, key = node.func.value, node.args[0]
        else:
            continue
        is_body = isinstance(obj, ast.Name) and obj.id in params
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            if is_body or (inline_request and _json_request(obj)):
                keys.add(key.value)
    return keys


def _delegated_keys(text, body_vars, depth=2):
    """处理函数把 body 交给下层函数时，跟着走进下层取键（浅层，depth≤2）。"""
    keys = set()
    if depth <= 0:
        return keys
    for var in list(body_vars):
        for m in re.finditer(r'(?:(\w+)\.)?(\w+)\s*\(\s*' + re.escape(var) + r'\s*[,)]',
                             text):
            modname, fname = m.group(1), m.group(2)
            for fn in sorted(os.listdir(SERVER_DIR)):
                if not fn.endswith(".py"):
                    continue
                if modname and fn != modname + ".py":
                    continue
                src = _server_file(fn)
                sub = _def_body(src, fname)
                if sub is None:
                    continue
                # 下层函数的形参名（实参传的是第一个位置参数 → 取第一个形参）
                sig = re.search(r'\ndef\s+' + re.escape(fname) + r'\s*\(([^)]*)\)', src)
                params = [p.strip().split("=")[0].strip()
                          for p in (sig.group(1).split(",") if sig else []) if p.strip()]
                param = params[0] if params else None
                k2, _v2 = _keys_in_text(sub, param=param)
                keys |= k2
                keys |= _delegated_keys(sub, {param} if param else set(), depth - 1)
                break
    return keys


def _bounded_json_routes(source):
    """Follow JSON decoded from request.stream and forwarded to a module-local validator."""
    if "request.stream.read(" not in source or "json.loads(" not in source:
        return {}
    functions = {node.name: node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}
    assignments = {fn.name: [(stmt.targets[0].id, stmt.value) for stmt in ast.walk(fn)
                             if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                             and isinstance(stmt.targets[0], ast.Name) and isinstance(stmt.value, ast.Call)]
                   for fn in functions.values()}
    readers = set()
    for fn in functions.values():
        calls = assignments[fn.name]
        raw = {var for var, call in calls if ast.unparse(call.func) == "request.stream.read"}
        decoded = {var for var, call in calls if ast.unparse(call.func) == "json.loads" and call.args
                   and isinstance(call.args[0], ast.Name) and call.args[0].id in raw}
        if any(isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Name) and stmt.value.id in decoded
               for stmt in ast.walk(fn)):
            readers.add(fn.name)
    result = {}
    for fn in functions.values():
        keys = set()
        for name, reader in assignments[fn.name]:
            if not isinstance(reader.func, ast.Name) or reader.func.id not in readers:
                continue
            keys.update(_parameter_keys(fn, name))
            for call in ast.walk(fn):
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id not in functions:
                    continue
                called = functions[call.func.id]
                for arg, param in zip(call.args, called.args.args):
                    if isinstance(arg, ast.Name) and arg.id == name:
                        keys.update(_parameter_keys(called, param.arg))
        if keys:
            result[fn.name] = keys
    return result


class _WriteBranch(ast.NodeTransformer):
    """Select branches determined by this route's defaults, HTTP verb and JSON input."""

    def __init__(self, flags, method=None, json_vars=()):
        self.flags = flags
        self.method = method
        self.json_vars = json_vars

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id in self.flags:
            return ast.Constant(self.flags[node.id])
        return node

    def visit_Compare(self, node):
        if len(node.ops) == 1 and isinstance(node.comparators[0], ast.Constant):
            op, value = node.ops[0], node.comparators[0].value
            if self.method and ast.unparse(node.left) == "request.method" and isinstance(op, (ast.Eq, ast.NotEq)):
                return ast.Constant((self.method == value) == isinstance(op, ast.Eq))
            if (value is None and isinstance(node.left, ast.Name) and node.left.id in self.json_vars
                    and isinstance(op, (ast.Is, ast.IsNot))):
                return ast.Constant(isinstance(op, ast.IsNot))
        return self.generic_visit(node)

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Not) and isinstance(node.operand, ast.Constant):
            return ast.Constant(not node.operand.value)
        return node

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        values = []
        stop_value = isinstance(node.op, ast.Or)
        for value in node.values:
            if isinstance(value, ast.Constant) and type(value.value) is bool:
                if value.value == stop_value:
                    values.append(value)
                    break
                if value is not node.values[-1]:
                    continue
            values.append(value)
        if len(values) == 1:
            return values[0]
        node.values = values
        return node

    def visit_If(self, node):
        self.generic_visit(node)
        if isinstance(node.test, ast.Constant):
            return node.body if node.test.value else node.orelse
        return node

    def visit_IfExp(self, node):
        self.generic_visit(node)
        if isinstance(node.test, ast.Constant):
            return node.body if node.test.value else node.orelse
        return node


class _LiteralDispatch(_WriteBranch):
    """Specialize a delegated request reader for its route's literal operation."""

    def visit_Compare(self, node):
        node = super().visit_Compare(node)
        if (isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.left, ast.Constant)
                and isinstance(node.comparators[0], ast.Constant) and isinstance(node.ops[0], (ast.Eq, ast.NotEq))):
            return ast.Constant((node.left.value == node.comparators[0].value) == isinstance(node.ops[0], ast.Eq))
        return node

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        first = node.values[0]
        if isinstance(first, ast.Constant):
            if bool(first.value) == isinstance(node.op, ast.Or):
                return first
            return node.values[1] if len(node.values) == 2 else ast.BoolOp(node.op, node.values[1:])
        return node

    def generic_visit(self, node):
        node = super().generic_visit(node)
        for _, block in ast.iter_fields(node):
            if isinstance(block, list):
                for i, stmt in enumerate(block):
                    if isinstance(stmt, (ast.Return, ast.Raise)):
                        del block[i + 1:]
                        break
        return node


def _dispatch_keys(handler, method):
    """Follow a direct, locally imported server handler invoked with one literal mode."""
    if len(handler.body) != 2 or not isinstance(handler.body[1], ast.Return):
        return set()
    imp = handler.body[0]
    if not (isinstance(imp, ast.ImportFrom) and imp.module and imp.module.startswith("server.")):
        return set()
    call = handler.body[1].value
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and not call.keywords
            and len(call.args) == 1 and isinstance(call.args[0], ast.Constant)):
        return set()
    name = next((ref.name for ref in imp.names if (ref.asname or ref.name) == call.func.id), None)
    if not name:
        return set()
    module = _server_file(imp.module.removeprefix("server.").replace(".", "/") + ".py")
    for target in ast.parse(module).body:
        if not (isinstance(target, ast.FunctionDef) and target.name == name and len(target.args.args) == 1):
            continue
        mode = target.args.args[0].arg
        tree = _LiteralDispatch({mode: call.args[0].value}, method).visit(target)
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        # A lookup assigned for another operation has no consumer on this route.
        for stmt in ast.walk(tree):
            if (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
                    and stmt.targets[0].id not in used and isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Attribute) and stmt.value.func.attr == "get"):
                stmt.value = ast.Constant(None)
        return _handler_keys(tree, {}, method)
    return set()


def _version_reassigned_inputs(tree, initial=()):
    """Distinguish successive straight-line bindings before collecting request reads.

    Only an unconditional assignment ends the previous binding. At branch joins
    retain both possibilities. Evaluate the RHS with the old names first.
    """
    bindings = {}
    inputs = set(initial)
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}

    def rename(node):
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id in bindings:
                n.id = bindings[n.id]

    for stmt in tree.body:
        if not isinstance(stmt, ast.Assign):
            rename(stmt)
            continue
        input_value = _json_request(stmt.value) or (
            isinstance(stmt.value, ast.Name) and stmt.value.id in inputs)
        # A lookup passes a field, not the body object. Direct aliases (including
        # a tuple containing the body) can survive unpacking and stay in scope.
        expressions = list(ast.walk(stmt.value))
        projections = {n.value for n in expressions if isinstance(n, ast.Subscript)}
        projections.update(n.func.value for n in expressions if isinstance(n, ast.Call)
                           and isinstance(n.func, ast.Attribute) and n.func.attr == "get")
        forwarded = {n.id for n in expressions if isinstance(n, ast.Name) and n not in projections}
        rename(stmt.value)
        for target in stmt.targets:
            for n in ast.walk(target):
                if not isinstance(n, ast.Name) or not isinstance(n.ctx, ast.Store):
                    continue
                name = n.id
                if name in inputs and name not in forwarded:
                    new = f"_{name}_binding_{stmt.lineno}"
                    while new in used:
                        new += "_"
                    used.add(new)
                    bindings[name] = new
                if input_value:
                    inputs.add(name)
            rename(target)


def _returns_request_object(fn):
    tree = deepcopy(fn)
    _version_reassigned_inputs(tree)
    returns = [node.value for node in ast.walk(tree) if isinstance(node, ast.Return)]
    inputs = {target.id for stmt in ast.walk(tree) if isinstance(stmt, ast.Assign) and _json_request(stmt.value)
              for target in stmt.targets if isinstance(target, ast.Name)}
    return len(returns) == 1 and isinstance(returns[0], ast.Name) and returns[0].id in inputs


def _scoped_delegate_keys(tree, body_vars, scope, scopes, depth=2):
    """Read delegated keys in the callee's own module, not a same-named sibling."""
    keys = set()
    if depth <= 0:
        return keys
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        fn = scope.get(ast.unparse(call.func))
        if fn is None:
            continue
        for arg, param in zip(call.args, fn.args.args):
            if not isinstance(arg, ast.Name) or arg.id not in body_vars:
                continue
            child = deepcopy(fn)
            _version_reassigned_inputs(child, (param.arg,))
            keys.update(_parameter_keys(child, param.arg))
            keys.update(_scoped_delegate_keys(child, {param.arg}, scopes.get(fn, scope), scopes, depth - 1))
    return keys


def _handler_keys(handler, flags, method, factories=(), module_imports=(), scope=None, scopes=None):
    tree = _WriteBranch(flags, method).visit(deepcopy(handler))
    _version_reassigned_inputs(tree)
    assignments = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)]
    body_vars = {target.id for stmt in assignments if _json_request(stmt.value) or (
                     isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name)
                     and stmt.value.func.id in factories and not stmt.value.args and not stmt.value.keywords)
                 for target in stmt.targets if isinstance(target, ast.Name)}
    # On the path that consumes a JSON object, "body if body is not None else
    # request.args" forwards the JSON. The GET fallback contributes no body keys.
    tree = _WriteBranch({}, json_vars=body_vars).visit(tree)
    assignments = (n for n in ast.walk(tree) if isinstance(n, ast.Assign))
    for stmt in sorted(assignments, key=lambda n: n.lineno):
        if isinstance(stmt.value, ast.Name) and stmt.value.id in body_vars:
            body_vars.update(t.id for t in stmt.targets if isinstance(t, ast.Name))
    keys = _parameter_keys(tree, *body_vars, inline_request=True)
    if scope:
        for call in ast.walk(tree):
            if isinstance(call, ast.Call) and any(_json_request(arg) for arg in call.args):
                validator = scope.get(ast.unparse(call.func))
                if validator is not None:
                    for arg, param in zip(call.args, validator.args.args):
                        if _json_request(arg):
                            target = deepcopy(validator)
                            _version_reassigned_inputs(target, (param.arg,))
                            keys.update(_parameter_keys(target, param.arg))
    keys |= _imported_engine_keys(tree, body_vars, module_imports)
    keys |= (_scoped_delegate_keys(tree, body_vars, scope, scopes or {}) if scope is not None
             else _delegated_keys(ast.unparse(tree), body_vars))
    return keys


def _tuple_request_keys(handler, functions, scopes=None):
    """Follow a tuple's raw request through factories and positional calls in their defining module."""
    scopes = scopes or {}
    keys = set()

    def resolve(call, scope):
        return scope.get(ast.unparse(call.func))

    def reads(tree, var, scope, seen):
        keys.update(_parameter_keys(tree, var))
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            fn = resolve(call, scope)
            if fn is None or fn in seen:
                continue
            for arg, param in zip(call.args, fn.args.args):
                if isinstance(arg, ast.Name) and arg.id == var:
                    child = deepcopy(fn)
                    _version_reassigned_inputs(child, (param.arg,))
                    reads(child, param.arg, scopes.get(fn, scope), seen | {fn})

    def factory(fn, scope, seen):
        tree = deepcopy(fn)
        _version_reassigned_inputs(tree)
        raw = set()
        for stmt in tree.body:
            if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
                continue
            target = stmt.targets[0]
            if isinstance(target, ast.Name) and _json_request(stmt.value):
                raw.add(target.id)
            elif isinstance(target, ast.Tuple) and isinstance(stmt.value, ast.Call):
                child = resolve(stmt.value, scope)
                if child is not None and child not in seen:
                    indexes = factory(child, scopes.get(child, scope), seen | {child})
                    raw.update(v.id for i, v in enumerate(target.elts) if i in indexes and isinstance(v, ast.Name))
        returns = [s.value for s in ast.walk(tree) if isinstance(s, ast.Return)]
        if not raw or len(returns) != 1 or not isinstance(returns[0], ast.Tuple):
            return set()
        for var in raw:
            reads(tree, var, scope, seen)
        return {i for i, value in enumerate(returns[0].elts) if isinstance(value, ast.Name) and value.id in raw}

    for index, stmt in enumerate(handler.body):
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Tuple)
                and isinstance(stmt.value, ast.Call)):
            continue
        helper = resolve(stmt.value, functions)
        if helper is None:
            continue
        for i in factory(helper, scopes.get(helper, functions), {helper}):
            if i >= len(stmt.targets[0].elts):
                continue
            target = stmt.targets[0].elts[i]
            if isinstance(target, ast.Name):
                suffix = ast.Module(body=deepcopy(handler.body[index + 1:]), type_ignores=[])
                _version_reassigned_inputs(suffix, (target.id,))
                reads(suffix, target.id, functions, set())
    return keys


def _route_string(expr, constants):
    """Resolve a literal route or a concatenation of module-level string constants."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name) and expr.id in constants:
        return constants[expr.id]
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _route_string(expr.left, constants) + _route_string(expr.right, constants)
    raise ValueError(f"无法静态核对路由路径: {ast.unparse(expr)}")


def server_routes():
    """{规范化路径: (键集合, 原文路径)}"""
    out = {}
    modules = {fn: ast.parse(_server_file(fn)).body for fn in sorted(os.listdir(SERVER_DIR)) if fn.endswith(".py")}
    local = {fn: {n.name: n for n in nodes if isinstance(n, ast.FunctionDef)} for fn, nodes in modules.items()}
    scopes = {}
    for fn, nodes in modules.items():
        scope = dict(local[fn])
        for stmt in nodes:
            if isinstance(stmt, ast.ImportFrom) and stmt.module == "server":
                for alias in stmt.names:
                    prefix = alias.asname or alias.name
                    scope.update({f"{prefix}.{name}": child for name, child in local.get(alias.name + ".py", {}).items()})
        scopes.update({child: scope for child in local[fn].values()})
    for fn, module in modules.items():
        constants = {target.id: node.value.value for node in module if isinstance(node, ast.Assign)
                     and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
                     for target in node.targets if isinstance(target, ast.Name)}
        bounded_routes = _bounded_json_routes(_server_file(fn))
        functions = local[fn]
        factories = {name for name, fn in functions.items() if not fn.args.args and _returns_request_object(fn)}
        imports = [stmt for stmt in module if isinstance(stmt, ast.ImportFrom)]
        prefix = next((kw.value.value for stmt in module if isinstance(stmt, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == "bp" for t in stmt.targets)
                       and isinstance(stmt.value, ast.Call) and ast.unparse(stmt.value.func) == "Blueprint"
                       for kw in stmt.value.keywords if kw.arg == "url_prefix" and isinstance(kw.value, ast.Constant)), "")
        for handler in functions.values():
            for deco in handler.decorator_list:
                if not isinstance(deco, ast.Call) or ast.unparse(deco.func) not in (
                        "bp.route", "bp.post", "bp.put", "bp.delete"):
                    continue
                options = {kw.arg: kw.value for kw in deco.keywords}
                methods = (ast.literal_eval(options["methods"]) if "methods" in options
                           else [deco.func.attr.upper()])
                for method in set(methods) & {"POST", "PUT", "DELETE"}:
                    path = prefix.rstrip("/") + _route_string(deco.args[0], constants)
                    flags = {arg.arg: default.value for arg, default in
                             zip(reversed(handler.args.args), reversed(handler.args.defaults))
                             if isinstance(default, ast.Constant) and isinstance(default.value, bool)
                             and not re.search(r"<(?:[^>]*:)?" + arg.arg + ">", path)}
                    if "defaults" in options:
                        flags.update(ast.literal_eval(options["defaults"]))
                    keys = _handler_keys(handler, flags, method, factories, imports, scopes[handler], scopes)
                    keys.update(bounded_routes.get(handler.name, ()))
                    keys.update(_dispatch_keys(handler, method))
                    keys.update(_tuple_request_keys(handler, scopes[handler], scopes))
                    out.setdefault(_norm(path), (set(), path))[0].update(keys)
    return out


def _norm(path):
    """路径规范：所有 <var> / 变量段 → *"""
    p = re.sub(r'<[^>]*>', "*", path)
    p = re.sub(r'\$\{[^}]*\}', "*", p)
    p = re.sub(r'(?<=/)\$[A-Za-z_]\w*(?=/|$)', "*", p)
    p = p.split("?")[0]
    return "/".join("*" if seg in ("*", "") and seg == "*" else seg for seg in p.split("/"))


# 纯触发型 POST：协议约定不带 body，因此不进入 REQUEST_OPTIONAL 的键审计。
EMPTY_BODY_ENDPOINTS = {"/api/manga/favorites/check-updates"}


# ── 客户端 ─────────────────────────────────────────────────────────────

PUT_RE = re.compile(r'\.\s*put\(\s*"([^"]+)"')
ESC_JSON_RE = re.compile(r'"((?:\{|\[).*?(?:\}|\]))"', re.DOTALL)


def _typed_builder_keys(files, source, before, receiver, method):
    """Trace a typed receiver to one member/extension returning a JSONObject chain."""
    bindings = re.findall(rf'\b{receiver}\s*:\s*(\w+)|\b(?:val|var)\s+{receiver}\b(?!\s*:)', source[:before])
    if len(bindings) != 1 or not bindings[0]:
        return set(), False
    owner = bindings[0]
    declarations = []
    for kt in files:
        # Only methods on this receiver count. Other models also have a json().
        scopes = [(kt, owner + r'\.')]
        for cls in re.finditer(r'\bclass\s+' + owner + r'\b', kt):
            scopes.append((_capture_stmt(kt, cls.start()), ""))
        for scope, prefix in scopes:
            for fn in re.finditer(r'\bfun\s+' + prefix + re.escape(method) + r'\s*\(', scope):
                declarations.append(_capture_stmt(scope, fn.start()))
    if len(declarations) != 1:
        return set(), False
    # Accept one returned builder, including a nullable expression's else-null
    # branch. Ignore validation before the return and JSON built by sibling methods.
    parts = re.split(r'\)\s*:\s*(?:String|JSONObject\??)\s*([={])', declarations[0], maxsplit=1)
    if len(parts) != 3:
        return set(), False
    _, style, body = parts
    if style == "{":
        # A typed attachment can check top-level fields and return the very same input.
        attachment = re.fullmatch(
            r'\s*val (\w+)\s*=\s*JSONObject\((\w+)\)\s*'
            r'((?:\1\.get\("[^"$\\]+"\)\s*)+)return\s+\2\s*}', body)
        if attachment:
            return set(re.findall(r'\.get\("([^"]+)"\)', attachment[3])), True
        returns = re.split(r'\breturn\b', body)
        if len(returns) != 2:
            return set(), False
        body = returns[1].rstrip().removesuffix("}")
    body = body.strip()
    condition = re.match(r'if\s*\(', body)
    if condition:
        predicate = _call_parts(body, condition.end() - 1)
        if not predicate or not re.search(r'\s+else\s+null$', body):
            return set(), False
        body = re.sub(r'\s+else\s+null$', '', body[predicate[1]:]).strip()
    if not body.startswith("JSONObject()"):
        return set(), False
    chain = body[len("JSONObject()"):].removesuffix(".toString()").strip()
    # A final apply { if (...) put(...) } contributes a conditional wire key.
    optional = re.search(r'\.apply\s*\{\s*if\s*\([^(){}]*\)\s*(put\(.*\))\s*\}$', chain, re.S)
    if optional:
        chain = chain[:optional.start()].rstrip() + "." + optional.group(1)
    return _builder_chain(chain)


def _put_steps(text, start=0):
    """Consume receiver-level puts. A nested value is one argument, not another wire key."""
    keys = set()
    while put := re.match(r'\s*\.\s*put\s*\(', text[start:]):
        parts = _call_parts(text, start + put.end() - 1)
        if not parts or len(parts[0]) != 2 or not re.fullmatch(r'"[^"$\\\n]+"', parts[0][0]):
            return None
        keys.add(parts[0][0][1:-1])
        start = parts[1]
    return keys, start


def _builder_chain(chain):
    steps = _put_steps(chain)
    if steps is None:
        return set(), False
    keys, end = steps
    tail = chain[end:].strip()
    if tail:
        # The batch-shelf builder adds one of two keys to the outer object.
        also = re.fullmatch(r'\.also\s*\{\s*(\w+)\s*->\s*if\s*\(([^()]*)\)\s*(.*?)\s*\}', tail, re.S)
        if not also:
            return set(), False
        branches = re.split(r'\s+else\s+', also[3])
        if len(branches) != 2:
            return set(), False
        for branch in branches:
            if not branch.startswith(also[1] + "."):
                return set(), False
            steps = _put_steps(branch, len(also[1]))
            if not steps or steps[1] != len(branch):
                return set(), False
            keys |= steps[0]
    return keys, True


def _mutations(text, var):
    """Trace uses between binding and serialization. Unknown mutations/escapes fail closed."""
    tokens = re.compile(r'"(?:\\.|[^"\\])*"|\b' + re.escape(var) + r'\b')
    keys, pos = set(), 0
    while token := tokens.search(text, pos):
        pos = token.end()
        if token[0] != var:
            continue
        # An embedded builder can escape to an alias (val other = body.put(...)).
        line = text[text.rfind("\n", 0, token.start()) + 1:token.start()].strip()
        if line and not re.fullmatch(r"if\s*\(.*\)", line) and not re.search(r"\belse$", line):
            return set(), False
        steps = _put_steps(text, pos)
        if not steps or steps[1] == pos:
            return set(), False
        added, pos = steps
        if re.match(r'\s*\.', text[pos:]):
            return set(), False
        keys |= added
    return keys, True


def _keys_from_expr(expr, files, seen=None, same_file=None, before=None, depth=0):
    """从一段表达式里抽 body 的键；返回 (键集合, 是否解析成功)。

    `same_file` = 调用点所在文件的正文：局部变量**必须先在本文件里找**。
    第一版在所有文件里搜 `val body`，于是撞上别的文件里同名的 body，
    把本来能解析的判成"解析不了"（覆盖面悄悄缩小）。
    """
    seen = seen or set()
    if depth > 8:
        # 解析链路上的自我保护：`doClear(body)` 里的 body 与形参同名时会互相引用，
        # 没有上限就是无限递归（真撞过 RecursionError）。
        return set(), False
    if expr is None:
        return set(), True                       # 真的没有 body
    e = expr.strip()
    if e in ("", '""', "null"):
        return set(), True                       # 显式空 body
    if e.endswith(".toString()"):                # JSONObject()…toString()
        e = e[: -len(".toString()")].strip()
    builder = re.match(r'(?:org\.json\.)?JSONObject\(\)', e)
    if builder:
        return _builder_chain(e[builder.end():])
    mapped = re.fullmatch(r'JSONObject\(mapOf\((.*)\)\)', e, re.S)
    if mapped:
        keys = set()
        args = call_args(e, e.index("mapOf(") + len("mapOf"))
        if not args:
            return set(), False
        for arg in args:
            key = re.match(r'"([^"$\\]+)"\s+to\s+', arg)
            if not key:
                return set(), False
            keys.add(key[1])
        return keys, True
    m = ESC_JSON_RE.search(e)                    # "{\"dry_run\":false}"
    if m and "\\\"" in e:
        inner = m.group(1).replace('\\"', '"')
        return set(re.findall(r'"([^"]+)"\s*:', inner)), True
    transform = re.match(r'(\w+)\s*\(', e)
    if transform and same_file and before is not None:
        # A local helper may attach a connection/revision to the very same JSON
        # object. Trace both its input and its literal puts, never merely accept
        # the helper name or ignore unrecognized mutations/escaping aliases.
        name = transform[1]
        call = _call_parts(e, transform.end() - 1)
        declarations = list(re.finditer(r'\bfun\s+' + re.escape(name) + r'\s*\(', same_file))
        if (call and call[1] == len(e) and len(call[0]) == 1 and len(declarations) == 1
                and declarations[0].start() < before
                and not _local_binding(same_file, name, before)
                and not _enclosing_param(same_file, name, before)):
            signature = re.match(r'fun\s+' + re.escape(name)
                                 + r'\s*\(\s*(\w+)\s*:\s*JSONObject\s*\)\s*:\s*JSONObject\s*\{',
                                 same_file[declarations[0].start():])
            if signature:
                start = declarations[0].start() + signature.end() - 1
                extent = _call_parts(same_file, start)
                if extent:
                    body = same_file[start + 1:extent[1] - 1]
                    returned = re.search(r'\breturn\s+' + re.escape(signature[1]) + r'\s*$', body)
                    if returned and not re.search(r'\breturn\b', body[:returned.start()]):
                        added, ok = _mutations(body[:returned.start()], signature[1])
                        if ok:
                            keys, ok = _keys_from_expr(call[0][0], files, seen, same_file, before, depth + 1)
                            return (keys | added, True) if ok else (set(), False)
    m = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)', e)
    if m:                                        # 局部变量 / 函数形参 / 解构形参
        var = m.group(1)
        if var in seen:
            return set(), False
        seen.add(var)
        # **只在调用点所在文件里解析**：Kotlin 的局部变量、函数形参、解构形参
        # 都是文件作用域。早先在所有文件里搜 `val body`，会撞上别的文件里同名的
        # body —— 那不是"解析不了"，而是更糟的"解析成了别的东西"（核对的是错的键集）。
        if not same_file:
            return set(), False
        # Resolve a parameter in the enclosing function, using each argument's
        # caller position. Same-named locals in sibling functions are unrelated.
        param = _enclosing_param(same_file, var, before)
        if param:
            decl, index, body_start = param
            keys, ok = _mutations(same_file[body_start:before], var)
            if not ok:
                return set(), False
            calls = re.finditer(r'\b' + decl[1] + r'\s*\(', same_file)
            found = False
            for call in calls:
                if call.start() == decl.start(1):
                    continue
                if re.search(r'(?:\bfun\s+|\.\s*)$', same_file[:call.start()]):
                    return set(), False  # Overload or qualified receiver with an unproven binding.
                args = call_args(same_file, call.end() - 1)
                if not args or index >= len(args):
                    return set(), False
                new, ok = _keys_from_expr(args[index], files, set(), same_file, call.start(), depth + 1)
                if not ok:
                    return set(), False
                keys |= new
                found = True
            return (keys, True) if found else (set(), False)
        binding = _local_binding(same_file, var, before)
        if binding:
            value = _capture_stmt(same_file, binding.end())
            keys, ok = _keys_from_expr(value, files, seen, same_file, binding.start(), depth + 1)
            if not ok or not value.strip().startswith(("JSONObject()", "org.json.JSONObject()")):
                return keys, ok
            if value.strip().endswith(".toString()"):
                return keys, True
            added, ok = _mutations(same_file[binding.end() + len(value):before], var)
            return (keys | added, True) if ok else (set(), False)
        hits = _resolve_destructured(same_file, var)
        if hits:
            keys = set()
            for expr in hits:
                new, ok = _keys_from_expr(expr, files, set(), same_file, None, depth + 1)
                if not ok:
                    return set(), False
                keys |= new
            return keys, True
        return set(), False
    m = re.fullmatch(r'EngineData\.([A-Za-z_][A-Za-z0-9_]*)\([^)]*\)', e, re.DOTALL)
    if m:                                        # EngineData 助手
        with open(os.path.join(CLIENT_DIR, "EngineData.kt"), encoding="utf-8") as f:
            kt = strip_comments(f.read())
        mm = re.search(r'\n    fun ' + re.escape(m.group(1)) + r'\(', kt)
        if not mm:
            return set(), False
        nxt = kt.find("\n    fun ", mm.end())
        seg = kt[mm.end():nxt if nxt > 0 else len(kt)]
        if "JSONObject(" in seg:
            return set(PUT_RE.findall(seg)), True
        return set(), False
    helper = re.match(r'(\w+)\.(\w+)\(', e)
    if helper and same_file:
        call = _call_parts(e, helper.end() - 1)
        if call and call[1] == len(e):
            return _typed_builder_keys(files, same_file, before, *helper.groups())
    return set(), False


def _enclosing_param(src, var, before):
    if before is None:
        return None
    for fn in re.finditer(r'\bfun\s+(\w+)\s*\(', src[:before]):
        params = _call_parts(src, fn.end() - 1)
        if not params:
            continue
        idx = next((i for i, p in enumerate(params[0]) if re.match(var + r'\s*:', p)), None)
        if idx is None:
            continue
        block = re.match(r'\s*(?::[^={\n]+)?\s*\{', src[params[1]:])
        if block:
            start = params[1] + block.end()
            extent = _call_parts(src, start - 1)
            if extent and start <= before < extent[1]:
                return fn, idx, start
    return None


def _capture_stmt(src, start):
    """从 `start` 起捕获一条语句：括号未配平、或后续行是更深缩进的续行、或以
    `.`/`to`/`+`/`?:` 开头时继续；否则结束。

    比"只看第一个换行"稳：Kotlin 的流式链与 `a to b` 都会换行写，
    只看换行会把表达式截断成半截，键抽成空集（"通过"但没核对）。
    """
    line_start = src.rfind("\n", 0, start) + 1
    base_indent = len(src[line_start:start]) - len(src[line_start:start].lstrip())
    out, depth, i = [], 0, start
    while i < len(src):
        c = src[i]
        if c == '"':
            j = i + 1
            while j < len(src) and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1]); i = j + 1; continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "\n" and depth <= 0:
            m = re.match(r'([ \t]*)([^\n]*)', src[i + 1:])
            indent_str, nxt = m.group(1), m.group(2)
            # 缩进必须从**含缩进**的那一组取：第一版取了剥掉缩进的 group，
            # nxt_indent 恒为 0，"续行缩进更深"这条判据永远不成立
            # （于是 `… +` / `… to` 的跨行表达式被截断成半截）。
            cont = (nxt.startswith((".", "to ", "+ ", "?:", "?."))
                    or (nxt.strip() and len(indent_str) > base_indent))
            if not cont:
                break
        out.append(c); i += 1
    return "".join(out)


def _split_pair_top(s):
    """Kotlin `a to b`：返回最后一个**字符串外**的 `to` 之后的部分（Pair 的第二项）。

    必须是词边界上的独立 `to`，且**后面可以紧跟换行**——真实代码几乎都写成
    `"…" to\n    JSONObject().put(…)`；第一版只认 `" to "`（带尾空格），
    于是这种最平的写法全部漏掉。
    """
    in_str, pos = False, None
    i = 0
    while i < len(s):
        if s[i] == '"':
            in_str = not in_str
            i += 1
            continue
        if (not in_str and s.startswith("to", i)
                and i > 0 and s[i - 1] in " \t\n"
                and (i + 2 >= len(s) or s[i + 2] in " \t\n")):
            pos = i
            i += 2
            continue
        i += 1
    return s[pos + 2:].lstrip() if pos is not None else None


def _resolve_destructured(src, var, before=None):
    """解构 lambda 形参：`confirm?.let { (text, body) -> … }` 里的 body。

    这类写法里键在**接收者的赋值**处构造（`confirm = "…" to JSONObject().put(…)`），
    不追过去就只能判"解析不了"，那条调用点等于没核对。
    """
    out = []
    for dm in re.finditer(r'\(\s*[A-Za-z_]\w*\s*,\s*' + re.escape(var) + r'\s*\)\s*->', src):
        head = src[max(0, dm.start() - 200):dm.start()]
        rm = None
        for r in re.finditer(r'(\w+)\s*\??\s*\.\s*(?:let|also|forEach|map|onSuccess)\b',
                             head):
            rm = r
        if not rm:
            continue
        recv = rm.group(1)
        for am in re.finditer(r'\b' + re.escape(recv) + r'\s*=\s*', src):
            if before is not None and am.start() > before:
                continue
            stmt = _capture_stmt(src, am.end())
            tail = _split_pair_top(stmt)
            if tail:
                out.append(tail.strip())
    return out


def _local_binding(src, var, before=None):
    """Find the nearest declaration before the use, returning its source position."""
    pat = re.compile(r'\b(?:val|var)\s+' + re.escape(var)
                     + r'\s*(?::\s*[A-Za-z_][\w<>?.]*\s*)?=')
    hits = [h for h in pat.finditer(src) if before is None or h.start() < before]
    return hits[-1] if hits else None


def client_calls():
    """[(文件, 行号, 方法, 规范化路径, 原始路径, 键集合, 已解析?, 原文)]"""
    files = {}
    for fn in sorted(os.listdir(CLIENT_DIR)):
        if fn.endswith(".kt"):
            with open(os.path.join(CLIENT_DIR, fn), encoding="utf-8") as f:
                files[fn] = strip_comments(f.read())
    rows = []
    for fn, src in files.items():
        for m in re.finditer(r'\.(httpPost|httpDelete|httpPut)\s*\(', src):
            args = call_args(src, m.end() - 1)
            line = src.count("\n", 0, m.start()) + 1
            if not args or len(args) < 2:
                rows.append((fn, line, m[1], "", "", set(), False, src[m.start():m.end()]))
                continue
            rest = args[1:]
            raw_path = rest[0]
            body = rest[1] if len(rest) > 1 else None
            path = _client_path(raw_path, src, m.start(), files.values())
            keys, ok = _keys_from_expr(body, list(files.values()), same_file=src,
                                       before=m.start())
            rows.append((fn, line, m.group(1), path,
                         raw_path, keys, ok, (body or "").strip()))
    return rows


def _path_field(name, source, before, files):
    # A second binding could shadow the field. Do not guess which one is used.
    bindings = list(re.finditer(r'\b(?:val|var)\s+' + name + r'\b|(?<=[(,])\s*' +
                                name + r'\s*:', source))
    if len(bindings) != 1 or bindings[0].start() >= before:
        return None
    field = bindings[0]
    if not field[0].startswith("val "):
        return None
    initializer = re.match(r'\s*(?::\s*String\s*)?=', source[field.end():])
    if initializer:
        value = _capture_stmt(source, field.end() + initializer.end()).strip()
        return _known_path(value, source, field.start(), files)

    # An immutable constructor property can receive a complete encoded base
    # path. Every production construction must prove the same URL pattern.
    for cls in re.finditer(r'\bclass\s+(\w+)\s*\(', source[:field.start()]):
        signature = _call_parts(source, cls.end() - 1)
        if not signature or field.end() >= signature[1]:
            continue
        if before >= cls.start() + len(_capture_stmt(source, cls.start())):
            continue
        params = signature[0]
        index = next((i for i, arg in enumerate(params)
                      if re.search(r'\bval\s+' + name + r'\s*:\s*String\s*$', arg)), None)
        if index is None:
            return None
        paths = set()
        for kt in files:
            if re.search(r'::\s*' + cls[1] + r'\b', kt):
                return None
            for call in re.finditer(r'\b' + cls[1] + r'\s*\(', kt):
                if kt == source and call.start() == cls.start(1):
                    continue
                args = call_args(kt, call.end() - 1)
                if not args or index >= len(args):
                    return None
                # Only positional arguments up to this property have a known binding.
                if any(re.match(r'\w+\s*=(?!=)', arg) for arg in args[:index + 1]):
                    return None
                path = _known_path(args[index], "", 0, files)
                if path is None:
                    return None
                paths.add(path)
        return paths.pop() if len(paths) == 1 else None
    return None


def _known_path(expr, source, before, files):
    if re.fullmatch(r'"/api/[^"\n]+"', expr):
        return _norm(expr[1:-1])
    prefix = re.fullmatch(r'"\$(?:\{(\w+)\}|(\w+))(/[^"\n]*)"', expr)
    if prefix and source:
        base = _path_field(prefix[1] or prefix[2], source, before, files)
        suffix = _norm(prefix[3])
        return base + suffix if base and "$" not in suffix else None
    if re.match(r'(bookPath|mangaPath)\(', expr):
        path = _client_path(expr, source, before, files)
        return path if path.startswith("/api/") else None
    return None


def _client_path(expr, source="", before=0, files=()):
    e = expr.strip()
    if source and re.fullmatch(r'\w+', e):
        return _path_field(e, source, before, files) or e
    if e.startswith('"$'):
        return _known_path(e, source, before, files) or e
    helper = re.match(r'(bookPath|mangaPath)\(', e)
    if helper:
        root, required = ("/api/books/<key>", 1) if helper[1] == "bookPath" else ("/api/manga/<s>/<c>", 2)
        parts = _call_parts(e, helper.end() - 1)
        if not parts or parts[1] != len(e):
            return e
        args = parts[0]
        if len(args) == required:
            return _norm(root)
        if len(args) != required + 1:
            return e
        suffix = args[-1]
        if re.fullmatch(r'[A-Z][A-Z_0-9]*', suffix):
            # Only a unique top-level literal constant. A shadow or dynamic value
            # must remain unresolved rather than silently mapping to the base route.
            code = "\n".join(files)
            declarations = re.findall(r'\b(?:val|var)\s+' + suffix + r'\b|\b' + suffix + r'\s*:', code)
            literal = re.search(r'^(?:(?:private|internal|public) )?const val ' + suffix
                                + r'\s*=\s*("[-/a-zA-Z0-9_]*")\s*$', code, re.M)
            if len(declarations) != 1 or not literal:
                return e
            suffix = literal[1]
        if re.fullmatch(r'"[^"\n]*"', suffix):
            return _norm(root + suffix[1:-1])
        return e
    lits = re.findall(r'"([^"]*)"', e)
    path = "".join(lits) if lits else e
    path = re.sub(r'\$\{[^}]*\}', "*", path)
    return _norm(path)


def compare(routes, calls, optional=None):
    """双向核对，返回 (problems, unresolved, sent_by_path)。

    抽成函数是为了**可测**：守卫用例要能用合成数据验证"客户端发 index、服务端读 idx"
    这类漂移**真的会被报出来**（不会失败的核对等于没有核对）。
    """
    optional = REQUEST_OPTIONAL if optional is None else optional
    problems, unresolved = [], []
    sent_by_path = {}
    payload_paths = set()
    for fn, line, method, path, raw, keys, ok, body in calls:
        if not ok:
            if (path == "/api/manga/favorites/check-updates" and
                    body.strip() in {"", '"{}"'} and
                    path in EMPTY_BODY_ENDPOINTS):
                sent_by_path.setdefault(path, set())
                continue
            unresolved.append(f"{fn}:{line} {method} {raw[:60]} → body 解析不了：{body[:60]}")
            continue
        sent_by_path.setdefault(path, set()).update(keys)
        if keys or method in ("httpPost", "httpPut"):
            payload_paths.add(path)

    # ① 客户端发了、服务端不读
    for fn, line, method, path, raw, keys, ok, body in calls:
        if not ok or (path in EMPTY_BODY_ENDPOINTS and
                      body.strip() in {"", '"{}"'}):
            continue
        targets = DYNAMIC_PATH_TARGETS.get(path)
        if targets:
            read = set()
            for t in targets:
                read |= routes.get(t, (set(), t))[0]
            label = " ∪ ".join(targets)
        else:
            if path not in routes:
                if keys or body.strip() not in ("", '""', "null"):
                    problems.append(f"{fn}:{line} {method} {path} 不在服务端路由表里"
                                    f"（但客户端发了 {sorted(keys)}）")
                continue
            read, _ = routes[path]
            label = path
        extra = sorted(keys - read)
        if extra:
            problems.append(f"{fn}:{line} {method} {path} 发了服务端不读的键 {extra}"
                            f"（服务端读：{sorted(read)}）")
            print(f"  ✗ {fn}:{line} {path} 多发 {extra}")
        elif keys:
            print(f"  ✓ {fn}:{line} {method} {label} {sorted(keys)}")

    # ② 服务端读了、客户端从不发
    print("-" * 78)
    print("反向核对（服务端读、客户端从不发的键）：")
    for path, (keys, raw) in sorted(routes.items()):
        if path not in payload_paths:
            continue
        sent = sent_by_path[path]
        never = sorted(k for k in keys if k not in sent)
        for k in never:
            tag = "登记" if f"{path} {k}" in optional else "**未登记**"
            print(f"  · {raw:52s} {k:18s} {tag}")
            if f"{path} {k}" not in optional:
                problems.append(f"{raw} 读 {k}，但客户端所有调用点都不发（且未在 "
                                f"REQUEST_OPTIONAL 登记理由）")

    for k in optional:
        if not any(k.startswith(p + " ") for p in routes):
            problems.append(f"REQUEST_OPTIONAL 登记了不存在的路径/键：{k}（登记表过期了？）")
    return problems, unresolved, sent_by_path


def main():
    routes = server_routes()
    calls = client_calls()
    problems, unresolved, sent_by_path = compare(routes, calls)

    print("-" * 78)
    print(f"写接口 {len([p for p in sent_by_path if sent_by_path[p]])} 个 · "
          f"调用点 {len(calls)} 个 · 未解析 body {len(unresolved)} 个 · "
          f"发现问题 {len(problems)} 个")
    for u in unresolved:
        print("  ◇ " + u)
    for p in problems:
        print("  ⚠ " + p)
    # 未解析 = 覆盖面的漏洞，同样判失败（宁可逼着补解析，也不许悄悄缩小覆盖）
    return 1 if (problems or unresolved) else 0


if __name__ == "__main__":
    sys.exit(main())
