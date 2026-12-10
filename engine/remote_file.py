"""Bounded, seekable reads for remote archive indexes and selected members."""
from io import RawIOBase

from .private_dav import DavError

MAX_INDEX = 8 << 20
MAX_PAGE = 48 << 20
MAX_ARCHIVE = 1 << 30


class RemoteFile(RawIOBase):
    def __init__(self, size, read_at):
        if type(size) is not int or not 0 < size <= MAX_ARCHIVE:
            raise DavError("远端画册体积无效或超过 1 GiB", 413)
        self.size, self._read_at, self._position = size, read_at, 0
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
            amount = min(64 << 10, length - len(result))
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
