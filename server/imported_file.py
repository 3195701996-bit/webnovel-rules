"""Serve the verified original of an imported work."""
import hashlib
import os
import re

from flask import send_file
from server.state import _err_json


def original_file(path, sha256, filename, mimetype):
    if os.path.islink(path) or not os.path.isfile(path):
        return _err_json("导入原文件已缺失，可从原始文件或备份取回", 404)
    stream = open(path, "rb")
    try:
        digest = hashlib.sha256()
        while chunk := stream.read(256 * 1024):
            digest.update(chunk)
        if digest.hexdigest() != sha256:
            stream.close()
            return _err_json("原文件内容与导入时不一致，请检查备份", 409)
        size = stream.tell()
        stream.seek(0)
        name = os.path.basename(filename.replace("\\", "/"))
        name = re.sub(r'[\x00-\x1f\x7f]', '_', name) or "book"
        response = send_file(stream, as_attachment=True, download_name=name,
                             mimetype=mimetype)
        response.content_length = size
        response.call_on_close(stream.close)
        return response
    except BaseException:
        stream.close()
        raise
