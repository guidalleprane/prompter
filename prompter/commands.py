"""Comandos de voz com gramática fluente: "prompter, volta o parágrafo".

Depois da palavra de ativação, as palavras são canonicalizadas (sinônimos e
fuzzy), preposições/artigos são ignorados, e a sequência resultante é casada
contra padrões de frase — então "pula a frase", "avança pro parágrafo final"
e "parágrafo final" funcionam como se fala. Palavras consumidas por um
comando não chegam ao matcher.
"""

from rapidfuzz import fuzz

from .matcher import normalize

# ignoradas dentro de um comando ("volta O parágrafo", "avança PRO final")
FILLERS = {"o", "a", "os", "as", "ao", "aos", "do", "da", "de", "no", "na",
           "pro", "pra", "para", "um", "uma", "esse", "essa", "este", "esta",
           "mais", "pouco", "la", "ai"}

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

MATCH_MIN = 80        # fuzz.ratio mínimo pra reconhecer wake/vocabulário
ARM_TIMEOUT_S = 3.0   # tempo (de áudio) pra começar o comando depois do wake
WORD_WAIT_S = 0.8     # espera por mais uma palavra que estenda a sequência


def _canonicalize(n: str) -> str | None:
    best, best_score = None, 0
    for word, canon in CANON.items():
        score = fuzz.ratio(n, word)
        if score >= MATCH_MIN and score > best_score:
            best, best_score = canon, score
    return best


def _lookup(buffer: tuple) -> tuple[str | None, bool]:
    """(ação exata pra esse buffer, existe padrão mais longo que o estende?)"""
    exact = PATTERNS.get(buffer)
    extendable = any(
        len(p) > len(buffer) and p[: len(buffer)] == buffer for p in PATTERNS
    )
    return exact, extendable


class CommandDetector:
    def __init__(self, wake: str = "prompter"):
        self.wake = normalize(wake)
        self._collecting = False
        self._buffer: list[str] = []
        self._last_end = 0.0  # tempo-áudio da última palavra útil do comando
        # "prompter, roteiro <nome>": captura livre do nome (fora do vocabulário)
        self._script_mode = False
        self._name_words: list[str] = []

    @property
    def has_pending(self) -> bool:
        return self._collecting and (bool(self._buffer) or self._script_mode)

    def _resolve_script(self) -> str:
        name = " ".join(self._name_words)
        if not name:
            return "script_next"  # "prompter, roteiro" seco: cicla pro próximo
        if name in ("anterior",):
            return "script_prev"
        if name in ("proximo", "proxima", "seguinte"):
            return "script_next"
        return "script:" + name  # o servidor casa fuzzy com os arquivos

    def poll(self) -> str | None:
        """Resolve por silêncio (timer): dispara a ação exata, se houver."""
        if not self._collecting:
            return None
        if self._script_mode:
            action = self._resolve_script()
            self._reset()
            return action
        exact, _ = _lookup(tuple(self._buffer))
        self._reset()
        return exact

    def _reset(self):
        self._collecting = False
        self._buffer = []
        self._script_mode = False
        self._name_words = []

    def feed(self, words) -> tuple[list[str], list]:
        """Retorna (ações disparadas, palavras que seguem pro matcher)."""
        actions: list[str] = []
        passthrough: list = []

        for w in words:
            n = normalize(w.text)
            if not n:
                passthrough.append(w)
                continue

            if self._collecting:
                wait = WORD_WAIT_S if (self._buffer or self._script_mode) else ARM_TIMEOUT_S
                if w.start > self._last_end + wait:
                    # janela do comando fechou antes desta palavra
                    if self._script_mode:
                        actions.append(self._resolve_script())
                    else:
                        exact, _ = _lookup(tuple(self._buffer))
                        if exact:
                            actions.append(exact)
                    self._reset()
                    # a palavra atual segue o fluxo normal (abaixo)

            if not self._collecting:
                if fuzz.ratio(n, self.wake) >= MATCH_MIN:
                    self._collecting = True
                    self._buffer = []
                    self._last_end = w.end
                else:
                    passthrough.append(w)
                continue

            # coletando o comando
            if self._script_mode:
                # nome do roteiro: captura livre (fillers fora, resto entra)
                if n not in FILLERS:
                    self._name_words.append(n)
                self._last_end = w.end
                continue
            if n in FILLERS:
                self._last_end = w.end
                continue
            canon = _canonicalize(n)
            if canon == "roteiro" and not self._buffer:
                self._script_mode = True
                self._last_end = w.end
                continue
            if canon is None:
                # palavra fora do vocabulário: se já dava comando, dispara e
                # devolve a palavra ao fluxo; senão é ruído, segue esperando
                exact, _ = _lookup(tuple(self._buffer))
                if exact:
                    actions.append(exact)
                    self._reset()
                    passthrough.append(w)
                continue

            self._buffer.append(canon)
            self._last_end = w.end
            exact, extendable = _lookup(tuple(self._buffer))
            if exact and not extendable:
                actions.append(exact)
                self._reset()
            elif not exact and not extendable:
                self._reset()  # sequência não leva a nada

        return actions, passthrough
