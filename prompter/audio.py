"""Mic capture via WASAPI shared (coexists with a DAW running ASIO)."""

import sys
import threading
from collections import deque

import numpy as np
import sounddevice as sd
import soxr

SAMPLE_RATE = 16000  # what Whisper consumes; derived from the native stream by resampling
MAX_BUFFER_S = 30.0
CLIP_LEVEL = 0.985   # block peak above this = ADC clipping


def list_input_devices() -> list[dict]:
    devices = []
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            api = sd.query_hostapis(dev["hostapi"])["name"]
            devices.append({"index": i, "name": dev["name"], "hostapi": api})
    return devices


class MicCapture:
    """Mono float32 16 kHz ring buffer with an absolute sample counter."""

    def __init__(self, device: int | None = None, block_ms: int = 50):
        self.device = device
        self.block_ms = block_ms
        self._lock = threading.Lock()
        self._buffer = np.zeros(0, dtype=np.float32)
        self.total_samples = 0
        self._stream: sd.InputStream | None = None
        self._resampler: soxr.ResampleStream | None = None
        self.capture_rate = SAMPLE_RATE  # actual stream rate (native when possible)
        self.device_index: int | None = None
        self.device_name = ""
        self.level = 0.0    # recent RMS (decaying), for the view's VU
        self.peak = 0.0     # recent peak (decaying), for the meter
        self.clip_at: float | None = None  # last clipping instant (16 k clock)
        self.tap = None     # callback(native-rate float32 block) — recording
        # (t, rms, peak) per block, so calibration can measure recent windows
        self.stats: deque = deque(maxlen=600)

    def _callback(self, indata, frames, time_info, status):
        raw = indata.mean(axis=1) if indata.shape[1] > 1 else indata[:, 0].copy()
        tap = self.tap
        if tap is not None:
            tap(raw.copy())  # full quality, before any resampling
        rms = float(np.sqrt(np.mean(raw**2))) if len(raw) else 0.0
        pk = float(np.max(np.abs(raw))) if len(raw) else 0.0
        self.level = max(rms, self.level * 0.75)
        self.peak = max(pk, self.peak * 0.6)
        mono = raw
        if self._resampler is not None:
            mono = self._resampler.resample_chunk(mono)
        with self._lock:
            if len(mono):
                self._buffer = np.concatenate([self._buffer, mono])
                self.total_samples += len(mono)
                max_n = int(MAX_BUFFER_S * SAMPLE_RATE)
                if len(self._buffer) > max_n:
                    self._buffer = self._buffer[-max_n:]
            now = self.total_samples / SAMPLE_RATE
        if pk >= CLIP_LEVEL:
            self.clip_at = now
        self.stats.append((now, rms, pk))

    def stats_since(self, t0: float) -> dict:
        """Mean RMS and peak (dBFS) of the blocks since t0 — for calibration."""
        pts = [(r, p) for (t, r, p) in list(self.stats) if t >= t0]
        if not pts:
            return {"rms_db": -120.0, "peak_db": -120.0}
        rms = float(np.sqrt(np.mean([r * r for r, _ in pts])))
        peak = max(p for _, p in pts)
        def db(x):
            return round(20 * float(np.log10(max(x, 1e-6))), 1)
        return {"rms_db": db(rms), "peak_db": db(peak)}

    def _candidates(self) -> list[int]:
        if self.device is not None:
            if isinstance(self.device, str) and not self.device.isdigit():
                # search by name (e.g. "hyperx"), WASAPI first — numeric
                # indices change across boots, names don't
                needle = self.device.lower()
                hits = [d for d in list_input_devices() if needle in d["name"].lower()]
                hits.sort(key=lambda d: 0 if "WASAPI" in d["hostapi"] else 1)
                if not hits:
                    raise RuntimeError(f"no audio input matching '{self.device}'")
                return [d["index"] for d in hits]
            return [int(self.device)]
        order = []
        default_in = sd.default.device[0]
        if default_in is not None and default_in >= 0:
            order.append(default_in)
        # then every input, WASAPI first (not every enumerated device opens —
        # RDP sessions create ghost inputs)
        inputs = list_input_devices()
        inputs.sort(key=lambda d: 0 if "WASAPI" in d["hostapi"] else 1)
        order += [d["index"] for d in inputs if d["index"] not in order]
        if not order:
            raise RuntimeError("no audio input devices found")
        return order

    def _open(self, device: int) -> sd.InputStream:
        """Try the native format first; fall back until something opens."""
        dev = sd.query_devices(device)
        api = sd.query_hostapis(dev["hostapi"])["name"]
        # WasapiSettings is only valid for WASAPI devices; other host APIs
        # (WDM-KS, MME...) make PortAudio reject the extra_settings.
        extra = sd.WasapiSettings(auto_convert=True) if sys.platform == "win32" and "WASAPI" in api else None

        native_rate = int(dev["default_samplerate"] or 48000)
        native_ch = max(1, min(2, dev["max_input_channels"]))
        attempts = [
            (native_rate, 1),          # native first: full-quality recording
            (native_rate, native_ch),  # WDM-KS sometimes demands the native channel count
            (SAMPLE_RATE, 1),          # last resort: ASR fine, recording stuck at 16 k
        ]
        last_exc = None
        for rate, ch in attempts:
            try:
                stream = sd.InputStream(
                    samplerate=rate,
                    channels=ch,
                    dtype="float32",
                    blocksize=int(rate * self.block_ms / 1000),
                    device=device,
                    callback=self._callback,
                    extra_settings=extra,
                )
                stream.start()
                self.capture_rate = rate
                self._resampler = (
                    soxr.ResampleStream(rate, SAMPLE_RATE, 1, dtype="float32")
                    if rate != SAMPLE_RATE
                    else None
                )
                return stream
            except sd.PortAudioError as exc:
                last_exc = exc
        raise last_exc

    def start(self):
        errors = []
        for device in self._candidates():
            try:
                self._stream = self._open(device)
            except sd.PortAudioError as exc:
                errors.append(f"[{device}] {exc}")
                continue
            dev = sd.query_devices(device)
            api = sd.query_hostapis(dev["hostapi"])["name"]
            self.device_index = device
            self.device_name = dev["name"]
            rate = int(self._stream.samplerate)
            conv = "" if rate == SAMPLE_RATE else f", resampling {rate}->{SAMPLE_RATE}"
            print(f"[audio] capturing from [{device}] {dev['name']} ({api}{conv})")
            return
        raise RuntimeError("no audio input could be opened: " + "; ".join(errors))

    def switch(self, device):
        """Switch inputs LIVE; the clock (total_samples) keeps counting, so
        ASR, markers and the view notice nothing but the new signal."""
        old_stream, old_device = self._stream, self.device
        self.device = device
        self._stream = None
        if old_stream:
            old_stream.stop()
            old_stream.close()
        try:
            self.start()
        except Exception:
            self.device = old_device  # try to fall back to the previous input
            self.start()
            raise

    def stop(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def read_window(self, seconds: float) -> tuple[np.ndarray, int]:
        """Last `seconds` of audio + absolute index of the final sample."""
        with self._lock:
            audio = self._buffer.copy()
            end = self.total_samples
        n = int(seconds * SAMPLE_RATE)
        return audio[-n:], end
