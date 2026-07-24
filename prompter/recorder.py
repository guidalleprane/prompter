"""Take recording: 24-bit WAV + synchronized retake/clip markers.

The WAV and the markers are born from the same capture clock (same process,
same sample counter), so their times match by construction — no clapperboard
and no manual alignment in the edit.
"""

import csv
import queue
import threading
import wave
from pathlib import Path

import numpy as np

CLIP_DEDUPE_S = 1.0  # a burst of clips becomes a single marker

# Resolve marker colors, per event type
COLORS = {
    "retake": "ResolveColorRed",
    "goback": "ResolveColorYellow",
    "clip": "ResolveColorPurple",
}


class Recorder(threading.Thread):
    """Writes mono float32 blocks (native rate) to a 24-bit WAV.

    The audio callback only enqueues; the disk is touched on this thread.
    """

    def __init__(self, path: Path, rate: int):
        super().__init__(daemon=True, name="rec")
        self.path = Path(path)
        self.rate = rate
        self.frames = 0
        self._q: queue.Queue = queue.Queue()
        self._quit = threading.Event()

    def feed(self, block: np.ndarray):
        if not self._quit.is_set():
            self._q.put(block)

    def stop(self):
        self._quit.set()

    def run(self):
        wf = wave.open(str(self.path), "wb")
        wf.setnchannels(1)
        wf.setsampwidth(3)  # 24-bit
        wf.setframerate(self.rate)
        try:
            while not (self._quit.is_set() and self._q.empty()):
                try:
                    block = self._q.get(timeout=0.2)
                except queue.Empty:
                    continue
                i32 = (np.clip(block, -1.0, 1.0) * 8388607.0).astype("<i4")
                # 24-bit LE = the 3 least significant bytes of the LE int32
                wf.writeframes(i32.view("u1").reshape(-1, 4)[:, :3].tobytes())
                self.frames += len(block)
        finally:
            wf.close()


def timecode(t: float, fps: int, offset_h: int = 0) -> str:
    f = int(round(t * fps))
    s, ff = divmod(f, fps)
    return f"{offset_h + s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}:{ff:02d}"


class TakeLog:
    """Take events (retake, commanded go-back, clip) in WAV seconds."""

    def __init__(self, t0: float):
        self.t0 = t0  # capture clock at the instant the WAV started
        self.events: list[tuple[float, str, str]] = []

    def add(self, t_abs: float, kind: str, text: str = ""):
        t = max(0.0, t_abs - self.t0)
        if kind == "clip":
            last = next((e[0] for e in reversed(self.events) if e[1] == "clip"), None)
            if last is not None and t - last < CLIP_DEDUPE_S:
                return
        self.events.append((t, kind, text))

    def export(self, base: Path, fps: int = 24) -> int:
        """Writes base.csv (generic/Premiere) and base.edl (Resolve). Returns event count."""
        events = sorted(self.events)
        base = Path(base)

        with open(base.with_suffix(".csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["time_s", "timecode", "type", "excerpt"])
            for t, kind, text in events:
                w.writerow([f"{t:.3f}", timecode(t, fps), kind, text])

        # CMX3600 EDL with markers: Timeline > Import > Timeline Markers from
        # EDL in Resolve, with the WAV placed at 01:00:00:00 on the timeline
        lines = [f"TITLE: {base.name}", "FCM: NON-DROP FRAME", ""]
        for i, (t, kind, text) in enumerate(events, 1):
            tin, tout = timecode(t, fps, 1), timecode(t + 1.0 / fps, fps, 1)
            label = f"{kind}: {text}".rstrip(": ")
            lines.append(f"{i:03d}  001      V     C        {tin} {tout} {tin} {tout}")
            lines.append(f" |C:{COLORS.get(kind, 'ResolveColorBlue')} |M:{label} |D:1")
            lines.append("")
        base.with_suffix(".edl").write_text("\n".join(lines), encoding="utf-8")

        return len(events)
