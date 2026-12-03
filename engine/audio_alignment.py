"""Make reviewable paragraph suggestions from timed words in the selected recording."""
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore
import unicodedata

from .novel_audio_pair import Failure
from .config import IS_MOBILE

_worker = BoundedSemaphore(1)
FORMAT = "reader-audio-draft-v1"
MAX_INTERVAL_MS = 30 * 60 * 1000


def units(text):
    # Match CJK text without requiring spaces; retain word boundaries in Latin scripts.
    text = unicodedata.normalize("NFKC", text).casefold()
    if re.search(r"[\u3400-\u9fff]", text):
        from .han_display import converter
        text = converter("t2s")(text)
    return re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]|[^\W_\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+",
                      text)


def suggest(paragraphs, words):
    text, spoken, owners, spans = [], [], [], []
    for row in paragraphs:
        start = len(text)
        text.extend(units(row["text"]))
        spans.append((start, len(text)))
    for index, word in enumerate(words):
        tokens = units(word["text"])
        spoken.extend(tokens)
        owners.extend([index] * len(tokens))
    if len(text) + len(spoken) > 100_000:
        raise Failure("本次正文或录音过长，请缩短所选范围", 413)
    matches = {}
    for block in SequenceMatcher(None, text, spoken, autojunk=len(spoken) > 2000).get_matching_blocks():
        for i in range(block.size):
            matches[block.a + i] = block.b + i
    # A skipped paragraph may have claimed a common word ("the", "的") from
    # the next spoken line. Reclaim contiguous edges only from unanchored rows.
    anchored = {i for start, end in spans
                if end > start and sum(i in matches for i in range(start, end)) >= (end - start) / 2
                for i in range(start, end) if i in matches}
    occupied = {matches[i] for i in anchored}
    for start, end in spans:
        anchors = [i for i in range(start, end) if i in anchored]
        if not anchors:
            continue
        for boundary, limit, step in ((anchors[0], start - 1, -1), (anchors[-1], end, 1)):
            j = matches[boundary]
            for i in range(boundary + step, limit, step):
                j += step
                if j < 0 or j >= len(spoken) or j in occupied or text[i] != spoken[j]:
                    break
                matches[i] = j
                occupied.add(j)
    repeated = Counter(tuple(text[start:end]) for start, end in spans)
    rows = []
    for paragraph, (start, end) in zip(paragraphs, spans):
        mapped = [matches[i] for i in range(start, end) if i in matches]
        reason = "未找到可靠对应，请核对是否漏读"
        window = {}
        if mapped and len(mapped) >= (end - start) / 2:
            first, last = owners[mapped[0]], owners[mapped[-1]]
            left_missing = next(i for i in range(start, end) if i in matches) - start
            right_missing = end - 1 - next(i for i in range(end-1, start-1, -1) if i in matches)
            # A short misheard prefix/suffix can share the same utterance ("码"/"马").
            # Extend the listening window without counting the word as a text match.
            for missing, position, step in ((left_missing, mapped[0], -1), (right_missing, mapped[-1], 1)):
                if not 0 < missing <= 2:
                    continue
                for _ in range(missing):
                    neighbor = position + step
                    if not 0 <= neighbor < len(spoken) or neighbor in occupied:
                        break
                    prev, nex = sorted((owners[position], owners[neighbor]))
                    if words[nex]["start_ms"] - words[prev]["end_ms"] > 250:
                        break
                    if words[owners[neighbor]]["end_ms"] - words[owners[neighbor]]["start_ms"] > 650:
                        break
                    occupied.add(neighbor)
                    first, last = min(first, owners[neighbor]), max(last, owners[neighbor])
                    position = neighbor
            window = dict(start_ms=words[first]["start_ms"], end_ms=words[last]["end_ms"])
            if repeated[tuple(text[start:end])] > 1:
                reason = "原文重复，请试听确认位置"
            elif any(words[i]["start_ms"] - words[i-1]["end_ms"] > 2000 for i in range(first + 1, last + 1)):
                reason = "段内有长停顿，请试听边界"
            elif (len(mapped) / (end - start) < 0.8 or len(mapped) / (mapped[-1] - mapped[0] + 1) < 0.8
                  or min(words[owners[i]]["confidence"] for i in mapped) < 0.45
                  or start not in matches or end - 1 not in matches):
                reason = "部分词句未对上，请试听边界"
            else:
                reason = ""
        rows.append(dict(**paragraph, **window, reason=reason))
    return rows


def runtime_root():
    return Path(os.environ.get("WR_AUDIO_ALIGN_HOME") or Path.home() / ".webnovel-rules" / "audio-alignment")


def worker_python():
    override = os.environ.get("WR_AUDIO_ALIGN_PYTHON")
    managed = runtime_root() / "faster-whisper-1.2.1" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return override or (str(managed) if managed.is_file() else sys.executable)


def model_directory():
    if not IS_MOBILE:
        root = Path(os.environ.get("WR_AUDIO_ALIGN_MODEL") or runtime_root() / "tiny").expanduser()
        if all((root / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")):
            return root.resolve()
    return None


def fingerprint(path):
    try:
        st = path.stat()
    except OSError as exc:
        raise Failure("原录音已移走，请重新选择", 409) from exc
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@lru_cache(maxsize=16)
def _digest(path, file_revision):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify_track(path, expected):
    before = fingerprint(path)
    try:
        digest = _digest(path, before)
    except OSError as exc:
        raise Failure("原录音无法读回，请重新选择", 409) from exc
    if digest != expected or before != fingerprint(path):
        raise Failure("录音内容已变化，请重新导入并核对", 409)
    return before


def generate(page, track, path, start, end):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= track["duration_ms"]:
        raise Failure("请选择音轨内的有效起止范围")
    if end - start > MAX_INTERVAL_MS:
        raise Failure("每次可分析 30 分钟录音，请分段选择")
    model = model_directory()
    if model is None:
        raise Failure("生成草稿需要在桌面配置本地语音模型，也可导入已生成的草稿。", 503)
    if not _worker.acquire(blocking=False):
        raise Failure("本机正在分析另一段录音，请稍后再试", 409)
    try:
        original = verify_track(path, track["id"])
        command = [worker_python(), "-I",
                   str(Path(__file__).with_name("audio_alignment_worker.py")), str(model), str(path),
                   "mp3" if track["format"] == "mp3" else "mov", str(start), str(end)]
        result = subprocess.run(command, capture_output=True, timeout=600, check=True,
                                env={**os.environ, "HF_HUB_OFFLINE": "1"})
        words = json.loads(result.stdout)
        if original != fingerprint(path):
            raise Failure("分析期间录音已变化，请重新导入并核对", 409)
    except Failure:
        raise
    except subprocess.TimeoutExpired as exc:
        raise Failure("分析超时，请缩短录音范围", 503) from exc
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        raise Failure("本机识别失败，请检查 faster-whisper、本地模型和所选录音", 503) from exc
    finally:
        _worker.release()
    return dict(format=FORMAT, edition=page["edition"], revision=page["revision"], chapter_url=page["chapter_url"],
                track_id=track["id"], start_ms=start, end_ms=end, rows=suggest(page["paragraphs"], words))
