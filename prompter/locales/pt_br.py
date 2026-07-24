"""Gramática pt-BR dos comandos de voz (o vocabulário original do projeto).

Os comentários deste arquivo ficam em português de propósito: quem edita a
gramática de um idioma fala esse idioma. Ao adicionar comando novo, inclua
as variações de frase natural ("calibrar o áudio", "corta a gravação") no
vocabulário e nos padrões — e cubra no tests/test_commands_sim.py.
"""

from . import Locale

# ignoradas dentro de um comando ("volta O parágrafo", "avança PRO final")
FILLERS = frozenset({
    "o", "a", "os", "as", "ao", "aos", "do", "da", "de", "no", "na",
    "pro", "pra", "para", "um", "uma", "esse", "essa", "este", "esta",
    "mais", "pouco", "la", "ai",
})

# sinônimo -> palavra canônica (canônicas mapeiam pra si mesmas)
CANON = {
    "volta": "volta", "voltar": "volta",
    "frase": "frase",
    "paragrafo": "paragrafo",
    "inicio": "inicio", "topo": "inicio", "comeco": "inicio",
    "fim": "fim", "final": "fim",
    "avanca": "avanca", "avancar": "avanca", "pula": "avanca",
    "pular": "avanca", "proximo": "avanca", "proxima": "avanca",
    "pausa": "pausa", "pausar": "pausa",
    "segue": "segue", "continua": "segue", "continuar": "segue",
    "retoma": "segue", "retomar": "segue",
    "fonte": "fonte", "letra": "fonte",
    "aumenta": "aumenta", "aumentar": "aumenta", "maior": "aumenta",
    "diminui": "diminui", "diminuir": "diminui", "menor": "diminui",
    "pequena": "pequena", "pequeno": "pequena",
    "media": "media", "medio": "media",
    "grande": "grande",
    "anterior": "anterior", "atras": "anterior",
    "tela": "tela",
    "cheia": "cheia", "inteira": "cheia",
    "automatico": "automatico", "automatica": "automatico",
    "rolagem": "automatico", "rola": "automatico", "rolar": "automatico",
    "gravando": "gravando", "gravar": "gravando", "grava": "gravando",
    "gravacao": "gravando",
    # exatos ganham do fuzzy: "começa (a gravar)" não pode cair em "começo"
    "comeca": "gravando", "comecar": "gravando",
    "inicia": "gravando", "iniciar": "gravando",
    "corta": "corta", "cortar": "corta",
    "calibra": "calibra", "calibrar": "calibra", "calibragem": "calibra",
    "testa": "calibra", "testar": "calibra",
    "audio": "audio", "som": "audio", "microfone": "audio", "mic": "audio",
    "nivel": "audio", "niveis": "audio",
    "espelho": "espelho", "espelha": "espelho", "inverte": "espelho",
    "horizontal": "horizontal",
    "vertical": "vertical",
    "rapido": "rapido", "rapida": "rapido",
    "devagar": "devagar", "lento": "devagar", "lenta": "devagar",
    "velocidade": "velocidade",
    "encerra": "corta", "encerrar": "corta", "termina": "corta",
    "terminar": "corta", "finaliza": "corta",
    "roteiro": "roteiro",
}

# sequências canônicas -> ação; prefixos em comum seguram até desambiguar
PATTERNS = {
    ("volta",): "back_sentence",
    ("volta", "frase"): "back_sentence",
    ("volta", "paragrafo"): "back_paragraph",
    ("volta", "inicio"): "top",
    ("volta", "fim"): "end",
    ("frase",): "back_sentence",
    ("frase", "anterior"): "back_sentence_prev",
    ("volta", "frase", "anterior"): "back_sentence_prev",
    ("paragrafo",): "back_paragraph",
    ("paragrafo", "anterior"): "back_paragraph_prev",
    ("paragrafo", "fim"): "end",          # "parágrafo final"
    ("volta", "paragrafo", "anterior"): "back_paragraph_prev",
    ("inicio",): "top",
    ("fim",): "end",
    ("avanca",): "fwd_paragraph",
    ("avanca", "frase"): "fwd_sentence",  # "pula a frase"
    ("avanca", "paragrafo"): "fwd_paragraph",
    ("avanca", "paragrafo", "fim"): "end",  # "avança pro parágrafo final"
    ("avanca", "fim"): "end",
    ("pausa",): "pause",
    ("segue",): "resume",
    ("aumenta",): "font_up",
    ("aumenta", "fonte"): "font_up",      # "aumenta a fonte"
    ("diminui",): "font_down",
    ("diminui", "fonte"): "font_down",
    ("fonte", "aumenta"): "font_up",      # "fonte maior"
    ("fonte", "diminui"): "font_down",
    ("fonte", "pequena"): "font_small",
    ("fonte", "media"): "font_medium",
    ("fonte", "grande"): "font_large",
    ("tela", "cheia"): "fullscreen",
    ("automatico",): "autoscroll",   # liga/desliga a rolagem automática (toggle)
    ("gravando",): "rec_start",      # "prompter, gravando" — começa o WAV + marcadores
    ("corta",): "rec_stop",          # "prompter, corta" — fecha o take e exporta
    ("calibra",): "calibrate",             # "calibra" seco (resolve no silêncio)
    ("calibra", "audio"): "calibrate",     # "calibrar o áudio", "testa o som"
    ("corta", "gravando"): "rec_stop",     # "corta/encerra a gravação"
    ("espelho",): "mirror_h",        # sem eixo = ↔ (o caso comum, beam-splitter)
    ("espelho", "horizontal"): "mirror_h",
    ("espelho", "vertical"): "mirror_v",
    ("espelho", "tela"): "mirror_h",       # "espelha/inverte a tela"
    ("rapido",): "speed_up",         # "prompter, mais rápido" (rolagem automática)
    ("devagar",): "speed_down",
    ("aumenta", "velocidade"): "speed_up",
    ("diminui", "velocidade"): "speed_down",
    # ("audio",)/("velocidade",) de propósito não existem: soltos não fazem nada
    # "roteiro" não entra aqui: tem modo próprio de captura do nome (feed)
    # ("tela",) de propósito não existe: "tela" solto não faz nada
    # ("fonte",) de propósito não existe: "fonte" solto não faz nada
}

LOCALE = Locale(
    code="pt",
    name="Português (Brasil)",
    asr_language="pt",
    fillers=FILLERS,
    canon=CANON,
    patterns=PATTERNS,
    script_word="roteiro",
    script_prev=frozenset({"anterior"}),
    script_next=frozenset({"proximo", "proxima", "seguinte"}),
)
