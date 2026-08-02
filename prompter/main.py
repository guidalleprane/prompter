"""The prompter server: audio + ASR + matcher + web view over the LAN."""

import argparse
import asyncio
import json
import re
import socket
import time
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from rapidfuzz import fuzz

from .audio import SAMPLE_RATE, MicCapture, list_input_devices
from .asr import StreamingASR
from .commands import CommandDetector
from .locales import DEFAULT as DEFAULT_LOCALE, LOCALES
from .matcher import ScriptMatcher, normalize
from .recorder import Recorder, TakeLog
from .terminal_qr import print_startup_view

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
SCRIPTS_DIR = ROOT / "roteiros"
REC_DIR = ROOT / "gravacoes"

app = FastAPI(title="prompter")


class Hub:
    """Global state: the active matcher + connected WebSocket clients."""

    def __init__(self):
        self.matcher: ScriptMatcher | None = None
        self.paused = False
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.asr: StreamingASR | None = None
        self.mic: MicCapture | None = None
        self.detector: CommandDetector | None = None
        self.asr_device = "no audio"
        self.script_name: str | None = None
        self.recorder: Recorder | None = None
        self.takelog: TakeLog | None = None
        self.rec_base: Path | None = None
        self.fps = 24
        self.language = DEFAULT_LOCALE
        self._last_soft = -1
        # words spoken BEFORE a reposition (seek/command) still arrive ~1 s
        # later due to ASR latency; without discarding them they match the
        # old passage and undo the user's manual adjustment
        self.ignore_before = 0.0

    def _audio_now(self) -> float:
        return self.mic.total_samples / SAMPLE_RATE if self.mic else 0.0

    def _snippet(self, idx: int) -> str:
        m = self.matcher
        return " ".join(m.tokens[idx:idx + 6]) if m else ""

    def _load_script(self, name: str) -> bool:
        for ext in (".md", ".txt"):
            path = SCRIPTS_DIR / (name + ext)
            if path.is_file() and path.resolve().parent == SCRIPTS_DIR.resolve():
                self.matcher = ScriptMatcher(path.read_text(encoding="utf-8"))
                self.matcher.on_jump = self._on_retake
                self.script_name = name
                self.paused = False
                self._seek_grace()
                return True
        return False

    def _voice_script(self, action: str):
        """Script switch by voice: cycles, or fuzzy-matches the spoken name."""
        files = sorted(p.stem for p in
                       list(SCRIPTS_DIR.glob("*.md")) + list(SCRIPTS_DIR.glob("*.txt")))
        if not files:
            return
        if action in ("script_next", "script_prev"):
            step = 1 if action == "script_next" else -1
            cur = files.index(self.script_name) if self.script_name in files else -step
            name = files[(cur + step) % len(files)]
        else:
            query = "".join(normalize(w) for w in action.split(":", 1)[1].split())
            best, best_score = None, 0.0
            for f in files:
                fn = "".join(normalize(w) for w in re.split(r"[-_\s]+", f) if w)
                score = fuzz.partial_ratio(query, fn) if fn else 0.0
                if score > best_score:
                    best, best_score = f, score
            if best is None or best_score < 65:
                print(f"[voice] no script matching '{action.split(':', 1)[1]}'")
                return
            name = best
        if self._load_script(name):
            print(f"[voice] script: {name}")
            asyncio.ensure_future(self.broadcast({"type": "script", "name": name}))
            asyncio.ensure_future(self.broadcast(self.matcher.status()))

    def _on_retake(self, at: float, idx: int):
        """Matcher hook: a long accepted go-back = retake detected."""
        if self.takelog:
            self.takelog.add(at, "retake", self._snippet(idx))

    def _log_goback(self, idx: int):
        if self.takelog:
            self.takelog.add(self._audio_now(), "goback", self._snippet(idx))

    def _rec_start(self):
        if self.recorder or self.mic is None:
            return
        REC_DIR.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        self.rec_base = REC_DIR / f"{self.script_name or 'take'}-{stamp}"
        rec = Recorder(self.rec_base.with_suffix(".wav"), self.mic.capture_rate)
        rec.start()
        self.takelog = TakeLog(t0=self._audio_now())
        self.recorder = rec
        self.mic.tap = rec.feed
        print(f"[rec] recording {self.rec_base.name}.wav ({self.mic.capture_rate} Hz)")
        asyncio.ensure_future(self.broadcast({"type": "rec", "on": True}))

    def _rec_stop(self):
        if not self.recorder:
            return
        self.mic.tap = None
        dur = self._audio_now() - self.takelog.t0
        self.recorder.stop()
        self.recorder.join(timeout=2.0)  # drains the queue, closes the WAV header
        n = self.takelog.export(self.rec_base, fps=self.fps)
        print(f"[rec] saved {self.rec_base.name}.wav ({dur:.1f}s) + "
              f"{n} marker(s) to .edl/.csv")
        asyncio.ensure_future(self.broadcast(
            {"type": "rec", "on": False, "file": self.rec_base.name,
             "markers": n, "dur": round(dur, 1)}))
        self.recorder = None
        self.takelog = None

    def _seek_grace(self):
        if self.mic:
            self.ignore_before = self.mic.total_samples / SAMPLE_RATE

    # --- called from the ASR thread ---
    def on_words(self, words):
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(self._handle_words, words)

    def on_soft(self, words):
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(self._handle_soft, words)

    def _handle_soft(self, words):
        """Unconfirmed tail → speculative cursor, for the view's scrolling only."""
        if self.matcher is None or self.paused:
            return
        words = [w for w in words if w.end > self.ignore_before]
        if not words:
            return
        soft = self.matcher.probe([w.text for w in words])
        if soft is not None and soft != self._last_soft:
            self._last_soft = soft
            asyncio.ensure_future(self.broadcast({"type": "soft", "cursor": soft}))

    def _handle_words(self, words):
        if self.matcher is None:
            return
        words = [w for w in words if w.end > self.ignore_before]
        if not words:
            return
        # voice commands first — they work even while paused ("resume")
        if self.detector:
            actions, words = self.detector.feed(words)
            for action in actions:
                self._exec_command(action)
            if self.detector.has_pending and self.loop:
                # silence after a partial command: resolve on a timer (a bit
                # above WORD_WAIT_S so an in-flight word can land first)
                self.loop.call_later(0.9, self._poll_detector)
        if self.paused or not words:
            return
        status = self.matcher.feed(words)
        heard = {"type": "heard", "words": [w.text for w in words]}
        asyncio.ensure_future(self.broadcast(status))
        asyncio.ensure_future(self.broadcast(heard))

    def _poll_detector(self):
        if self.detector:
            action = self.detector.poll()
            if action:
                self._exec_command(action)

    def _exec_command(self, action: str):
        if action == "rec_start":
            self._rec_start()
            return
        if action == "rec_stop":
            self._rec_stop()
            return
        if action.startswith("script"):
            self._voice_script(action)
            return
        m = self.matcher
        if m is None:
            return
        if action.startswith("font_") or action in (
                "fullscreen", "autoscroll", "mirror_h", "mirror_v",
                "speed_up", "speed_down", "calibrate"):
            # VIEW state (font, fullscreen); just relayed to the screens
            print(f"[voice] command: {action}")
            asyncio.ensure_future(self.broadcast({"type": "command", "action": action}))
            return
        if action == "back_sentence":
            m.back_sentence()
        elif action == "back_paragraph":
            m.back_paragraph()
        elif action == "back_sentence_prev":
            m.prev_sentence()
        elif action == "back_paragraph_prev":
            m.prev_paragraph()
        elif action == "top":
            m.seek(0)
        elif action == "fwd_paragraph":
            m.fwd_paragraph()
        elif action == "fwd_sentence":
            m.fwd_sentence()
        elif action == "end":
            m.to_end()
        elif action == "pause":
            self.paused = True
        elif action == "resume":
            self.paused = False
            m.last_match_at = time.monotonic()
            m.state = "tracking"
        if action != "pause":
            self._seek_grace()
        if action in ("back_sentence", "back_paragraph", "back_sentence_prev",
                      "back_paragraph_prev", "top"):
            self._log_goback(m.cursor)
        print(f"[voice] command: {action} (cursor={m.cursor})")
        status = m.status()
        if self.paused:
            status["state"] = "paused"
        asyncio.ensure_future(self.broadcast({"type": "command", "action": action}))
        asyncio.ensure_future(self.broadcast(status))

    async def broadcast(self, msg: dict):
        dead = []
        # copy: a client connecting during an await would mutate the set
        # mid-iteration and kill the broadcast for everyone
        for ws in list(self.clients):
            try:
                await ws.send_text(json.dumps(msg))
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


