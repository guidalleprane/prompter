"""Casa as palavras ouvidas com o roteiro (fuzzy, janela local, aceita voltar)."""

import re
import time
import unicodedata
from collections import deque

from rapidfuzz import fuzz

# quanto a janela de busca olha pra trás/frente do cursor (em palavras)
BACK_WINDOW = 30
FWD_WINDOW = 45
TAIL = 5            # quantas palavras recentes usamos pra ancorar
MIN_AVG = 0.72      # score médio mínimo pra aceitar um casamento
MIN_GOOD = 3        # palavras da cauda com score alto
JUMP_PENALTY = 12   # saltos grandes exigem casamento melhor
LOST_AFTER_S = 2.5  # falando sem casar por esse tempo → "improvisando"
RESTART_GAP_S = 0.7     # pausa na fala que sugere "errei, vou repetir"
RESTART_WINDOW_S = 2.5  # por quanto tempo depois da pausa a volta fica agressiva


def normalize(token: str) -> str:
    t = unicodedata.normalize("NFD", token.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", t)


def tokenize(text: str) -> list[str]:
    """Tokenização compartilhada com a view: split por whitespace do texto cru."""
    return [w for w in re.split(r"\s+", text) if w]


SENT_END_RE = re.compile(r"[.!?…]['\")\]]*$")


def boundaries(text: str) -> tuple[list[int], list[int]]:
    """Índices de início de frase e de parágrafo (pontos de corte da edição)."""
    sent, para = [], []
    idx = 0
    for par in re.split(r"\n\s*\n", text):
        toks = [t for t in re.split(r"\s+", par) if t]
        if not toks:
            continue
        para.append(idx)
        sent.append(idx)
        for k, t in enumerate(toks[:-1]):
            if SENT_END_RE.search(t):
                sent.append(idx + k + 1)
        idx += len(toks)
    return sent, para


class ScriptMatcher:
    def __init__(self, text: str):
        self.tokens = tokenize(text)
        self.norm = [normalize(t) for t in self.tokens]
        self.sent_starts, self.para_starts = boundaries(text)
        self.cursor = 0  # índice da próxima palavra a ser falada
        self.heard: deque = deque(maxlen=8)  # (norm_text, end_time)
        self.last_match_at = time.monotonic()
        self.state = "silence"  # tracking | lost | silence
        self._last_heard_end: float | None = None  # relógio de áudio
        self._restart_until = -1.0  # janela pós-pausa de volta agressiva
        self._now_audio = 0.0
        # callback(tempo_audio, indice) quando o casamento aceita uma volta
        # grande — é a detecção de retake, usada pelos marcadores de gravação
        self.on_jump = None

    def feed(self, words) -> dict:
        """Recebe HeardWords confirmadas; retorna o estado pra broadcast."""
        if words:
            # pausa na fala arma a janela de "provável repetição de take"
            if (self._last_heard_end is not None
                    and words[0].start - self._last_heard_end >= RESTART_GAP_S):
                self._restart_until = words[0].start + RESTART_WINDOW_S
            self._last_heard_end = words[-1].end
            self._now_audio = words[-1].end
        for w in words:
            n = normalize(w.text)
            if n:
                self.heard.append((n, w.end))

        matched = self._try_match()
        now = time.monotonic()
        if matched:
            self.last_match_at = now
            self.state = "tracking"
        elif now - self.last_match_at > LOST_AFTER_S:
            self.state = "lost"

        return self.status()

    def seek(self, index: int):
        self.cursor = max(0, min(index, len(self.tokens) - 1))
        self.heard.clear()
        self.last_match_at = time.monotonic()
        self.state = "tracking"
        self._restart_until = -1.0

    def _prev_boundary(self, starts: list[int], from_idx: int) -> int:
        """Último início ≤ from_idx; se já estamos no começo dele, o anterior."""
        target = 0
        for s in starts:
            if s <= from_idx:
                target = s
            else:
                break
        if from_idx - target < 2:
            prev = 0
            for s in starts:
                if s < target:
                    prev = s
                else:
                    break
            target = prev
        return target

    def back_sentence(self):
        self.seek(self._prev_boundary(self.sent_starts, self.cursor))

    def back_paragraph(self):
        self.seek(self._prev_boundary(self.para_starts, self.cursor))

    def _strict_prev(self, starts: list[int], from_idx: int) -> int:
        """Início ANTERIOR ao bloco atual (não o início do atual)."""
        cur = 0
        for s in starts:
            if s <= from_idx:
                cur = s
            else:
                break
        prev = 0
        for s in starts:
            if s < cur:
                prev = s
            else:
                break
        return prev

    def prev_sentence(self):
        self.seek(self._strict_prev(self.sent_starts, self.cursor))

    def prev_paragraph(self):
        self.seek(self._strict_prev(self.para_starts, self.cursor))

    def fwd_paragraph(self):
        for s in self.para_starts:
            if s > self.cursor:
                self.seek(s)
                return
        self.to_end()

    def fwd_sentence(self):
        for s in self.sent_starts:
            if s > self.cursor:
                self.seek(s)
                return
        self.to_end()

    def to_end(self):
        """Início do último parágrafo — pronto pra ler o encerramento."""
        if self.para_starts:
            self.seek(self.para_starts[-1])

    def status(self) -> dict:
        return {
            "type": "pos",
            "cursor": self.cursor,
            "wps": self._speed(),
            "state": self.state,
        }

    def _speed(self) -> float:
        """Palavras/segundo estimadas das últimas confirmações."""
        if len(self.heard) < 3:
            return 0.0
        ts = [t for _, t in self.heard]
        span = ts[-1] - ts[0]
        if span <= 0.2:
            return 0.0
        return min(6.0, (len(ts) - 1) / span)

    def probe(self, texts: list[str]) -> int | None:
        """Cursor especulativo da cauda AINDA NÃO CONFIRMADA do ASR.

        Sem estado e só pra frente: alimenta a rolagem da view (que corrige
        sozinha se a cauda for revisada). O cursor real, os comandos e os
        marcadores continuam esperando confirmação — aqui o critério é mais
        frouxo de propósito.
        """
        tail = [normalize(t) for t in texts]
        tail = [t for t in tail if t][-TAIL:]
        if len(tail) < 2:
            return None
        lo = self.cursor
        hi = min(len(self.norm) - 1, self.cursor + 20)
        # o avanço não pode ser maior do que o que foi OUVIDO (+ folga da
        # latência de confirmação) — senão palavra não falada sobe na tela
        max_adv = len(tail) + 2
        best_j, best = -1, 0.0
        for j in range(lo, hi + 1):
            if j - (self.cursor - 1) > max_adv:
                break
            scores = []
            for k, heard in enumerate(reversed(tail)):
                sj = j - k
                if sj < 0 or not self.norm[sj]:
                    scores.append(0.0)
                    continue
                scores.append(fuzz.ratio(heard, self.norm[sj]) / 100.0)
            # a ÚLTIMA palavra ouvida ancora o alvo: sem ela casar bem, o
            # resto é extrapolação — e extrapolação aqui vira texto subindo
            if scores[0] < 0.8:
                continue
            avg = sum(scores) / len(scores)
            good = sum(1 for s in scores if s >= 0.8)
            if good >= min(2, len(tail)) and avg >= 0.70 and avg > best:
                best_j, best = j, avg
        return best_j + 1 if best_j >= 0 else None

    def _try_match(self) -> bool:
        if self._match_continuation():
            return True
        # continuação falhou: pode ser "errei, repete" — detector dedicado, que
        # reage em 3 palavras em vez de esperar a cauda longa se renovar
        return self._match_repetition()

    def _match_continuation(self) -> bool:
        tail = [n for n, _ in list(self.heard)[-TAIL:]]
        if len(tail) < MIN_GOOD:
            return False

        lo = max(len(tail) - 1, self.cursor - BACK_WINDOW)
        hi = min(len(self.norm) - 1, self.cursor + FWD_WINDOW)
        best_j, best_score = -1, 0.0

        for j in range(lo, hi + 1):
            # alinha a cauda ouvida terminando na palavra j do roteiro
            scores = []
            for k, heard in enumerate(reversed(tail)):
                sj = j - k
                if sj < 0 or not self.norm[sj]:
                    scores.append(0.0)
                    continue
                scores.append(fuzz.ratio(heard, self.norm[sj]) / 100.0)
            avg = sum(scores) / len(scores)
            good = sum(1 for s in scores if s >= 0.8)
            if good < MIN_GOOD:
                continue
            # salto grande (voltou/pulou) precisa de casamento mais convincente
            dist = abs(j - (self.cursor - 1))
            need = MIN_AVG + (0.10 if dist > JUMP_PENALTY else 0.0)
            if avg >= need and avg > best_score:
                best_j, best_score = j, avg

        if best_j < 0:
            return False
        self._accept(best_j)
        return True

    def _match_repetition(self) -> bool:
        """Só pra trás, exigência alta — repetição de take.

        Normalmente exige 3 palavras; logo depois de uma pausa (quem erra,
        pausa antes de recomeçar) aceita 2 palavras distintivas e sem
        ambiguidade — corta ~0,5s da volta.
        """
        if self._try_back_tail(3, min_each=0.85, min_avg=0.90):
            return True
        if self._now_audio <= self._restart_until:
            return self._try_back_tail(2, min_each=0.88, min_avg=0.92,
                                       require_unique=True, min_len=4)
        return False

    def _try_back_tail(self, k: int, min_each: float, min_avg: float,
                       require_unique: bool = False, min_len: int = 0) -> bool:
        tail = [n for n, _ in list(self.heard)[-k:]]
        if len(tail) < k:
            return False
        if min_len and any(len(t) < min_len for t in tail):
            return False
        lo = max(k - 1, self.cursor - BACK_WINDOW)
        hi = self.cursor - 2
        hits = []
        for j in range(lo, hi + 1):
            scores = []
            for i, heard in enumerate(reversed(tail)):
                sj = j - i
                if sj < 0 or not self.norm[sj]:
                    scores.append(0.0)
                    continue
                scores.append(fuzz.ratio(heard, self.norm[sj]) / 100.0)
            avg = sum(scores) / k
            if min(scores) >= min_each and avg >= min_avg:
                hits.append((avg, j))
        if not hits:
            return False
        hits.sort(reverse=True)
        if require_unique and len(hits) > 1 and hits[0][0] - hits[1][0] < 0.05:
            return False  # trecho aparece 2x atrás: espera a próxima palavra
        self._accept(hits[0][1])
        return True

    def _accept(self, j: int):
        moved_back = (self.cursor - 1) - j
        self.cursor = j + 1
        if moved_back > 5:
            if self.on_jump is not None:
                # o retake começou ~nas primeiras palavras da cauda que casou
                ts = [t for _, t in self.heard]
                at = ts[-min(3, len(ts))] - 0.4 if ts else 0.0
                self.on_jump(max(0.0, at), j)
            # voltou de verdade: o histórico anterior ao erro só atrapalha —
            # sem isso, a cauda mista causa saltos espúrios nas próximas palavras
            recent = list(self.heard)[-3:]
            self.heard.clear()
            self.heard.extend(recent)
