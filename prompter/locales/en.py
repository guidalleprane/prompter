"""English voice-command grammar.

Comments in this file are in English on purpose: whoever edits a language's
grammar speaks that language. When adding a command, include the natural
phrasings people actually say ("skip to the last paragraph", "make the font
bigger") in the vocabulary and patterns — and cover them in
tests/test_commands_en.py.
"""

from . import Locale

# ignored inside a command ("back TO THE top", "MAKE THE font bigger")
FILLERS = frozenset({
    "the", "a", "an", "to", "of", "in", "on", "at", "for", "and",
    "my", "this", "that", "it", "me", "go", "make", "please", "now",
})

# synonym -> canonical word (canonicals map to themselves)
CANON = {
    "back": "back", "return": "back", "rewind": "back",
    "sentence": "sentence", "line": "sentence",
    "paragraph": "paragraph", "block": "paragraph",
    "top": "top", "beginning": "top",
    "end": "end", "final": "end", "last": "end", "bottom": "end",
    "forward": "forward", "skip": "forward", "next": "forward",
    "advance": "forward",
    "previous": "previous", "prior": "previous",
    "pause": "pause", "hold": "pause", "freeze": "pause", "wait": "pause",
    "resume": "resume", "continue": "resume", "unpause": "resume",
    "follow": "resume",
    "font": "font", "text": "font", "letters": "font",
    "increase": "increase", "bigger": "increase", "larger": "increase",
    "raise": "increase", "up": "increase", "grow": "increase",
    "decrease": "decrease", "smaller": "decrease", "lower": "decrease",
    "reduce": "decrease", "down": "decrease", "shrink": "decrease",
    "small": "small", "tiny": "small",
    "medium": "medium", "normal": "medium",
    "large": "large", "big": "large", "huge": "large",
    "screen": "screen", "display": "screen",
    "full": "full", "whole": "full", "entire": "full",
    "auto": "auto", "automatic": "auto", "autoscroll": "auto",
    "scroll": "scroll", "scrolling": "scroll",
    # "start recording" / "roll camera": exact keys beat fuzzy neighbours.
    # "start" deliberately means recording, not "back to the start" —
    # say "top" / "beginning" to jump to the top of the script.
    "record": "record", "recording": "record", "start": "record",
    "begin": "record", "roll": "record", "tape": "record",
    "cut": "cut", "stop": "cut", "finish": "cut",
    "calibrate": "calibrate", "calibration": "calibrate",
    "test": "calibrate", "check": "calibrate",
    "audio": "audio", "sound": "audio", "mic": "audio",
    "microphone": "audio", "level": "audio", "levels": "audio",
    "volume": "audio",
    "mirror": "mirror", "flip": "mirror", "invert": "mirror",
    "reverse": "mirror",
    "horizontal": "horizontal",
    "vertical": "vertical",
    "faster": "faster", "fast": "faster", "quick": "faster",
    "quicker": "faster", "quickly": "faster",
    "slower": "slower", "slow": "slower", "slowly": "slower",
    "speed": "speed", "pace": "speed",
    "script": "script",
}

# canonical sequences -> action; shared prefixes hold until disambiguated
PATTERNS = {
    ("back",): "back_sentence",
    ("back", "sentence"): "back_sentence",
    ("back", "paragraph"): "back_paragraph",
    ("back", "top"): "top",                      # "back to the top"
    ("back", "end"): "end",
    ("sentence",): "back_sentence",
    ("previous", "sentence"): "back_sentence_prev",
    ("back", "previous", "sentence"): "back_sentence_prev",
    ("paragraph",): "back_paragraph",
    ("previous", "paragraph"): "back_paragraph_prev",
    ("back", "previous", "paragraph"): "back_paragraph_prev",
    ("end", "paragraph"): "end",                 # "final/last paragraph"
    ("top",): "top",
    ("end",): "end",
    ("forward",): "fwd_paragraph",
    ("forward", "sentence"): "fwd_sentence",     # "skip the sentence"
    ("forward", "paragraph"): "fwd_paragraph",
    ("forward", "end"): "end",                   # "skip to the end"
    ("forward", "end", "paragraph"): "end",      # "skip to the last paragraph"
    ("pause",): "pause",
    ("resume",): "resume",
    ("increase",): "font_up",
    ("increase", "font"): "font_up",             # "increase the font"
    ("decrease",): "font_down",
    ("decrease", "font"): "font_down",
    ("font", "increase"): "font_up",             # "font bigger"
    ("font", "decrease"): "font_down",
    ("font", "small"): "font_small",
    ("font", "medium"): "font_medium",
    ("font", "large"): "font_large",
    ("small", "font"): "font_small",             # "small font/text"
    ("medium", "font"): "font_medium",
    ("large", "font"): "font_large",             # "big font"
    ("full", "screen"): "fullscreen",
    ("screen", "full"): "fullscreen",
    ("auto",): "autoscroll",     # toggles auto-scroll
    ("auto", "scroll"): "autoscroll",            # "automatic scrolling"
    ("record",): "rec_start",    # "prompter, record" — starts WAV + markers
    ("cut",): "rec_stop",        # "prompter, cut" — closes the take, exports
    ("cut", "record"): "rec_stop",               # "stop/finish the recording"
    ("end", "record"): "rec_stop",               # "end the recording"
    ("calibrate",): "calibrate",
    ("calibrate", "audio"): "calibrate",         # "calibrate the audio", "test the sound"
    ("mirror",): "mirror_h",     # no axis = ↔ (the common beam-splitter case)
    ("mirror", "horizontal"): "mirror_h",
    ("mirror", "vertical"): "mirror_v",
    ("mirror", "screen"): "mirror_h",            # "flip the screen"
    ("faster",): "speed_up",     # auto-scroll speed
    ("slower",): "speed_down",
    ("increase", "speed"): "speed_up",
    ("decrease", "speed"): "speed_down",
    ("speed", "increase"): "speed_up",           # "speed up"
    ("speed", "decrease"): "speed_down",         # "speed down"
    # ("audio",)/("speed",)/("screen",)/("font",)/("scroll",) deliberately
    # don't exist: bare, they do nothing
    # "script" is not here: it has its own name-capture mode (feed)
}

LOCALE = Locale(
    code="en",
    name="English",
    asr_language="en",
    fillers=FILLERS,
    canon=CANON,
    patterns=PATTERNS,
    script_word="script",
    script_prev=frozenset({"previous", "prior"}),
    script_next=frozenset({"next", "following"}),
)
