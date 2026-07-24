"""Simulação dos comandos de voz: wake word, upgrade, falso positivo.

Roda direto: uv run python tests/test_commands_sim.py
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
    print(f"[{'ok' if cond else 'FALHOU'}] {name}")
    return cond


def main():
    results = []

    # 1. fala normal passa direto, sem ação
    d = CommandDetector()
    actions, passthrough = d.feed(speak(["hoje", "vamos", "falar", "de", "log"]))
    results.append(check("fala normal: sem ação, tudo passa",
                         actions == [] and len(passthrough) == 5))

    # 2. "voltar" no meio do roteiro SEM wake word → não é comando
    d = CommandDetector()
    actions, passthrough = d.feed(speak(["vamos", "voltar", "ao", "assunto"]))
    results.append(check("'voltar' sem wake: ignorado como comando",
                         actions == [] and len(passthrough) == 4))

    # 3. wake com erro de ASR + comando direto
    d = CommandDetector()
    actions, _ = d.feed(speak(["promter", "pausa"]))
    results.append(check("'promter, pausa' (ASR errou o wake): pause",
                         actions == ["pause"]))

    # 4. "prompter volta parágrafo" → segura por possível "anterior"; poll resolve
    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "parágrafo"]))
    results.append(check("'prompter, volta parágrafo': back_paragraph (via poll)",
                         actions == [] and d.poll() == "back_paragraph"))

    # 5. "prompter volta ao início" → filler + upgrade pra topo
    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "ao", "início"]))
    results.append(check("'prompter, volta ao início': top", actions == ["top"]))

    # 6. "prompter volta" + silêncio → pendente; poll dispara frase
    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta"]))
    results.append(check("'prompter, volta' + silêncio: pendente até o poll",
                         actions == [] and d.has_pending and d.poll() == "back_sentence"))

    # 7. "prompter volta" + fala normal depois da janela → dispara frase e segue
    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta"]))
    actions2, passthrough2 = d.feed(speak(["se", "você", "já", "gravou"], t0=3.0))
    results.append(check("'prompter, volta' + retomada: back_sentence e texto passa",
                         actions2 == ["back_sentence"] and len(passthrough2) == 4))

    # 8. wake sozinho + timeout → desarma, fala posterior passa
    d = CommandDetector()
    d.feed(speak(["prompter"]))
    actions, passthrough = d.feed(speak(["hoje", "vamos", "falar"], t0=5.0))
    results.append(check("wake + timeout: desarma e não come palavras",
                         actions == [] and len(passthrough) == 3))

    # 9-16. gramática fluente
    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "volta", "o", "parágrafo"]))
    results.append(check("'volta o parágrafo': back_paragraph (via poll)",
                         actions == [] and d.poll() == "back_paragraph"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "pula", "a", "frase"]))
    results.append(check("'pula a frase': fwd_sentence", actions == ["fwd_sentence"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "avança"]))
    results.append(check("'avança' + silêncio: fwd_paragraph no poll",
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
    results.append(check("'fonte' sem complemento: nada dispara",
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
    results.append(check("'tela' sem complemento: nada dispara",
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
    results.append(check("'corta' + silêncio: rec_stop no poll",
                         actions == [] and d.poll() == "rec_stop"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "corta", "a", "gravação"]))
    results.append(check("'corta a gravação': rec_stop", actions == ["rec_stop"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "começa", "a", "gravar"]))
    results.append(check("'começa a gravar': rec_start", actions == ["rec_start"]))

    # "corta"/"gravando" no meio da fala normal NÃO disparam sem o wake
    d = CommandDetector()
    actions, passthrough = d.feed(speak(["e", "aí", "corta", "pra", "outra", "cena"]))
    results.append(check("'corta' sem wake: ignorado", actions == []))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "calibra"]))
    results.append(check("'calibra' + silêncio: calibrate no poll",
                         actions == [] and d.poll() == "calibrate"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "calibrar", "o", "áudio"]))
    results.append(check("'calibrar o áudio': calibrate", actions == ["calibrate"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "testa", "o", "som"]))
    results.append(check("'testa o som': calibrate", actions == ["calibrate"]))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "espelho"]))
    results.append(check("'espelho' + silêncio: mirror_h no poll",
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

    # troca de roteiro: seco cicla; com nome captura; "anterior" volta
    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "roteiro"]))
    results.append(check("'roteiro' + silêncio: script_next no poll",
                         actions == [] and d.has_pending and d.poll() == "script_next"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "roteiro", "do", "bras", "cubas"]))
    results.append(check("'roteiro do bras cubas': captura o nome",
                         actions == [] and d.poll() == "script:bras cubas"))

    d = CommandDetector()
    actions, _ = d.feed(speak(["prompter", "roteiro", "anterior"]))
    results.append(check("'roteiro anterior': script_prev",
                         actions == [] and d.poll() == "script_prev"))

    # nome resolve sozinho quando a fala normal continua depois da janela
    d = CommandDetector()
    d.feed(speak(["prompter", "roteiro", "drone"]))
    actions, passthrough = d.feed(speak(["hoje", "vamos", "falar"], t0=3.0))
    results.append(check("'roteiro drone' + fala depois: script:drone e texto passa",
                         actions == ["script:drone"] and len(passthrough) == 3))

    # 15. fronteiras do matcher: back_paragraph volta pro início do parágrafo
    text = (Path(__file__).parent.parent / "roteiros" / "bras-cubas.md").read_text(encoding="utf-8")
    m = ScriptMatcher(text)
    m.seek(60)  # meio do segundo parágrafo (que começa em 46)
    m.back_paragraph()
    results.append(check(f"back_paragraph de 60 -> {m.cursor} (início de parágrafo)",
                         m.cursor in m.para_starts and m.cursor <= 60))
    m.seek(50)
    m.back_sentence()
    results.append(check(f"back_sentence de 50 -> {m.cursor} (início de frase)",
                         m.cursor in m.sent_starts and m.cursor <= 50))
    m.seek(50)
    m.fwd_paragraph()
    results.append(check(f"fwd_paragraph de 50 -> {m.cursor} (próximo parágrafo)",
                         m.cursor in m.para_starts and m.cursor > 50))
    m.to_end()
    results.append(check(f"to_end -> {m.cursor} (último parágrafo)",
                         m.cursor == m.para_starts[-1]))
    m.seek(60)  # meio do 2º parágrafo
    m.prev_paragraph()
    results.append(check(f"prev_paragraph de 60 -> {m.cursor} (parágrafo ANTERIOR, não o atual)",
                         m.cursor == 0))

    if not all(results):
        raise SystemExit(1)
    print("todos os cenarios passaram")


if __name__ == "__main__":
    main()
