"""English voice-command grammar simulation.

Run directly: uv run python tests/test_commands_en.py
"""

from dataclasses import dataclass

from prompter.commands import CommandDetector


@dataclass
class W:
    text: str
    start: float
    end: float


def speak(words, t0=0.0, dur=0.4):
    out, t = [], t0
    for w in words:
        out.append(W(w, t, t + dur))
        t += dur
    return out


def check(name, cond):
    print(f"[{'ok' if cond else 'FAILED'}] {name}")
    return cond


def en():
    return CommandDetector(locale="en")


def main():
    results = []

    # normal speech passes through, no action
    d = en()
    actions, passthrough = d.feed(speak(["today", "we", "talk", "about", "logs"]))
    results.append(check("normal speech: no action, all passes",
                         actions == [] and len(passthrough) == 5))

    # command words without the wake word are not commands
    d = en()
    actions, passthrough = d.feed(speak(["let's", "go", "back", "to", "it"]))
    results.append(check("'back' without wake: ignored as command",
                         actions == [] and len(passthrough) == 5))

    d = en()
    actions, passthrough = d.feed(speak(["and", "then", "cut", "to", "another", "scene"]))
    results.append(check("'cut' without wake: ignored", actions == []))

    # wake word with an ASR typo still arms
    d = en()
    actions, _ = d.feed(speak(["promter", "pause"]))
    results.append(check("'promter, pause' (ASR typo): pause", actions == ["pause"]))

    # navigation
    d = en()
    actions, _ = d.feed(speak(["prompter", "back"]))
    results.append(check("'back' + silence: back_sentence on poll",
                         actions == [] and d.poll() == "back_sentence"))

    d = en()
    actions, _ = d.feed(speak(["prompter", "back", "to", "the", "top"]))
    results.append(check("'back to the top': top", actions == ["top"]))

    # fires immediately: unlike pt-BR, no longer pattern extends it
    # ("previous" comes before the noun in English)
    d = en()
    actions, _ = d.feed(speak(["prompter", "back", "to", "the", "paragraph"]))
    results.append(check("'back to the paragraph': back_paragraph",
                         actions == ["back_paragraph"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "skip", "the", "sentence"]))
    results.append(check("'skip the sentence': fwd_sentence", actions == ["fwd_sentence"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "skip"]))
    results.append(check("'skip' + silence: fwd_paragraph on poll",
                         actions == [] and d.poll() == "fwd_paragraph"))

    d = en()
    actions, _ = d.feed(speak(["prompter", "previous", "paragraph"]))
    results.append(check("'previous paragraph': back_paragraph_prev",
                         actions == ["back_paragraph_prev"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "previous", "sentence"]))
    results.append(check("'previous sentence': back_sentence_prev",
                         actions == ["back_sentence_prev"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "last", "paragraph"]))
    results.append(check("'last paragraph': end", actions == ["end"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "skip", "to", "the", "last", "paragraph"]))
    results.append(check("'skip to the last paragraph': end", actions == ["end"]))

    # font
    d = en()
    actions, _ = d.feed(speak(["prompter", "big", "font"]))
    results.append(check("'big font': font_large", actions == ["font_large"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "make", "the", "font", "bigger"]))
    results.append(check("'make the font bigger': font_up", actions == ["font_up"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "increase", "the", "font"]))
    results.append(check("'increase the font': font_up", actions == ["font_up"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "font"]))
    results.append(check("bare 'font': nothing fires",
                         actions == [] and d.poll() is None))

    # screen
    d = en()
    actions, _ = d.feed(speak(["prompter", "full", "screen"]))
    results.append(check("'full screen': fullscreen", actions == ["fullscreen"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "flip", "the", "screen"]))
    results.append(check("'flip the screen': mirror_h", actions == ["mirror_h"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "mirror", "vertical"]))
    results.append(check("'mirror vertical': mirror_v", actions == ["mirror_v"]))

    # auto-scroll and speed
    d = en()
    actions, _ = d.feed(speak(["prompter", "automatic", "scrolling"]))
    results.append(check("'automatic scrolling': autoscroll", actions == ["autoscroll"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "faster"]))
    results.append(check("'faster': speed_up", actions == ["speed_up"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "increase", "the", "speed"]))
    results.append(check("'increase the speed': speed_up", actions == ["speed_up"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "speed", "up"]))
    results.append(check("'speed up': speed_up", actions == ["speed_up"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "slow", "down"]))
    results.append(check("'slow down': speed_down", actions == ["speed_down"]))

    # recording
    d = en()
    actions, _ = d.feed(speak(["prompter", "record"]))
    results.append(check("'record': rec_start", actions == ["rec_start"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "start", "recording"]))
    results.append(check("'start recording': rec_start", actions[:1] == ["rec_start"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "cut"]))
    results.append(check("'cut' + silence: rec_stop on poll",
                         actions == [] and d.poll() == "rec_stop"))

    d = en()
    actions, _ = d.feed(speak(["prompter", "stop", "the", "recording"]))
    results.append(check("'stop the recording': rec_stop", actions == ["rec_stop"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "end", "the", "recording"]))
    results.append(check("'end the recording': rec_stop", actions == ["rec_stop"]))

    # calibration
    d = en()
    actions, _ = d.feed(speak(["prompter", "calibrate", "the", "audio"]))
    results.append(check("'calibrate the audio': calibrate", actions == ["calibrate"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "test", "the", "sound"]))
    results.append(check("'test the sound': calibrate", actions == ["calibrate"]))

    # pause/resume
    d = en()
    actions, _ = d.feed(speak(["prompter", "hold"]))
    results.append(check("'hold': pause", actions == ["pause"]))

    d = en()
    actions, _ = d.feed(speak(["prompter", "continue"]))
    results.append(check("'continue': resume", actions == ["resume"]))

    # script switching: bare cycles, name is captured, "previous" goes back
    d = en()
    actions, _ = d.feed(speak(["prompter", "script"]))
    results.append(check("bare 'script' + silence: script_next on poll",
                         actions == [] and d.has_pending and d.poll() == "script_next"))

    d = en()
    actions, _ = d.feed(speak(["prompter", "script", "previous"]))
    results.append(check("'script previous': script_prev",
                         actions == [] and d.poll() == "script_prev"))

    d = en()
    actions, _ = d.feed(speak(["prompter", "script", "the", "great", "gatsby"]))
    results.append(check("'script the great gatsby': captures the name",
                         actions == [] and d.poll() == "script:great gatsby"))

    # name resolves on its own when normal speech continues past the window
    d = en()
    d.feed(speak(["prompter", "script", "drone"]))
    actions, passthrough = d.feed(speak(["today", "we", "talk"], t0=3.0))
    results.append(check("'script drone' + speech after: script:drone, text passes",
                         actions == ["script:drone"] and len(passthrough) == 3))

    # wake word alone + timeout disarms without eating words
    d = en()
    d.feed(speak(["prompter"]))
    actions, passthrough = d.feed(speak(["today", "we", "talk"], t0=5.0))
    results.append(check("wake + timeout: disarms, nothing eaten",
                         actions == [] and len(passthrough) == 3))

    if not all(results):
        raise SystemExit(1)
    print("all scenarios passed")


if __name__ == "__main__":
    main()