hub = Hub()


@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/scripts")
async def scripts():
    files = sorted(SCRIPTS_DIR.glob("*.md")) + sorted(SCRIPTS_DIR.glob("*.txt"))
    return [f.stem for f in files]


@app.get("/api/scripts/{name}")
async def script_content(name: str):
    for ext in (".md", ".txt"):
        path = SCRIPTS_DIR / (name + ext)
        if path.is_file() and path.resolve().parent == SCRIPTS_DIR.resolve():
            return JSONResponse({"name": name, "text": path.read_text(encoding="utf-8")})
    return JSONResponse({"error": "script not found"}, status_code=404)


@app.get("/api/status")
async def status():
    return {
        "asr_device": hub.asr.device_used if hub.asr else hub.asr_device,
        "mic": hub.mic.device_name if hub.mic else None,
        "script": hub.matcher is not None,
        "paused": hub.paused,
        "language": hub.language,
    }


def _pretty_device(name: str) -> str:
    """Windows device names can carry driver junk and line breaks."""
    name = re.sub(r"\s+", " ", name).strip()
    m = re.search(r";\(([^()]+)\)\)$", name)
    if m and "@System32" in name:
        return f"{m.group(1)} (Bluetooth)"
    return name


@app.get("/api/devices")
async def devices():
    """Audio inputs for the view's picker (WASAPI; the rest are echoes)."""
    devs = list_input_devices()
    out = [d for d in devs if "WASAPI" in d["hostapi"]] or devs
    cur = hub.mic.device_index if hub.mic else None
    if cur is not None and all(d["index"] != cur for d in out):
        out = [d for d in devs if d["index"] == cur] + out
    out = [{**d, "name": _pretty_device(d["name"])} for d in out]
    return {"current": cur, "devices": out}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    hub.clients.add(ws)
    if hub.matcher:
        await ws.send_text(json.dumps(hub.matcher.status()))
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            await handle_command(ws, msg)
    except WebSocketDisconnect:
        hub.clients.discard(ws)


