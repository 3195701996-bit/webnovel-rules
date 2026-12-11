"""Bounded, seekable reads for remote archive indexes and selected members."""
from io import RawIOBase
from contextlib import contextmanager

from .private_dav import DavError, blocks, strong_tag

MAX_INDEX = 8 << 20
MAX_PAGE = 48 << 20
MAX_ARCHIVE = 1 << 30


class RemoteFile(RawIOBase):
    def __init__(self, size, read_at, *, chunk_size=64 << 10):
        if type(size) is not int or not 0 < size <= MAX_ARCHIVE:
            raise DavError("远端画册体积无效或超过 1 GiB", 413)
        self.size, self._read_at, self._position = size, read_at, 0
        if type(chunk_size) is not int or not 0 < chunk_size <= 4 << 20:
            raise ValueError("Invalid remote read chunk size")
        self.chunk_size = chunk_size
        self.max_read = MAX_INDEX
        self.remaining = 2 * MAX_INDEX + MAX_PAGE + (1 << 20)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        self._checkClosed()
        return self._position

    def seek(self, offset, whence=0):
        self._checkClosed()
        if whence not in (0, 1, 2):
            raise ValueError("Invalid seek origin")
        position = offset + (0 if whence == 0 else self._position if whence == 1 else self.size)
        if not 0 <= position <= self.size:
            raise DavError("画册索引指向文件范围外", 422)
        self._position = position
        return position

    def read(self, size=-1):
        self._checkClosed()
        if size < -1:
            raise ValueError("Invalid read size")
        length = self.size - self._position if size == -1 else min(size, self.size - self._position)
        if length > self.max_read or length > self.remaining:
            raise DavError("远端画册索引或所选页面超过读取上限", 413)
        result = bytearray()
        while len(result) < length:
            amount = min(self.chunk_size, length - len(result))
            data = self._read_at(self._position, amount)
            if not isinstance(data, bytes) or not 0 < len(data) <= amount:
                raise DavError("远端画册读取不完整，请刷新后重试", 409)
            result.extend(data)
            self._position += len(data)
            self.remaining -= len(data)
        return bytes(result)

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)


def range_header(byte_range):
    if (not isinstance(byte_range, tuple) or len(byte_range) != 2
            or any(type(n) is not int for n in byte_range)
            or not 0 <= byte_range[0] <= byte_range[1] < MAX_ARCHIVE):
        raise DavError("远端画册读取范围无效")
    return f"bytes={byte_range[0]}-{byte_range[1]}"


@contextmanager
def http_random(client, path, etag, size, monitor=None):
    """Never consume a whole-file 200 response when the origin ignores Range."""
    if not etag or strong_tag(etag) != etag:
        raise DavError("逐页阅读需要可核对的文件版本，请刷新目录", 409)

    def read_at(offset, length):
        last = offset + length - 1
        with client.request("GET", path, etag, monitor, byte_range=(offset, last)) as response:
            if response.status == 416:
                raise DavError("画册长度已变化，请刷新目录后重新打开", 409)
            if response.status != 206:
                raise DavError("此服务不支持按页读取，可返回目录取回整本", 409)
            if (response.getheader("Content-Range") != f"bytes {offset}-{last}/{size}"
                    or response.getheader("ETag") != etag):
                raise DavError("画册范围或版本不一致，请刷新目录后重新打开", 409)
            if response.getheader("Content-Length") not in (None, str(length)):
                raise DavError("画册范围响应长度不一致", 502)
            data = b"".join(blocks(response, length, 25))
            if len(data) != length:
                raise DavError("画册范围读取不完整，请重试", 502)
            return data

    # A selected image uses at most one HTTP request per MiB, rather than one
    # round-trip per 64 KiB. Socket cancellation still covers each response body.
    with RemoteFile(size, read_at, chunk_size=1 << 20) as stream:
        yield stream
