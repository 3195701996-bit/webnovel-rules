"""Read one owner-selected SMB 3 namespace without global sessions or referrals.

Paths are bounded in the SMB namespace, not the server's underlying filesystem:
a server may expose Unix links as ordinary files without reporting a reparse tag.
"""
from contextlib import contextmanager, nullcontext, suppress
import hashlib
import ipaddress
import json
import re
import time
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from . import private_dav as dav

FORMATS = dav.FORMATS | {".pdf"}


def segments(value):
    result = dav.segments(value)
    for name in result:
        if name[-1] in " ." or any(c in '<>:"|*' for c in name):
            raise dav.DavError("SMB 目录名或文件名含不支持的字符")
    return result


def address(value):
    if not isinstance(value, str) or len(value) > 4096 or value != value.strip() or any(
            not c.isprintable() or c in "\\?#" for c in value):
        raise dav.DavError("请输入 smb://主机/共享名/目录")
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        port = url.port or 445
        if url.scheme != "smb" or not host or url.username is not None or url.password is not None or url.port == 0:
            raise ValueError()
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if not re.fullmatch(r"[a-zA-Z0-9.-]+", host):
                raise ValueError()
        if "%" in host or "//" in url.path or re.search(r"%(?![0-9a-fA-F]{2})", url.path):
            raise ValueError()
        path = segments([unquote(p, errors="strict") for p in url.path.strip("/").split("/")])
        if not path:
            raise ValueError()
        return host, port, path[0], path[1:]
    except (ValueError, UnicodeError):
        raise dav.DavError("SMB 地址无效，请分开填写共享地址和凭据") from None


def version(size, written, changed, index):
    # This is an SMB metadata revision, not a content digest. The open handle
    # denies concurrent writers; a server which resets metadata can evade it.
    data = [size, written.isoformat(), changed.isoformat(), index]
    return '"' + hashlib.sha256(json.dumps(data).encode()).hexdigest() + '"'


class _Body:
    chunked = False

    def __init__(self, opened, tag):
        self.opened, self.offset, self.size, self.tag = opened, 0, opened.end_of_file, tag

    def getheader(self, name, default=None):
        return {"content-length": str(self.size), "content-type": "application/octet-stream",
                "etag": self.tag}.get(name.lower(), default)

    def read1(self, length):
        if self.offset >= self.size:
            return b""
        data = self.opened.read(self.offset, min(length, self.size - self.offset, 64 << 10))
        self.offset += len(data)
        return data