async def handle_command(ws: WebSocket, msg: dict):
    t = msg.get("type")
    if t == "load":
        if hub._load_script(str(msg.get("name", ""))):
            await hub.broadcast(hub.matcher.status())
    elif t == "seek" and hub.matcher:
        old = hub.matcher.cursor
        hub.matcher.seek(int(msg.get("index", 0)))
        if hub.matcher.cursor < old - 5:
            # dragging backwards while recording = manual retake
            hub._log_goback(hub.matcher.cursor)
        hub._seek_grace()
        await hub.broadcast(hub.matcher.status())
    elif t == "rec_start":
        hub._rec_start()
    elif t == "rec_stop":
        hub._rec_stop()
    elif t == "set_device" and hub.mic:
        if hub.recorder:
            # a code, not a phrase: the view translates it (err_rec_active)
            await ws.send_text(json.dumps(
                {"type": "device", "error": "rec_active"}))
            return
        try:
            hub.mic.switch(int(msg.get("index", -1)))
            # remember the choice across boots (by name: indices change)
            (ROOT / ".mic").write_text(hub.mic.device_name, encoding="utf-8")
            await hub.broadcast({"type": "device", "name": hub.mic.device_name,
                                 "index": hub.mic.device_index})
        except Exception as exc:
            await ws.send_text(json.dumps({"type": "device", "error": str(exc)}))
    elif t == "calibrate" and hub.mic:
        stage = str(msg.get("stage", "noise"))
        start = hub._audio_now()
        await asyncio.sleep(3.0 if stage == "noise" else 6.0)
        stats = hub.mic.stats_since(start)
        await ws.send_text(json.dumps({"type": "calib", "stage": stage, **stats}))
    elif t == "pause":
        hub.paused = True
        if hub.matcher:
            s = hub.matcher.status()
            s["state"] = "paused"
            await hub.broadcast(s)
    elif t == "resume":
        hub.paused = False
        if hub.matcher:
            hub.matcher.last_match_at = time.monotonic()
            hub._seek_grace()
            await hub.broadcast(hub.matcher.status())


async def level_loop():
    """The view's meter: mic level/peak + clip + recording time."""
    while True:
        await asyncio.sleep(0.2)
        if hub.mic is None:
            continue
        now = hub._audio_now()
        clip = hub.mic.clip_at is not None and now - hub.mic.clip_at < 0.8
        if clip and hub.takelog:
            hub.takelog.add(hub.mic.clip_at, "clip")
        if not hub.clients:
            continue
        msg = {"type": "level", "rms": round(hub.mic.level, 4),
               "peak": round(hub.mic.peak, 4), "clip": clip}
        if hub.takelog:
            msg["rec"] = round(now - hub.takelog.t0, 1)
        await hub.broadcast(msg)


