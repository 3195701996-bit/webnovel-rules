"""Single-use MCP Streamable HTTP connection. No site routes or site credentials here."""
from hashlib import sha256
import hmac
import json
import secrets
from socketserver import ThreadingMixIn
import sqlite3
from threading import Event, RLock, Thread
import time
from wsgiref.simple_server import make_server, WSGIRequestHandler, WSGIServer

from werkzeug.wrappers import Request, Response

from server import assistant_scope
from server.http_binding import bind_without_reverse_dns

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
QUERY = {"type": "string", "maxLength": 200}
TOOLS = [
    {"name": "search_library", "description": "按书名或作者搜索授权版本，空查询列出所选书目。",
     "inputSchema": {"type": "object", "properties": {"query": QUERY}, "additionalProperties": False}},
    {"name": "read_notes", "description": "读取该版本获准的批注与摘录，可用关键词筛选。",
     "inputSchema": {"type": "object", "properties": {"edition": {"type": "string"}, "query": QUERY},
                     "required": ["edition"], "additionalProperties": False}},
]
for tool in TOOLS:
    tool["annotations"] = {"readOnlyHint": True, "openWorldHint": False}
_lock = RLock()
_active = None


class LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True

    def server_bind(self):
        bind_without_reverse_dns(self)
        self.setup_environ()


class QuietHandler(WSGIRequestHandler):
    timeout = 5

    def log_message(self, *_args):
        pass


def reply(obj=None, status=200, **headers):
    return Response(json.dumps(obj, ensure_ascii=False) if obj is not None else b"", status,
                    content_type="application/json", headers={"Cache-Control": "no-store", **headers})


def result(ident, value, **headers):
    return reply({"jsonrpc": "2.0", "id": ident, "result": value}, **headers)


def error(ident, code, message, status=200):
    return reply({"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}, status)


class Connection:
    def __init__(self, scope, secret, minutes):
        self.scope = scope
        self.digest = sha256(secret.encode()).digest()
        self.deadline = time.monotonic() + minutes * 60
        self.expires = time.time() + minutes * 60
        self.closed = Event()
        self.id = secrets.token_hex(12)
        self.session = None
        self.version = None
        self.ready = False
        self.server = make_server("127.0.0.1", 0, Request.application(self.request),
                                  server_class=LocalServer, handler_class=QuietHandler)
        self.server.timeout = .25
        self.host = "127.0.0.1:" + str(self.server.server_port)
        self.url = "http://" + self.host + "/mcp"

    def remaining(self):
        return min(self.deadline - time.monotonic(), self.expires - time.time())

    def live(self):
        return not self.closed.is_set() and self.remaining() > 0

    def serve(self):
        global _active
        try:
            while self.live():
                self.server.handle_request()
        finally:
            self.closed.set()
            self.server.server_close()
            with _lock:
                if _active is self:
                    _active = None

    def request(self, req):
        if req.host != self.host or req.headers.get("Origin") not in (None, "http://" + self.host):
            return reply(status=403)
        if req.path != "/mcp" or req.query_string:
            return reply(status=404)
        auth = req.headers.get("Authorization", "").partition(" ")
        if auth[0].lower() != "bearer" or not hmac.compare_digest(sha256(auth[2].encode()).digest(), self.digest):
            return reply(status=401, **{"WWW-Authenticate": 'Bearer realm="local-reader"'})
        message = {}
        if req.method == "POST":
            if req.mimetype != "application/json":
                return reply(status=415)
            if not req.content_length or req.content_length > 32 * 1024:
                return reply(status=413)
            try:
                message = json.loads(req.get_data())
            except (ValueError, RecursionError):
                return error(None, -32700, "Invalid JSON", 400)
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
                return error(None, -32600, "Invalid request", 400)
        ident = message.get("id")
        method = message.get("method")
        params = message.get("params", {})
        if not isinstance(params, dict) or ("id" in message and type(ident) not in (str, int)):
            return error(None, -32600, "Invalid request", 400)
        with _lock:
            if not self.live():
                return reply(status=404)
            if method == "initialize":
                if self.session or "Mcp-Session-Id" in req.headers:
                    return error(ident, -32600, "请由机主重新授权连接", 409)
                offered = params.get("protocolVersion")
                if ident is None or not isinstance(offered, str) or not isinstance(params.get("clientInfo"), dict):
                    return error(ident, -32602, "Invalid initialize parameters", 400)
                self.version = offered if offered in VERSIONS else VERSIONS[0]
                self.session = secrets.token_urlsafe(32)
                return result(ident, {"protocolVersion": self.version, "capabilities": {"tools": {}},
                                      "serverInfo": {"name": "reader-library", "version": "1.0"}},
                              **{"Mcp-Session-Id": self.session})
            if not self.session or req.headers.get("Mcp-Session-Id") != self.session:
                return reply(status=404)
            if req.headers.get("MCP-Protocol-Version", "2025-03-26") != self.version:
                return reply(status=400)
            if req.method == "DELETE":
                self.closed.set()
                return reply(status=200)
            if req.method != "POST":
                return reply(status=405, Allow="POST, DELETE")
            if ident is None:
                if method == "notifications/initialized":
                    self.ready = True
                return reply(status=202)
            if method == "ping":
                return result(ident, {})
            if not self.ready:
                return error(ident, -32600, "Session not initialized")
            if method == "tools/list":
                return result(ident, {"tools": TOOLS if any(p.notes for p in self.scope) else TOOLS[:1]})
            if method != "tools/call":
                return error(ident, -32601, "Method not found")
            name = params.get("name")
            if name not in ("search_library", "read_notes") or (name == "read_notes" and not any(p.notes for p in self.scope)):
                return error(ident, -32602, "Unknown tool")
        try:
            rows = assistant_scope.run_tool(self.scope, name, params.get("arguments", {}))
            content = {"content": [{"type": "text", "text": json.dumps(rows, ensure_ascii=False)}]}
        except (ValueError, OSError, sqlite3.Error):
            content = {"isError": True, "content": [{"type": "text", "text": "无法读取授权范围，请在书库中核对"}]}
        with _lock:
            return result(ident, content) if self.live() else reply(status=404)


def active():
    with _lock:
        return _active if _active and _active.live() else None


def open_connection(scope, minutes):
    global _active
    with _lock:
        if active():
            raise ValueError("已有授权连接，请先撤销")
        secret = secrets.token_urlsafe(32)
        conn = Connection(scope, secret, minutes)
        try:
            Thread(target=conn.serve, daemon=True, name="reader-mcp").start()
        except RuntimeError:
            conn.server.server_close()
            raise
        _active = conn
        return conn, secret


def revoke(ident):
    with _lock:
        if _active and _active.id == ident:
            _active.closed.set()


def shutdown(_reason):
    with _lock:
        if _active:
            _active.closed.set()
