"""Prepare the optional desktop speech runtime and verified multilingual Tiny model."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
import venv

REVISION = "d90ca5fe260221311c53c58e660288d3deb8d356"
FILES = {
    "config.json": (2249, "a73a28cdfe1c43ccc7202fa333d1f89c202477271407ae9a7f19afa52039cac8"),
    "tokenizer.json": (2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    "vocabulary.txt": (459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
    "model.bin": (75538270, "dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1"),
}


def install_file(target, size, digest):
    if target.is_file() and target.stat().st_size == size:
        with target.open("rb") as src:
            if hashlib.file_digest(src, "sha256").hexdigest() == digest:
                return
    url = f"https://huggingface.co/Systran/faster-whisper-tiny/resolve/{REVISION}/{target.name}"
    with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        pending = Path(temp.name)
    try:
        actual = hashlib.sha256()
        with urlopen(url, timeout=45) as src, pending.open("wb") as out:
            while chunk := src.read(256 * 1024):
                if out.tell() + len(chunk) > size:
                    raise ValueError("模型文件超过预期长度")
                out.write(chunk)
                actual.update(chunk)
        if pending.stat().st_size != size or actual.hexdigest() != digest:
            raise ValueError("模型文件校验失败，请重试安装")
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)


def main():
    root = Path(os.environ.get("WR_AUDIO_ALIGN_HOME") or Path.home() / ".webnovel-rules" / "audio-alignment")
    runtime = root / "faster-whisper-1.2.1"
    python = runtime / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.EnvBuilder(with_pip=True).create(runtime)
    check = [str(python), "-I", "-c", "from importlib.metadata import version; import faster_whisper; "
             "raise SystemExit(version('faster-whisper') != '1.2.1')"]
    if subprocess.run(check, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        subprocess.run([str(python), "-m", "pip", "install", "faster-whisper==1.2.1"], check=True)
        subprocess.run(check, check=True)
    model = root / "tiny"
    model.mkdir(parents=True, exist_ok=True)
    for name, (size, digest) in FILES.items():
        install_file(model / name, size, digest)
    print("本地语音模型已就绪，刷新录音配对页即可使用。")


if __name__ == "__main__":
    main()