async def watch_scripts():
    """Detects created/edited/removed scripts and notifies the views."""
    seen: dict | None = None
    while True:
        cur = {
            p.name: p.stat().st_mtime
            for p in list(SCRIPTS_DIR.glob("*.md")) + list(SCRIPTS_DIR.glob("*.txt"))
        }
        if seen is not None and cur != seen:
            changed = {n for n in cur if seen.get(n) != cur[n]} | (seen.keys() - cur.keys())
            await hub.broadcast(
                {"type": "scripts_changed", "names": sorted(Path(n).stem for n in changed)}
            )
        seen = cur
        await asyncio.sleep(2)


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def run():
    parser = argparse.ArgumentParser(description="Voice-following teleprompter")
    parser.add_argument("--device", default=None,
                        help="audio input: index or part of the name (e.g. hyperx, scarlett)")
    parser.add_argument("--list-devices", action="store_true", help="list audio inputs and exit")
    # Full repo id rather than the "large-v3-turbo" alias: faster-whisper still
    # maps that alias to mobiuslabsgmbh, an org Dropbox absorbed in Oct 2025,
    # so the alias only resolves through a Hugging Face redirect. These are
    # OpenAI's turbo weights converted to CTranslate2 (MIT).
    parser.add_argument("--model", default="dropbox-dash/faster-whisper-large-v3-turbo",
                        help="faster-whisper model: a size alias (tiny, medium, "
                             "large-v3) or a CTranslate2 repo id")
    parser.add_argument("--tail-guard", type=float, default=0.30,
                        help="seconds held back at the ASR window's edge (lower = "
                             "less latency, more revisions); validate with the [lat] log")
    parser.add_argument("--tick", type=float, default=0.12,
                        help="seconds between ASR passes")
    parser.add_argument("--compute", default="float16",
                        choices=["float16", "int8_float16", "int8"],
                        help="ctranslate2 compute_type (int8_float16 = faster passes)")
    parser.add_argument("--wake", default="prompter",
                        help="voice-command wake word ('' disables)")
    parser.add_argument("--language", "--lang", default=DEFAULT_LOCALE,
                        choices=sorted(LOCALES),
                        help="ASR and voice-command language")
    parser.add_argument("--port", type=int, default=8710)
    parser.add_argument("--fps", type=int, default=24,
                        help="video project fps (timecode of the .edl markers)")
    parser.add_argument("--no-audio", action="store_true", help="view only, no mic/ASR")
    args = parser.parse_args()
    hub.fps = args.fps
    hub.language = args.language

    if args.list_devices:
        for d in list_input_devices():
            print(f"  [{d['index']:>3}] {d['name']}  ({d['hostapi']})")
        return

    SCRIPTS_DIR.mkdir(exist_ok=True)
    if args.wake.strip():
        hub.detector = CommandDetector(args.wake, locale=args.language)

    @app.on_event("startup")
    async def _startup():
        hub.loop = asyncio.get_running_loop()
        asyncio.create_task(watch_scripts())
        if not args.no_audio:
            device = args.device
            saved = ROOT / ".mic"
            if device is None and saved.is_file():
                device = saved.read_text(encoding="utf-8").strip() or None
            try:
                mic = MicCapture(device=device)
                mic.start()
            except Exception as exc:
                if device is not None and args.device is None:
                    # the remembered mic is gone (USB unplugged?): use default
                    print(f"[audio] remembered input '{device}' unavailable; using default")
                    try:
                        mic = MicCapture(device=None)
                        mic.start()
                    except Exception as exc2:
                        print(f"[audio] capture unavailable ({exc2}); serving the view only.")
                        hub.asr_device = "no audio"
                        return
                else:
                    print(f"[audio] capture unavailable ({exc}); serving the view only."
                          " Use --list-devices / --device N.")
                    hub.asr_device = "no audio"
                    return
            asr = StreamingASR(mic, hub.on_words, model_size=args.model,
                               language=LOCALES[args.language].asr_language,
                               tick_s=args.tick, tail_guard_s=args.tail_guard,
                               compute_type=args.compute, on_soft=hub.on_soft)
            asr.start()
            hub.asr = asr
            hub.mic = mic
            asyncio.create_task(level_loop())
            app.state.mic, app.state.asr = mic, asr

    print_startup_view(f"http://{lan_ip()}:{args.port}")
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")


if __name__ == "__main__":
    run()
