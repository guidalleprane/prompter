"""Brazilian Portuguese voice-command grammar simulation.

Run directly: uv run python tests/test_commands_sim.py
"""

from dataclasses import dataclass
from pathlib import Path

from prompter.commands import CommandDetector
from prompter.matcher import ScriptMatcher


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


def main():
    results = []

    d = CommandDetector()
    actions, passthrough = d.feed(speak(["hoje", "vamos", "falar", "de", "log"]))
    results.append(check("normal speech: no action, everything passes",
                         actions == [] and len(passthrough) == 5))

    d = CommandDetector()
    actions, passthrough = d.feed(speak(["vamos", "voltar", "ao", "assunto"]))
    results.append(check("'voltar' without wake: ignored as a command",
                         actions == [] and len(passthrough) == 4))

    d = CommandDetector()
    actions, _ = d.feed(speak(["promter", "pausa"]))
    results.append(check("'promter, pausa' (ASR typo in the wake word): pause",
                         actions == ["pause"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "parágrafo"]))
    results.append(check("'prompter, volta parágrafo': back_paragraph (via poll)",
                         actions == [] and d.poll() == "back_paragraph"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "ao", "início"]))
    results.append(check("'prompter, volta ao início': top", actions == ["top"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta"]))
    results.append(check("'prompter, volta' + silence: pending until the poll",
                         actions == [] and d.has_pending and d.poll() == "back_sentence"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta"]))
    actions2, passthrough2 = d.feed(speak(["se", "você", "já", "gravou"], t0=3.0))
    results.append(check("'prompter, volta' + speech after: back_sentence, text passes",
                         actions2 == ["back_sentence"] and len(passthrough2) == 4))

    d = CommandDetector()
    d.feed(speak(["prompter"]))
    actions, passthrough = d.feed(speak(["hoje", "vamos", "falar"], t0=5.0))
    results.append(check("wake + timeout: disarms without eating words",
                         actions == [] and len(passthrough) == 3))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "o", "parágrafo"]))
    results.append(check("'volta o parágrafo': back_paragraph (via poll)",
                         actions == [] and d.poll() == "back_paragraph"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "pula", "a", "frase"]))
    results.append(check("'pula a frase': fwd_sentence", actions == ["fwd_sentence"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "avança"]))
    results.append(check("'avança' + silence: fwd_paragraph on the poll",
                         actions == [] and d.poll() == "fwd_paragraph"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "avança", "pro", "parágrafo", "final"]))
    results.append(check("'avança pro parágrafo final': end", actions == ["end"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "parágrafo", "final"]))
    results.append(check("'parágrafo final': end", actions == ["end"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "fonte", "grande"]))
    results.append(check("'fonte grande': font_large", actions == ["font_large"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "fonte"]))
    results.append(check("bare 'fonte': nothing fires",
                         actions == [] and d.poll() is None))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "aumenta", "a", "fonte"]))
    results.append(check("'aumenta a fonte': font_up", actions == ["font_up"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "parágrafo", "anterior"]))
    results.append(check("'parágrafo anterior': back_paragraph_prev",
                         actions == ["back_paragraph_prev"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "pro", "parágrafo", "anterior"]))
    results.append(check("'volta pro parágrafo anterior': back_paragraph_prev",
                         actions == ["back_paragraph_prev"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "frase", "anterior"]))
    results.append(check("'frase anterior': back_sentence_prev",
                         actions == ["back_sentence_prev"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "tela", "cheia"]))
    results.append(check("'tela cheia': fullscreen", actions == ["fullscreen"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "tela"]))
    results.append(check("bare 'tela': nothing fires",
                         actions == [] and d.poll() is None))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "automático"]))
    results.append(check("'automático': autoscroll", actions == ["autoscroll"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "rolagem", "automática"]))
    results.append(check("'rolagem automática': autoscroll", actions == ["autoscroll"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "gravando"]))
    results.append(check("'gravando': rec_start", actions == ["rec_start"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "corta"]))
    results.append(check("'corta' + silence: rec_stop on the poll",
                         actions == [] and d.poll() == "rec_stop"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "corta", "a", "gravação"]))
    results.append(check("'corta a gravação': rec_stop", actions == ["rec_stop"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "começa", "a", "gravar"]))
    results.append(check("'começa a gravar': rec_start", actions == ["rec_start"]))

    d = CommandDetector()
    actions, passthrough = d.feed(speak(["e", "aí", "corta", "pra", "outra", "cena"]))
    results.append(check("'corta' without wake: ignored", actions == []))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "calibra"]))
    results.append(check("'calibra' + silence: calibrate on the poll",
                         actions == [] and d.poll() == "calibrate"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "calibrar", "o", "áudio"]))
    results.append(check("'calibrar o áudio': calibrate", actions == ["calibrate"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "testa", "o", "som"]))
    results.append(check("'testa o som': calibrate", actions == ["calibrate"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "espelho"]))
    results.append(check("'espelho' + silence: mirror_h on the poll",
                         actions == [] and d.poll() == "mirror_h"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "espelho", "vertical"]))
    results.append(check("'espelho vertical': mirror_v", actions == ["mirror_v"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "mais", "rápido"]))
    results.append(check("'mais rápido': speed_up", actions == ["speed_up"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "devagar"]))
    results.append(check("'devagar': speed_down", actions == ["speed_down"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "aumenta", "a", "velocidade"]))
    results.append(check("'aumenta a velocidade': speed_up", actions == ["speed_up"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "espelha", "a", "tela"]))
    results.append(check("'espelha a tela': mirror_h", actions == ["mirror_h"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "lá", "pro", "começo"]))
    results.append(check("'volta lá pro começo': top", actions == ["top"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "roteiro"]))
    results.append(check("bare 'roteiro' + silence: script_next on the poll",
                         actions == [] and d.has_pending and d.poll() == "script_next"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "roteiro", "do", "lorem", "ipsum"]))
    results.append(check("'roteiro do lorem ipsum': captures the name",
                         actions == [] and d.poll() == "script:lorem ipsum"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "roteiro", "anterior"]))
    results.append(check("'roteiro anterior': script_prev",
                         actions == [] and d.poll() == "script_prev"))

    d = CommandDetector()
    d.feed(speak(["prompter", "roteiro", "drone"]))
    actions, passthrough = d.feed(speak(["hoje", "vamos", "falar"], t0=3.0))
    results.append(check("'roteiro drone' + speech after: script:drone, text passes",
                         actions == ["script:drone"] and len(passthrough) == 3))

    text = (Path(__file__).parent.parent / "roteiros" / "lorem.md").read_text(encoding="utf-8")
    m = ScriptMatcher(text)
    m.seek(60)  # mid second paragraph (which starts at 45)
    m.back_paragraph()
    results.append(check(f"back_paragraph from 60 -> {m.cursor} (a paragraph start)",
                         m.cursor in m.para_starts and m.cursor <= 60))
    m.seek(50)
    m.back_sentence()
    results.append(check(f"back_sentence from 50 -> {m.cursor} (a sentence start)",
                         m.cursor in m.sent_starts and m.cursor <= 50))
    m.seek(50)
    m.fwd_paragraph()
    results.append(check(f"fwd_paragraph from 50 -> {m.cursor} (next paragraph)",
                         m.cursor in m.para_starts and m.cursor > 50))
    m.to_end()
    results.append(check(f"to_end -> {m.cursor} (last paragraph)",
                         m.cursor == m.para_starts[-1]))
    m.seek(60)
    m.prev_paragraph()
    results.append(check(f"prev_paragraph from 60 -> {m.cursor} (the PREVIOUS one, not the current)",
                         m.cursor == 0))

    if not all(results):
        raise SystemExit(1)
    print("all scenarios passed")


if __name__ == "__main__":
    main()
