"""Serve the verified original of an imported work."""
import hashlib
import os
import re

from flask import send_file
from server.state import _err_json


def open_original(path, sha256):
    """Return the same verified descriptor for download or conversion."""
    if os.path.islink(path) or not os.path.isfile(path):
        raise FileNotFoundError("导入原文件已缺失，可从原始文件或备份取回")
    stream = open(path, "rb")
    try:
        digest = hashlib.sha256()
        while chunk := stream.read(256 * 1024):
            digest.update(chunk)
        if digest.hexdigest() != sha256:
            raise ValueError("原文件内容与导入时不一致，请检查备份")
        stream.seek(0)
        return stream
    except BaseException:
        stream.close()
        raise


def original_file(path, sha256, filename, mimetype):
    try:
        stream = open_original(path, sha256)
    except FileNotFoundError:
        return _err_json("导入原文件已缺失，可从原始文件或备份取回", 404)
    except ValueError as exc:
        return _err_json(str(exc), 409)
    try:
        name = os.path.basename(filename.replace("\\", "/"))
        name = re.sub(r'[\x00-\x1f\x7f]', '_', name) or "book"
        response = send_file(stream, as_attachment=True, download_name=name,
                             mimetype=mimetype)
        response.content_length = os.fstat(stream.fileno()).st_size
        response.call_on_close(stream.close)
        return response
    except BaseException:
        stream.close()
        raise