class Directory:
    formats = FORMATS
    path_parts = staticmethod(segments)

    def __init__(self, url, username, password):
        self.host, self.port, self.share, self.root = address(url)
        if not all(isinstance(s, str) and 0 < len(s) <= 1024 and s.isprintable() for s in (username, password)):
            raise dav.DavError("请填写有效的 SMB 账号和密码")
        self.username, self.password = username, password

    @contextmanager
    def _connection(self, monitor=None):
        try:
            from smbprotocol.connection import Connection, Dialects
            from smbprotocol.exceptions import SMBException, SMBResponseException
            from smbprotocol.session import Session
            from smbprotocol.tree import TreeConnect
            from .smb_ntlm import prepare
        except ImportError:
            raise dav.DavError("当前运行环境缺少 SMB 依赖，请安装 smbprotocol", 503) from None

        class BoundedConnection(Connection):
            def receive(self, request, wait=True, timeout=None, resolve_symlinks=False):
                return super().receive(request, wait=wait, timeout=8 if timeout is None else min(8, timeout),
                                       resolve_symlinks=False)

        connection = BoundedConnection(uuid4(), self.host, self.port, require_signing=True)
        try:
            prepare()
            connection.connect(timeout=8)
            with monitor(connection.transport._sock) if monitor else nullcontext():
                if connection.dialect < Dialects.SMB_3_0_0:
                    raise dav.DavError("此位置需要支持加密的 SMB 3 服务，不会降级到 SMB 1/2", 409)
                session = Session(connection, username=self.username, password=self.password,
                                  require_encryption=True, auth_protocol="ntlm")
                session.connect()
                tree = TreeConnect(session, "\\\\" + self.host + "\\" + self.share)
                tree.connect()
                yield tree
        except SMBResponseException as exc:
            if exc.status in (0xC0000022, 0xC000006D, 0xC000006A, 0xC0000071, 0xC0000224):
                raise dav.DavError("SMB 拒绝访问，请检查账号、密码和读取权限", 403) from None
            if exc.status in (0xC0000034, 0xC000003A, 0xC00000CC):
                raise dav.DavError("SMB 文件或共享已不存在，请刷新目录", 404) from None
            if exc.status in (0xC0000043, 0x8000002D):
                raise dav.DavError("SMB 文件正在修改或属于链接，请刷新后重选", 409) from None
            raise dav.DavError("SMB 请求未完成，请核对共享目录后重试", 502) from None
        except (SMBException, OSError):
            raise dav.DavError("SMB 连接或加密协商失败，请检查地址后重试", 502) from None
        finally:
            if connection.transport is not None:
                # Dedicated transport: closing it releases this request's handles
                # without sending more blocking protocol work during cancellation.
                with suppress(SMBException, OSError):
                    connection.disconnect(close=False)

    @staticmethod
    def _open(tree, path, folder):
        from smbprotocol.file_info import FileAttributes
        from smbprotocol.open import (Open, ImpersonationLevel, FilePipePrinterAccessMask,
                                      CreateDisposition, CreateOptions, ShareAccess)
        handle = Open(tree, "\\".join(path))
        handle.create(ImpersonationLevel.Impersonation, FilePipePrinterAccessMask.GENERIC_READ,
                      FileAttributes.FILE_ATTRIBUTE_DIRECTORY if folder else FileAttributes.FILE_ATTRIBUTE_NORMAL,
                      ShareAccess.FILE_SHARE_READ, CreateDisposition.FILE_OPEN,
                      CreateOptions.FILE_OPEN_REPARSE_POINT |
                      (CreateOptions.FILE_DIRECTORY_FILE if folder else CreateOptions.FILE_NON_DIRECTORY_FILE))
        if handle.file_attributes & FileAttributes.FILE_ATTRIBUTE_REPARSE_POINT:
            raise dav.DavError("SMB 不读取服务器标明的链接或重解析目录", 409)
        return handle

    def _walk(self, tree, path, folder):
        complete = [*self.root, *segments(path)]
        parent = self._open(tree, [], True)
        for n in range(1, len(complete) + 1):
            parent = self._open(tree, complete[:n], folder if n == len(complete) else True)
        return parent

    def page(self, path, cursor):
        if cursor != "":
            raise dav.DavError("SMB 目录没有后续分页，请刷新当前目录")
        rows, count, deadline = {}, 0, time.monotonic() + 25
        with self._connection() as tree:
            from smbprotocol.exceptions import NoMoreFiles
            from smbprotocol.file_info import FileInformationClass, FileAttributes
            handle = self._walk(tree, path, True)
            while True:
                if time.monotonic() > deadline:
                    raise dav.DavError("SMB 目录读取超时，请缩小目录范围", 504)
                try:
                    items = handle.query_directory("*", FileInformationClass.FILE_ID_FULL_DIRECTORY_INFORMATION)
                except NoMoreFiles:
                    break
                if not items:
                    break
                for item in items:
                    try:
                        name = item["file_name"].get_value().decode("utf-16-le")
                    except UnicodeError:
                        raise dav.DavError("SMB 返回了无法解码的文件名", 502) from None
                    if name in (".", ".."):
                        continue
                    count += 1
                    if count > 2000:
                        raise dav.DavError("SMB 目录超过 2000 项，请选择更小的子目录", 413)
                    try:
                        segments([name])
                    except dav.DavError:
                        continue
                    flags = item["file_attributes"].get_value()
                    if flags & FileAttributes.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    folder = bool(flags & FileAttributes.FILE_ATTRIBUTE_DIRECTORY)
                    if not folder and dav.extension(name) not in self.formats:
                        continue
                    if name in rows:
                        raise dav.DavError("SMB 清单存在重复文件名，请刷新目录", 502)
                    tag = "" if folder else version(*(item[k].get_value() for k in
                            ("end_of_file", "last_write_time", "change_time", "file_id")))
                    rows[name] = dict(name=name, folder=folder, size=None if folder else item["end_of_file"].get_value(), etag=tag)
        return {"items": sorted(rows.values(), key=lambda r: (not r["folder"], r["name"].casefold()))}

    @contextmanager
    def open_random(self, path, etag, size, monitor=None):
        from .remote_file import RemoteFile
        if not etag or etag != dav.strong_tag(etag):
            raise dav.DavError("逐页读取需要已核对的文件版本，请刷新目录", 409)
        with self.request("GET", path, etag, monitor) as body:
            if body.size != size:
                raise dav.DavError("远端画册长度已变化，请刷新目录", 409)
            with RemoteFile(size, body.opened.read) as stream:
                yield stream

    @contextmanager
    def request(self, method, path, etag="", monitor=None):
        if method != "GET" or not path:
            raise dav.DavError("请选择一个 SMB 文件")
        with self._connection(monitor) as tree:
            from smbprotocol.file_info import FileInternalInformation
            from smbprotocol.open import SMB2QueryInfoRequest, SMB2QueryInfoResponse
            opened = self._walk(tree, path, False)
            info = FileInternalInformation()
            query = SMB2QueryInfoRequest()
            query["info_type"], query["file_info_class"] = info.INFO_TYPE, info.INFO_CLASS
            query["output_buffer_length"], query["file_id"] = len(info), opened.file_id
            sent = tree.session.connection.send(query, tree.session.session_id, tree.tree_connect_id)
            reply = tree.session.connection.receive(sent)
            result = SMB2QueryInfoResponse()
            result.unpack(reply["data"].get_value())
            index = result.parse_buffer(FileInternalInformation)["index_number"].get_value()
            tag = version(opened.end_of_file, opened.last_write_time, opened.change_time, index)
            if etag and tag != etag:
                raise dav.DavError("SMB 文件版本已变化，请刷新目录后重选", 409)
            yield _Body(opened, tag)
