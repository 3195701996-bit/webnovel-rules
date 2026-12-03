"""Offline desktop worker. Its interpreter owns the optional speech model dependencies."""
import json
import sys

RATE = 16000


def read_interval(path, audio_format, start_ms, end_ms):
    import av
    import numpy as np
    from fractions import Fraction

    offset = start_ms * RATE // 1000
    pcm = np.zeros((end_ms - start_ms) * RATE // 1000, dtype=np.float32)
    last = 0
    with open(path, "rb") as source, av.open(source, format=audio_format,
            options={"enable_drefs": "0", "protocol_whitelist": "file"}) as container:
        stream = container.streams.audio[0]
        origin = (stream.start_time or 0) * stream.time_base
        if start_ms > 1000:
            container.seek(int((origin + Fraction(start_ms - 1000, 1000)) / stream.time_base),
                           stream=stream, backward=True)
        resample = av.AudioResampler(format="flt", layout="mono", rate=RATE)

        def copy(frame):
            nonlocal last
            if frame.pts is None:
                raise ValueError("audio clock unavailable")
            left = round((frame.pts * frame.time_base - origin) * RATE) - offset
            lo, hi = max(left, 0), min(left + frame.samples, pcm.size)
            if hi > lo:
                pcm[lo:hi] = frame.to_ndarray()[0, lo-left:hi-left]
                last = max(hi, last)

        for original in container.decode(stream):
            if original.time is not None and original.time - float(origin) > end_ms / 1000 + 1:
                break
            for frame in resample.resample(original):
                copy(frame)
        for frame in resample.resample(None):
            copy(frame)
    if not last:
        raise ValueError("empty interval")
    return pcm[:last]


def refine_pause_edges(words, samples, origin):
    """Snap only utterance edges near sustained quiet, leaving continuous speech to ASR."""
    import numpy as np

    width = RATE // 100
    frames = samples[:len(samples) // width * width].reshape(-1, width)
    if len(frames) < 3 or not words:
        return
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    noise = np.percentile(rms, 15)
    active = np.flatnonzero(rms > max(0.003, noise * 3))
    if not len(active):
        return
    groups = np.split(active, np.flatnonzero(np.diff(active) >= 20) + 1)
    starts = [origin + int(group[0]) * 10 for group in groups if len(group) >= 5]
    ends = [origin + (int(group[-1]) + 1) * 10 for group in groups if len(group) >= 5]
    # Some recognizers assign the two sides of a quiet gap exactly the same
    # timestamp. Trim each boundary to the audible side even in that case.
    gaps = [(a, b) for a, b in zip(ends, starts[1:]) if b - a >= 300]
    gap_index = 0
    for word in words:
        while gap_index < len(gaps) and gaps[gap_index][1] < word["start_ms"]:
            gap_index += 1
        for gap in range(gap_index, len(gaps)):
            left, right = gaps[gap]
            if left >= word["end_ms"]:
                break
            if word["start_ms"] <= left < word["end_ms"] <= right and left > word["start_ms"]:
                word["end_ms"] = left
            if left <= word["start_ms"] < right < word["end_ms"]:
                word["start_ms"] = right
    for index, word in enumerate(words):
        start, stop = word["start_ms"], word["end_ms"]
        previous = words[index - 1]["end_ms"] if index else origin
        following = words[index + 1]["start_ms"] if index + 1 < len(words) else origin + len(samples) * 1000 // RATE
        if index == 0 or start - previous >= 350:
            near = [t for t in starts if previous <= t < stop and abs(t - start) <= 550]
            if near:
                word["start_ms"] = min(near, key=lambda t: abs(t - start))
        if index == len(words) - 1 or following - stop >= 350:
            near = [t for t in ends if word["start_ms"] < t <= following and abs(t - stop) <= 550]
            if near:
                word["end_ms"] = min(near, key=lambda t: abs(t - stop))


def transcribe(model_dir, path, audio_format, start_ms, end_ms):
    from faster_whisper import WhisperModel

    samples = read_interval(path, audio_format, start_ms, end_ms)
    model = WhisperModel(model_dir, device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
    segments, _ = model.transcribe(samples, word_timestamps=True, vad_filter=True,
                                   condition_on_previous_text=False, beam_size=3)
    words = [dict(text=word.word, start_ms=max(start_ms, start_ms + round(word.start * 1000)),
                 end_ms=min(end_ms, start_ms + round(word.end * 1000)), confidence=word.probability)
            for segment in segments for word in (segment.words or []) if word.end > word.start]
    refine_pause_edges(words, samples, start_ms)
    return words


if __name__ == "__main__":
    print(json.dumps(transcribe(*sys.argv[1:4], int(sys.argv[4]), int(sys.argv[5])), ensure_ascii=False))
