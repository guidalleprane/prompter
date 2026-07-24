"""Sliding-window ASR with local agreement.

Re-transcribes the last ~6 s on every tick (~150 ms). A word is *confirmed*
once it shows up with the same text and ~same timestamp in two consecutive
passes AND ends before the window's edge (the model may still change its
mind about the tail).
"""

import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path


def _add_nvidia_dll_dirs():
    """The nvidia-* wheels install cublas/cudnn DLLs outside PATH.

    add_dll_directory alone is not enough: ctranslate2 loads cublas/cudnn at
    runtime via LoadLibrary, which uses the classic search order — they must
    be on PATH. (Model load works without this; the first transcription with
    actual speech is what breaks.)
    """
    if sys.platform != "win32":
        return
    import site

    candidates = site.getsitepackages() + [site.getusersitepackages()]
    for sp in candidates:
        nvidia = Path(sp) / "nvidia"
        if nvidia.is_dir():
            for bin_dir in nvidia.glob("*/bin"):
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


_add_nvidia_dll_dirs()

from faster_whisper import WhisperModel  # noqa: E402

from .audio import SAMPLE_RATE, MicCapture  # noqa: E402


@dataclass
class HeardWord:
    text: str
    start: float  # absolute seconds since capture started
    end: float


# the window's last word may still be revised when more audio arrives
# (0.30 + 0.12 tick: validated by measurement — 0.63 s median had headroom)
TAIL_GUARD_S = 0.30


class StreamingASR(threading.Thread):
    def __init__(
        self,
        mic: MicCapture,
        on_words,  # callback(list[HeardWord]) — called from the ASR thread
        model_size: str = "large-v3-turbo",
        language: str = "pt",
        tick_s: float = 0.12,
        window_s: float = 6.0,
        tail_guard_s: float = TAIL_GUARD_S,
        compute_type: str = "float16",
        on_soft=None,  # callback(list[HeardWord]) — not-yet-confirmed tail
    ):
        super().__init__(daemon=True, name="asr")
        self.mic = mic
        self.on_words = on_words
        self.on_soft = on_soft
        self.model_size = model_size
        self.language = language
        self.tick_s = tick_s
        self.window_s = window_s
        self.tail_guard_s = tail_guard_s
        self.compute_type = compute_type

        self.device_used = "?"
        self._quit = threading.Event()
        self._confirmed_until = 0.0
        self._prev_pass: list[HeardWord] = []
        # spoken-word-end -> confirmation latency (audio clock)
        self._lags: deque = deque(maxlen=200)
        self._lag_since_report = 0

    def stop(self):
        self._quit.set()

    def _load_model(self) -> WhisperModel:
        try:
            model = WhisperModel(self.model_size, device="cuda", compute_type=self.compute_type)
            self.device_used = f"cuda/{self.compute_type}"
            return model
        except Exception as exc:  # no usable CUDA → CPU still works, slower
            print(f"[asr] CUDA unavailable ({exc}); using CPU int8")
            model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
            self.device_used = "cpu/int8"
            return model

    def run(self):
        model = self._load_model()
        # warmup: the first real transcription compiles kernels (>20 s cold
        # on a new GPU) — better to pay that now than on the user's first line
        import numpy as np

        noise = (0.05 * np.random.default_rng(0).standard_normal(SAMPLE_RATE)).astype("float32")
        list(model.transcribe(noise, language=self.language, beam_size=1, vad_filter=False)[0])
        print(f"[asr] model {self.model_size} ready on {self.device_used}")

        errors = 0
        while not self._quit.is_set():
            t0 = time.monotonic()
            try:
                self._pass_once(model)
                errors = 0
            except Exception as exc:
                # one bad pass must not take the whole prompter down
                errors += 1
                print(f"[asr] pass failed ({exc}); continuing")
                if errors >= 5:
                    print("[asr] 5 errors in a row — reloading the model")
                    model = self._load_model()
                    errors = 0
            elapsed = time.monotonic() - t0
            time.sleep(max(0.0, self.tick_s - elapsed))

    def _pass_once(self, model: WhisperModel):
        audio, end_sample = self.mic.read_window(self.window_s)
        if len(audio) < SAMPLE_RATE // 2:
            return
        window_end_abs = end_sample / SAMPLE_RATE
        window_start_abs = (end_sample - len(audio)) / SAMPLE_RATE

        segments, _info = model.transcribe(
            audio,
            language=self.language,
            beam_size=1,
            word_timestamps=True,
            condition_on_previous_text=False,
            vad_filter=True,
        )
        words = [
            HeardWord(w.word.strip(), window_start_abs + w.start, window_start_abs + w.end)
            for seg in segments
            for w in (seg.words or [])
            if w.word.strip()
        ]

        new_confirmed = []
        for w in words:
            if w.end > window_end_abs - self.tail_guard_s:
                break  # unstable tail — wait for more audio
            if w.start < self._confirmed_until - 0.05:
                continue  # already emitted by a previous pass
            if self._appeared_in_prev(w):
                new_confirmed.append(w)
            else:
                break  # agreement is a prefix: stop at the first mismatch

        self._prev_pass = words
        if new_confirmed:
            self._confirmed_until = new_confirmed[-1].end
            now_abs = self.mic.total_samples / SAMPLE_RATE
            for w in new_confirmed:
                self._lags.append(now_abs - w.end)
            self._lag_since_report += len(new_confirmed)
            if self._lag_since_report >= 25:
                self._lag_since_report = 0
                ls = sorted(self._lags)
                print(f"[lat] confirm: median {ls[len(ls) // 2]:.2f}s | "
                      f"p95 {ls[int(len(ls) * 0.95)]:.2f}s | "
                      f"min {ls[0]:.2f}s (n={len(ls)})")
            self.on_words(new_confirmed)
        if self.on_soft is not None:
            # still-unstable tail (past the confirmed prefix): feeds the
            # view's speculative scrolling, which self-corrects on revision
            soft = [w for w in words if w.end > self._confirmed_until]
            if soft:
                self.on_soft(soft)

    def _appeared_in_prev(self, w: HeardWord) -> bool:
        for p in self._prev_pass:
            if abs(p.start - w.start) < 0.4 and p.text.lower() == w.text.lower():
                return True
        return False
