"""Make the spoken local-QA sample with macOS say and the offline worker's PyAV."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave

import av
import numpy as np

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
parser.add_argument("--chinese", action="store_true")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
sentences = (["夜里的港湾亮起了灯光。", "码头上的铜钟响了两次。", "渔船穿过了石桥。", "我们收起地图，沿着小路回到灯塔。"]
             if args.chinese else ["The harbor lights are shining across the quiet water.", "The brass bell rings twice.",
                                   "The clouds gather above the old stone bridge.", "We fold the blue map and return to the lighthouse."])
voice = "Tingting" if args.chinese else "Samantha"
pieces, boundaries = [], []
with TemporaryDirectory() as tmp:
    recordings = {}
    for index in (0, 1, 3):
        path = Path(tmp) / f"{index}.wav"
        subprocess.run(["say", "-v", voice, "-r", "155", "--file-format=WAVE", "--data-format=LEI16@16000",
                        "-o", str(path), sentences[index]], check=True)
        with wave.open(str(path)) as f:
            assert f.getframerate() == 16000 and f.getnchannels() == 1
            audio = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2")
        active = np.flatnonzero(np.abs(audio.astype(int)) > 160)
        recordings[index] = audio[active[0]:active[-1] + 1]
    for pause, index in ((.6, 0), (.7, 1), (5.3, 1), (1.2, 3)):
        pieces.append(np.zeros(round(pause * 16000), dtype=np.int16))
        start = sum(len(p) for p in pieces)
        pieces.append(recordings[index])
        boundaries.append([round(start / 16), round((start + len(recordings[index])) / 16)])
pieces.append(np.zeros(8000, dtype=np.int16))
samples = np.concatenate(pieces)
with av.open(str(args.output / "survey.mp3"), "w", format="mp3") as output:
    stream = output.add_stream("libmp3lame", rate=16000)
    stream.layout = "mono"
    stream.bit_rate = 48000
    for n in range(0, len(samples), 8192):
        frame = av.AudioFrame.from_ndarray(samples[n:n+8192].reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = 16000
        for packet in stream.encode(frame):
            output.mux(packet)
    for packet in stream.encode(None):
        output.mux(packet)
(args.output / "bounds.json").write_text(json.dumps(boundaries))
text = "第一章 港湾\n" + "\n".join(sentences[i] for i in (0, 1, 2, 1, 3))
(args.output / "测绘录音校对.txt").write_text(text, encoding="utf-8")
