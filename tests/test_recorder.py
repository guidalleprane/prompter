"""Recorder (24-bit WAV) + TakeLog (EDL/CSV markers) + the retake hook.

Run directly: uv run python tests/test_recorder.py
"""

import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from prompter.matcher import ScriptMatcher, tokenize
from prompter.recorder import Recorder, TakeLog, timecode


@dataclass
class W:
    text: str
    start: float
    end: float


def check(name, cond):
    print(f"[{'ok' if cond else 'FAILED'}] {name}")
    return cond


def main():
    results = []
    tmp = Path(tempfile.mkdtemp(prefix="prompter-rec-"))

    results.append(check("timecode 2.5s @24 -> 00:00:02:12", timecode(2.5, 24) == "00:00:02:12"))
    results.append(check("timecode 1h offset", timecode(0.0, 24, 1) == "01:00:00:00"))
    results.append(check("timecode 61s @30 -> 00:01:01:00", timecode(61.0, 30) == "00:01:01:00"))

    rate = 48000
    rec = Recorder(tmp / "take.wav", rate)
    rec.start()
    t = np.linspace(0, 1, rate, endpoint=False)
    tone = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    for i in range(0, rate, 2400):  # 50 ms blocks, 1 s total
        rec.feed(tone[i:i + 2400])
    rec.stop()
    rec.join(timeout=3.0)
    with wave.open(str(tmp / "take.wav"), "rb") as wf:
        results.append(check(
            f"wav: {wf.getframerate()} Hz, {wf.getsampwidth() * 8}-bit, {wf.getnframes()} frames",
            wf.getframerate() == rate and wf.getsampwidth() == 3
            and wf.getnframes() == rate and wf.getnchannels() == 1))
        raw = np.frombuffer(wf.readframes(rate), dtype=np.uint8).reshape(-1, 3)
        i32 = np.zeros(len(raw), dtype=np.int32)
        i32 |= raw[:, 0].astype(np.int32) | (raw[:, 1].astype(np.int32) << 8) \
            | (raw[:, 2].astype(np.int32) << 16)
        i32[i32 >= 1 << 23] -= 1 << 24
        peak = np.max(np.abs(i32)) / 8388607.0
        results.append(check(f"wav peak survives the 24-bit round trip (~0.5, got {peak:.3f})",
                             abs(peak - 0.5) < 0.01))

    log = TakeLog(t0=100.0)
    log.add(102.5, "retake", "lorem ipsum dolor")
    log.add(110.0, "goback", "ut enim ad minim")
    log.add(115.0, "clip")
    log.add(115.4, "clip")   # <1 s after the previous one: deduplicated
    log.add(117.0, "clip")
    n = log.export(tmp / "take", fps=24)
    results.append(check(f"export: {n} events (clip deduplicated)", n == 4))

    csv_text = (tmp / "take.csv").read_text(encoding="utf-8-sig")
    results.append(check("csv has the retake at 2.5s with its excerpt",
                         "2.500" in csv_text and "lorem ipsum dolor" in csv_text))
    edl = (tmp / "take.edl").read_text(encoding="utf-8")
    results.append(check("edl: 1h-offset timecode and per-type colors",
                         "01:00:02:12" in edl and "ResolveColorRed" in edl
                         and "ResolveColorPurple" in edl and "FCM: NON-DROP FRAME" in edl))

    text = (Path(__file__).parent.parent / "roteiros" / "lorem.md").read_text(encoding="utf-8")
    toks = tokenize(text)
    m = ScriptMatcher(text)
    jumps = []
    m.on_jump = lambda at, idx: jumps.append((at, idx))
    clock = [0.0]

    def feed_one(word):
        clock[0] += 0.38
        m.feed([W(word, clock[0] - 0.38, clock[0])])

    for i in range(25):
        feed_one(toks[i])
    clock[0] += 1.4  # pause: "I slipped, let me redo it"
    for i in range(12, 20):
        feed_one(toks[i])
    results.append(check(
        f"retake detected once, back to ~12 (got {jumps})",
        len(jumps) == 1 and 10 <= jumps[0][1] <= 16 and 8.0 < jumps[0][0] < clock[0]))

    if not all(results):
        raise SystemExit(1)
    print("all scenarios passed")


if __name__ == "__main__":
    main()
