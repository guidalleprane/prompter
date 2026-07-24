"""Servidor do prompter: áudio + ASR + matcher + view web na LAN."""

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

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
SCRIPTS_DIR = ROOT / "roteiros"
REC_DIR = ROOT / "gravacoes"

app = FastAPI(title="prompter")


class Hub:
    """Estado global: matcher ativo + clientes WebSocket conectados."""

    def __init__(self):
        self.matcher: ScriptMatcher | None = None
        self.paused = False
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.asr: StreamingASR | None = None
        self.mic: MicCapture | None = None
        self.detector: CommandDetector | None = None
        self.asr_device = "sem audio"
        self.script_name: str | None = None
        self.recorder: Recorder | None = None
        self.takelog: TakeLog | None = None
        self.rec_base: Path | None = None
        self.fps = 24
        self.language = DEFAULT_LOCALE
        self._last_soft = -1
        # palavras faladas ANTES de um reposicionamento (seek/comando) ainda
        # chegam ~1s depois pelo atraso do ASR; sem descartá-las, elas casam
        # com o trecho antigo e desfazem o ajuste manual do usuário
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
        """Troca de roteiro por voz: cicla ou casa o nome falado (fuzzy)."""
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
                print(f"[voz] roteiro nao encontrado pra '{action.split(':', 1)[1]}'")
                return
            name = best
        if self._load_script(name):
            print(f"[voz] roteiro: {name}")
            asyncio.ensure_future(self.broadcast({"type": "script", "name": name}))
            asyncio.ensure_future(self.broadcast(self.matcher.status()))

    def _on_retake(self, at: float, idx: int):
        """Hook do matcher: aceitou volta grande = retake detectado."""
        if self.takelog:
            self.takelog.add(at, "retake", self._snippet(idx))

    def _log_volta(self, idx: int):
        if self.takelog:
            self.takelog.add(self._audio_now(), "volta", self._snippet(idx))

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
        print(f"[rec] gravando {self.rec_base.name}.wav ({self.mic.capture_rate} Hz)")
        asyncio.ensure_future(self.broadcast({"type": "rec", "on": True}))

    def _rec_stop(self):
        if not self.recorder:
            return
        self.mic.tap = None
        dur = self._audio_now() - self.takelog.t0
        self.recorder.stop()
        self.recorder.join(timeout=2.0)  # drena a fila e fecha o header do WAV
        n = self.takelog.export(self.rec_base, fps=self.fps)
        print(f"[rec] salvo {self.rec_base.name}.wav ({dur:.1f}s) + "
              f"{n} marcador(es) em .edl/.csv")
        asyncio.ensure_future(self.broadcast(
            {"type": "rec", "on": False, "file": self.rec_base.name,
             "markers": n, "dur": round(dur, 1)}))
        self.recorder = None
        self.takelog = None

    def _seek_grace(self):
        if self.mic:
            self.ignore_before = self.mic.total_samples / SAMPLE_RATE

    # --- chamado da thread do ASR ---
    def on_words(self, words):
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(self._handle_words, words)

    def on_soft(self, words):
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(self._handle_soft, words)

    def _handle_soft(self, words):
        """Cauda não confirmada → cursor especulativo, só pra rolagem da view."""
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
        # comandos de voz primeiro — funcionam inclusive pausado ("prompter, segue")
        if self.detector:
            actions, words = self.detector.feed(words)
            for action in actions:
                self._exec_command(action)
            if self.detector.has_pending and self.loop:
                # silêncio depois de "prompter, volta": resolve por timer
                # (um pouco acima de WORD_WAIT_S pra palavra em voo chegar antes)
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
            # estado da VIEW (fonte, tela cheia); só repassa pras telas
            print(f"[voz] comando: {action}")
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
            self._log_volta(m.cursor)
        print(f"[voz] comando: {action} (cursor={m.cursor})")
        status = m.status()
        if self.paused:
            status["state"] = "paused"
        asyncio.ensure_future(self.broadcast({"type": "command", "action": action}))
        asyncio.ensure_future(self.broadcast(status))

    async def broadcast(self, msg: dict):
        dead = []
        # cópia: um cliente conectando durante um await mutaria o set no meio
        # da iteração e derrubaria o broadcast pra todo mundo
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
    return JSONResponse({"error": "roteiro nao encontrado"}, status_code=404)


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
    """Nomes do Windows podem vir com lixo de driver e quebras de linha."""
    name = re.sub(r"\s+", " ", name).strip()
    m = re.search(r";\(([^()]+)\)\)$", name)
    if m and "@System32" in name:
        return f"{m.group(1)} (Bluetooth)"
    return name


