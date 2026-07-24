"""Gravação do take em WAV + marcadores de retake/clip sincronizados.

O WAV e os marcadores nascem do mesmo relógio de captura (mesmo processo,
mesmo contador de samples), então os tempos batem por construção — sem
claquete e sem alinhamento manual na edição.
"""

import csv
import queue
import threading
import wave
from pathlib import Path

import numpy as np

CLIP_DEDUPE_S = 1.0  # clips em rajada viram um marcador só

# cores dos marcadores no Resolve, por tipo de evento
COLORS = {
    "retake": "ResolveColorRed",
    "volta": "ResolveColorYellow",
    "clip": "ResolveColorPurple",
}


class Recorder(threading.Thread):
    """Escreve blocos float32 mono (rate nativo) em WAV 24-bit.

    O callback de áudio só enfileira; o disco é tocado nesta thread.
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
                # 24-bit LE = os 3 bytes menos significativos do int32 LE
                wf.writeframes(i32.view("u1").reshape(-1, 4)[:, :3].tobytes())
                self.frames += len(block)
        finally:
            wf.close()


def timecode(t: float, fps: int, offset_h: int = 0) -> str:
    f = int(round(t * fps))
    s, ff = divmod(f, fps)
    return f"{offset_h + s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}:{ff:02d}"


class TakeLog:
    """Eventos do take (retake, volta comandada, clip) em segundos do WAV."""

    def __init__(self, t0: float):
        self.t0 = t0  # relógio de captura no instante em que o WAV começou
        self.events: list[tuple[float, str, str]] = []

    def add(self, t_abs: float, kind: str, text: str = ""):
        t = max(0.0, t_abs - self.t0)
        if kind == "clip":
            last = next((e[0] for e in reversed(self.events) if e[1] == "clip"), None)
            if last is not None and t - last < CLIP_DEDUPE_S:
                return
        self.events.append((t, kind, text))

    def export(self, base: Path, fps: int = 24) -> int:
        """Escreve base.csv (genérico/Premiere) e base.edl (Resolve). Retorna nº de eventos."""
        events = sorted(self.events)
        base = Path(base)

        with open(base.with_suffix(".csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["tempo_s", "timecode", "tipo", "trecho"])
            for t, kind, text in events:
                w.writerow([f"{t:.3f}", timecode(t, fps), kind, text])

        # EDL CMX3600 com marcadores: Timeline > Import > Timeline Markers from EDL
        # no Resolve, com o WAV colocado em 01:00:00:00 na timeline
        lines = [f"TITLE: {base.name}", "FCM: NON-DROP FRAME", ""]
        for i, (t, kind, text) in enumerate(events, 1):
            tin, tout = timecode(t, fps, 1), timecode(t + 1.0 / fps, fps, 1)
            label = f"{kind}: {text}".rstrip(": ")
            lines.append(f"{i:03d}  001      V     C        {tin} {tout} {tin} {tout}")
            lines.append(f" |C:{COLORS.get(kind, 'ResolveColorBlue')} |M:{label} |D:1")
            lines.append("")
        base.with_suffix(".edl").write_text("\n".join(lines), encoding="utf-8")

        return len(events)
