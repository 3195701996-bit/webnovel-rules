"""Chapter-sized local speech exports. Only verified, atomically published tracks are downloadable."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from engine import audiobook_media, novel_locations as loc
from engine.app_utils import atomic_write
from engine.novel_annotations import edition_id
from engine.reading_time import image_markers


def voices():
    if sys.platform != "darwin" or not all(os.access(p, os.X_OK) for p in ("/usr/bin/say", "/usr/bin/afconvert")):
        return [], "当前主机没有可用的离线导出声音。首版支持 macOS 系统声音。"
    try:
        from mutagen.mp4 import MP4  # noqa: F401
    except ImportError:
        return [], "离线导出所需的音频标签组件尚未安装，请更新桌面依赖。"
    try:
        listing = subprocess.run(["/usr/bin/say", "-v", "?"], check=True, capture_output=True,
                                 encoding="utf-8", timeout=10).stdout
    except (OSError, UnicodeError, subprocess.SubprocessError):
        listing = ""
    found = {}
    for line in listing.splitlines():
        match = re.match(r"^(.+?)\s+([a-z]{2,3}_[A-Z]{2})\s+#", line)
        if match:
            name, locale = match.groups()
            found[name] = {"name": name, "locale": locale}
    return sorted(found.values(), key=lambda v: (not v["locale"].startswith("zh_"), v["name"])), (
        "" if found else "没有检测到本机声音。请先在 macOS 辅助功能中安装声音，再重新打开。")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _local_text(directory, chapters, index, catalog):
    page = loc.local_chapter(directory, chapters, index, urls=catalog)
    if not page:
        raise loc.LocationError(f"第 {index} 章缺少可唯一定位的本地正文。", 409)
    chapter, lines = page
    markers = image_markers(chapters[index - 1])
    text = "\n".join(line for line in lines if line not in markers)
    if not text or len(text) > 200_000:
        raise loc.LocationError(f"第 {index} 章没有可朗读正文或超过单章 20 万字。")
    return chapter["name"], text


def selection(directory, saved, edition, urls, voice):
    chapters = saved["chapters"]
    if edition != edition_id(directory.name, saved):
        raise loc.LocationError("作品版本已变化，请重新选章。", 409)
    if not isinstance(urls, list) or not 1 <= len(urls) <= 24 or not all(isinstance(u, str) and u for u in urls):
        raise loc.LocationError("每次请选择 1 至 24 章。")
    chosen = set(urls)
    catalog = loc.chapter_urls(chapters)
    tracks = []
    for index, url in enumerate(catalog, 1):
        if url not in chosen:
            continue
        title, text = _local_text(directory, chapters, index, catalog)
        tracks.append(dict(index=index, url=url, title=title, text_revision=digest(text)))
    if len(tracks) != len(urls) or len(chosen) != len(urls):
        raise loc.LocationError("所选章节已缺失或重复，请重新选章。", 409)
    return dict(version=1, edition=edition, book=saved["book"].get("name") or directory.name, voice=voice, tracks=tracks)


def track_title(track):
    return f"{track['index']:04d} · {track['title']}"


def track_name(track):
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", track["title"]).strip(" .")
    return f"{track['index']:04d} · " + (title.encode()[:180].decode(errors="ignore") or "无题")


def current_text(directory, state, plan, track):
    chapters = state["chapters"]
    index = track["index"]
    catalog = loc.chapter_urls(chapters)
    if (edition_id(directory.name, state) != plan["edition"] or index > len(chapters)
            or catalog[index - 1] != track["url"]):
        raise loc.LocationError("目录已变化，请重新选章。", 409)
    title, text = _local_text(directory, chapters, index, catalog)
    if title == track["title"] and digest(text) == track["text_revision"]:
        return title + "\n" + text
    raise loc.LocationError("所选章节的本地正文已变化，请重新选章。", 409)


def _run(command, check):
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            while True:
                check()
                try:
                    result = process.wait(timeout=0.15)
                except subprocess.TimeoutExpired:
                    continue
                if result:
                    raise loc.LocationError("本机合成或编码失败，请检查已安装的声音和磁盘空间后重试。", 503)
                return
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def synthesize(staging, text, plan, track, check):
    from mutagen.mp4 import MP4

    source, pcm, audio = (staging / n for n in ("source.txt", "spoken.aiff", "track.m4b"))
    # Speech Manager treats double brackets as embedded commands. Read imported prose literally.
    source.write_text(text.replace("[[", "［［").replace("\x00", " "), encoding="utf-8")
    _run(["/usr/bin/say", "-v", plan["voice"], "-o", str(pcm), "-f", str(source)], check)
    _run(["/usr/bin/afconvert", "-f", "m4af", "-d", "aac", "-b", "64000", str(pcm), str(audio)], check)
    title = track_title(track)
    tags = MP4(audio)
    tags["\xa9nam"] = [title]
    tags["\xa9alb"] = [plan["book"]]
    tags["stik"] = [2]  # audiobook
    if track["index"] <= 65535:
        tags["trkn"] = [(track["index"], 0)]
    tags.save()
    actual, duration, _ = audiobook_media.inspect(audio, "m4b")
    if MP4(audio).get("\xa9nam") != [title] or not actual or duration <= 0:
        raise loc.LocationError("章节音轨回读失败，请重试。", 503)
    return audio


@contextmanager
def lock(directory, name, blocking=True):
    try:
        import fcntl
    except ImportError:
        raise loc.LocationError("此主机不支持离线语音导出。", 503)
    with (directory / name).open("a+b") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
        else:
            yield True


def begin(folder, plan):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock(folder, "control"):
        atomic_write(folder / "plan.json", plan)
        attempt = uuid.uuid4().hex
        atomic_write(folder / "attempt.json", attempt)
    return attempt


def check_attempt(folder, attempt):
    if not isinstance(attempt, str) or not attempt or attempt != json.loads((folder / "attempt.json").read_text()):
        raise loc.LocationError("本次生成已停止，可以继续未完成的章节。", 409)


def stop(folder, attempt):
    with lock(folder, "control"):
        check_attempt(folder, attempt)
        atomic_write(folder / "attempt.json", None)


def product(folder, track):
    return folder / f"{track['index']}.m4b"


def status(folder, plan):
    return [{"index": t["index"], "name": track_name(t) + ".m4b", "ready": product(folder, t).is_file()}
            for t in plan["tracks"]]


def advance(folder, plan, attempt, load_text):
    # One host synthesis at a time. Process death releases the lock. Orphan stages have
    # unique paths so surviving children can never write to a retry's files.
    with lock(folder.parent.parent, "synth.lock", blocking=False) as acquired:
        check_attempt(folder, attempt)
        if not acquired:
            return False
        for old in folder.glob("stage-*"):
            if old.is_dir() and not old.is_symlink():
                shutil.rmtree(old)
        track = next((t for t in plan["tracks"] if not product(folder, t).is_file()), None)
        if track:
            text = load_text(track)
            with TemporaryDirectory(dir=folder, prefix="stage-") as tmp:
                finished = synthesize(Path(tmp), text, plan, track, lambda: check_attempt(folder, attempt))
                with lock(folder, "control"):
                    check_attempt(folder, attempt)
                    with finished.open("rb") as stream:
                        os.fsync(stream.fileno())
                    os.replace(finished, product(folder, track))
        return True


def clear_book(root):
    if not root.is_dir():
        return
    with lock(root.parent, "synth.lock", blocking=False) as acquired:
        if not acquired:
            raise loc.LocationError("主机正在生成音频，请稍后清理。", 409)
        for manifest in root.glob("*/plan.json"):
            folder = manifest.parent
            if folder.is_symlink() or not re.fullmatch("[a-f0-9]{64}", folder.name):
                continue
            with lock(folder, "control"):
                plan = json.loads(manifest.read_text(encoding="utf-8"))
                if digest(plan) != folder.name:
                    continue
                atomic_write(folder / "attempt.json", None)
                for track in plan["tracks"]:
                    product(folder, track).unlink(missing_ok=True)
                for stage in folder.glob("stage-*"):
                    if stage.is_dir() and not stage.is_symlink():
                        shutil.rmtree(stage)
