# prompter

A local teleprompter that follows your voice. Your PC captures the mic via
WASAPI shared (coexists with a DAW running ASIO), runs faster-whisper in a
sliding window, fuzzy-matches the heard words against your script, and serves
the view to any screen on your LAN (iPad, phone, monitor).

No cloud, no account: everything runs on your machine.

## Requirements

- Windows 11 — audio capture uses WASAPI shared (developed and tested there)
- Python 3.11–3.12 and [uv](https://docs.astral.sh/uv/)
- NVIDIA GPU recommended; falls back to CPU automatically (works, with more
  latency)

## Running

```
uv run prompter
```

The first run downloads the model (~1.6 GB) into the Hugging Face cache, not
into the project — it is shared across clones and survives deleting `.venv`.
The default is [dropbox-dash/faster-whisper-large-v3-turbo](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo),
OpenAI's `whisper-large-v3-turbo` weights converted to CTranslate2 (MIT).
Pass `--model` to use any other size alias or CTranslate2 repo id.

On startup the terminal prints the URL to open on the iPad
(e.g. `http://192.168.x.x:8710`) and a QR code that opens the same address.
Scan it with the iPad or phone camera, or type the address if scanning is not
available. Terminals without Unicode support automatically receive a larger
ASCII-only QR code.

> **Firewall:** on first run Windows asks whether to allow the port — check
> "private networks". If the iPad can't connect, make sure the PC's network
> is set to "private" (Settings > Network) and port 8710 is allowed.
> On the iPad, use Safari's "Add to Home Screen" to run fullscreen.

The audio input can also be switched **from the picker in the view's panel**
(tap the screen > 🎤) — the switch is live and remembered across restarts.

Useful options:

```
uv run prompter --list-devices     # list audio inputs (find your interface)
uv run prompter --device 12        # use a specific input
uv run prompter --model medium     # smaller model (less VRAM/load latency)
uv run prompter --language en      # speech + voice commands in English
uv run prompter --no-audio         # view only, no mic/ASR (UI testing)
```

## Voice commands

Speech recognition and the command grammar follow `--language`:
**pt** (Brazilian Portuguese, the default) or **en** (English). Each language
has its own natural phrasings, defined in `prompter/locales/` — adding a
language means adding one module there.

Say the wake word followed by the command (works even while tracking is
paused). In Portuguese:

- **"prompter, volta"** / **"volta a frase"** — back to the start of the
  current sentence
- **"prompter, volta o parágrafo"** — start of the paragraph
- **"prompter, parágrafo anterior"** / **"frase anterior"** — previous
  paragraph/sentence
- **"prompter, volta ao início"** / **"topo"** — top of the script
- **"prompter, pula a frase"** — next sentence
- **"prompter, avança"** / **"pula o parágrafo"** — next paragraph
- **"prompter, fim"** / **"parágrafo final"** — last paragraph (the outro)
- **"prompter, pausa"** / **"segue"** — freeze/resume tracking
- **"prompter, fonte pequena/média/grande"** — font size presets
- **"prompter, aumenta/diminui a fonte"** — font size in steps (all screens)
- **"prompter, tela cheia"** — toggle fullscreen (entering may need a tap:
  browsers require a gesture; exiting always works)
- **"prompter, automático"** / **"rolagem automática"** — toggle auto-scroll
  (rehearsal mode: fixed words/min, adjustable via the "auto" slider; voice
  takes over again when turned off, from where you are)
- **"prompter, gravando"** / **"começa a gravar"** — record the take
  (WAV + markers)
- **"prompter, corta"** / **"encerra a gravação"** — end the take and export
- **"prompter, calibrar o áudio"** / **"testa o som"** — guided level check
- **"prompter, espelha a tela"** / **"espelho vertical"** — mirrors (↔/↕)
- **"prompter, mais rápido"** / **"aumenta a velocidade"** / **"devagar"** —
  auto-scroll speed
- **"prompter, roteiro lorem"** — switch scripts by name (fuzzy-matched
  against the files); bare **"roteiro"** cycles to the next,
  **"roteiro anterior"** goes back

With `--language en`, the equivalent commands:

- **"prompter, back"** / **"back to the paragraph"** / **"back to the top"**
- **"prompter, previous paragraph"** / **"previous sentence"**
- **"prompter, skip the sentence"** / **"skip"** / **"skip to the last
  paragraph"** / **"end"**
- **"prompter, pause"** / **"hold"** — **"resume"** / **"continue"**
- **"prompter, small/medium/big font"** / **"make the font bigger/smaller"**
- **"prompter, full screen"**
- **"prompter, automatic scrolling"** — **"faster"** / **"slower"** /
  **"speed up"** / **"slow down"**
- **"prompter, record"** / **"start recording"** — **"cut"** /
  **"stop the recording"**
- **"prompter, calibrate the audio"** / **"test the sound"**
- **"prompter, flip the screen"** / **"mirror vertical"**
- **"prompter, script gatsby"** — bare **"script"** cycles,
  **"script previous"** goes back
- Note: **"start"** means *recording* — to jump to the top of the script,
  say **"top"** or **"beginning"**

The grammar is fluent in every language: articles and prepositions are
ignored ("volta O parágrafo", "skip TO THE last paragraph") and synonyms
converge (pula=avança, topo=início / skip=advance, hold=pause,
flip=mirror...). The wake word prevents false positives against the script
text; change it with `--wake other-word` (or `--wake ""` to disable). Fuzzy
matching on both sides — "promter", "parágrafos" etc. still work.

## Recording and retake markers

**"prompter, gravando"** (or the "gravar" button) records the take's audio to
`gravacoes/<script>-<date>.wav` — 24-bit at the interface's native sample
rate, captured before any ASR conversion. **"prompter, corta"** stops.

During the take, every retake becomes a marker: the matcher detects when you
stumble and repeat (plus voice/button/drag "go back"), and audio clips get
their own marker. Since the WAV and the markers are born from the same
capture clock, the timestamps are exact by construction — no clapperboard.

Alongside the `.wav` you get:

- `.edl` — in Resolve: place the WAV at `01:00:00:00` on the timeline and use
  Timeline > Import > Timeline Markers from EDL (retake=red, go-back=yellow,
  clip=purple). Timecode at 24 fps by default; change with `--fps 30`.
- `.csv` — a generic list (seconds, timecode, type, script excerpt), for
  Premiere or reference.

In the edit: sync the camera to that WAV by waveform (as usual) and the
markers point straight at where each good take restarts.

## Audio calibration

The view's meter shows **peak dBFS** (log scale, like your DAW): green,
yellow above −6 dB, red + LED when clipping — clips also become markers while
recording. The **"calibrar"** button runs a guided check (3 s of silence +
6 s of reading) and reports noise floor, voice level, peak, and a verdict:
raise/lower the interface gain or treat the room noise.

## Scripts

`.md` or `.txt` files in the `roteiros/` folder, plain text, paragraphs
separated by a blank line. A lorem-ipsum example is included.

## How it works

- `prompter/audio.py` — captures 16 kHz mono into a ring buffer (WASAPI
  shared, `auto_convert` to coexist with a 48 kHz interface).
- `prompter/asr.py` — re-transcribes the last ~6 s every ~150 ms; a word is
  confirmed when it appears identically in 2 consecutive passes and isn't at
  the window's edge (~250 ms effective latency on GPU). The not-yet-confirmed
  tail becomes a *speculative* cursor used only by the view's scrolling — the
  text tracks your voice near real-time and corrects itself.
  Fine tuning: `--tail-guard 0.22` and `--tick 0.09` cut real latency
  (validate with the `[lat]` log in the terminal); `--compute int8_float16`
  speeds up passes with negligible quality loss.
- `prompter/matcher.py` — fuzzy-matches the last heard words against a window
  of the script around the cursor (30 words back, 45 ahead). Going back
  re-anchors on its own; improvising freezes tracking (`lost` state).
- `web/index.html` — the view: scrolling by velocity prediction between
  confirmations, fixed reading line at 35% from the top, tap = controls,
  drag = reposition (re-anchors the matcher), mirror for beam-splitters,
  auto-scroll mode (fixed wpm, for rehearsal or mic-less use), remaining time
  estimated from your real pace, and a progress bar at the top.

## Living with a DAW

DAW on ASIO + prompter on WASAPI shared work together, as long as the sample
rate matches on both (set Windows and the DAW to 48 kHz). Disable Windows
"audio enhancements" on the device for a clean recording.

## License

prompter is free software, licensed under the
[GNU GPL v3.0 or later](LICENSE): you can use, study, modify and
redistribute it, but derived works must remain under the same license.
