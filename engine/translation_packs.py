"""Verified local translation model files, independent of the HTTP service lifecycle."""
from functools import cache, lru_cache
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

CDN = "https://firefox-settings-attachments.cdn.mozilla.net/"


@cache
def manifest():
    return json.loads((Path(__file__).with_name("translation_models.json")).read_text("utf-8"))


def local_file(root, asset):
    return Path(root) / "translation-models" / asset["hash"]


@lru_cache(maxsize=32)
def file_digest(path, fingerprint):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ready(root, asset):
    path = local_file(root, asset)
    try:
        st = path.stat()
        return st.st_size == asset["size"] and file_digest(path, (st.st_ino, st.st_ctime_ns)) == asset["hash"]
    except FileNotFoundError:
        return False


def install_asset(root, asset):
    if ready(root, asset):
        return
    destination = local_file(root, asset)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as out:
        pending = Path(out.name)
    try:
        with requests.get(CDN + asset["location"], stream=True, timeout=(10, 45), allow_redirects=False) as res:
            if res.status_code != 200:
                raise ValueError("下载服务未返回语言包")
            digest = hashlib.sha256()
            with pending.open("wb") as out:
                for chunk in res.iter_content(256 * 1024):
                    if out.tell() + len(chunk) > asset["size"]:
                        raise ValueError("语言包超过预期长度")
                    digest.update(chunk)
                    out.write(chunk)
            if pending.stat().st_size != asset["size"] or digest.hexdigest() != asset["hash"]:
                raise ValueError("语言包校验失败")
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)


def inventory(root):
    return {pair: {"ready": all(ready(root, a) for a in assets.values()),
                   "bytes": sum(a["size"] for a in assets.values()), "parts": list(assets)}
            for pair, assets in manifest().items()}


def install(root, pair):
    for asset in manifest()[pair].values():
        install_asset(root, asset)


def verified_path(root, pair, part):
    asset = manifest().get(pair, {}).get(part)
    return str(local_file(root, asset)) if asset and ready(root, asset) else ""