@app.get("/api/devices")
async def devices():
    """Entradas de áudio pro seletor da view (WASAPI; as outras são eco)."""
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
            # arraste pra trás durante a gravação = retake manual
            hub._log_volta(hub.matcher.cursor)
        hub._seek_grace()
        await hub.broadcast(hub.matcher.status())
    elif t == "rec_start":
        hub._rec_start()
    elif t == "rec_stop":
        hub._rec_stop()
    elif t == "set_device" and hub.mic:
        if hub.recorder:
            # código, não frase: a view traduz (err_rec_active no catálogo)
            await ws.send_text(json.dumps(
                {"type": "device", "error": "rec_active"}))
            return
        try:
            hub.mic.switch(int(msg.get("index", -1)))
            # lembra a escolha pros próximos boots (por nome: índice muda)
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
    """Medidor da view: nível/pico do mic + clip + tempo de gravação."""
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
    """Detecta roteiros criados/editados/removidos e avisa as views."""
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
    parser = argparse.ArgumentParser(description="Teleprompter que acompanha a voz")
    parser.add_argument("--device", default=None,
                        help="entrada de audio: indice ou parte do nome (ex.: hyperx, scarlett)")
    parser.add_argument("--list-devices", action="store_true", help="lista entradas de audio e sai")
    parser.add_argument("--model", default="large-v3-turbo", help="modelo faster-whisper")
    parser.add_argument("--tail-guard", type=float, default=0.30,
                        help="segundos retidos na borda da janela do ASR (menor = "
                             "menos latencia, mais revisao); valide com o log [lat]")
    parser.add_argument("--tick", type=float, default=0.12,
                        help="intervalo entre passadas do ASR em segundos")
    parser.add_argument("--compute", default="float16",
                        choices=["float16", "int8_float16", "int8"],
                        help="compute_type do ctranslate2 (int8_float16 = passadas mais rapidas)")
    parser.add_argument("--wake", default="prompter",
                        help="palavra de ativacao dos comandos de voz ('' desativa)")
    parser.add_argument("--language", "--lang", default=DEFAULT_LOCALE,
                        choices=sorted(LOCALES),
                        help="idioma do ASR e dos comandos de voz")
    parser.add_argument("--port", type=int, default=8710)
    parser.add_argument("--fps", type=int, default=24,
                        help="fps do projeto de video (timecode dos marcadores .edl)")
    parser.add_argument("--no-audio", action="store_true", help="sobe so a view (sem mic/ASR)")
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
                    # o mic lembrado sumiu (USB fora?): cai pro padrão
                    print(f"[audio] entrada lembrada '{device}' indisponivel; usando padrao")
                    try:
                        mic = MicCapture(device=None)
                        mic.start()
                    except Exception as exc2:
                        print(f"[audio] captura indisponivel ({exc2}); subindo so a view.")
                        hub.asr_device = "sem audio"
                        return
                else:
                    print(f"[audio] captura indisponivel ({exc}); subindo so a view."
                          " Use --list-devices / --device N.")
                    hub.asr_device = "sem audio"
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

    print(f"\n  view:  http://{lan_ip()}:{args.port}  (abra no iPad)\n")
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")


if __name__ == "__main__":
    run()
