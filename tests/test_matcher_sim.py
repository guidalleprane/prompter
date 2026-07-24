"""Simulação do matcher: erros de ASR, voltar trecho, improviso, retomada.

Roda direto: uv run python tests/test_matcher_sim.py
"""

import re
import time
from dataclasses import dataclass
from pathlib import Path

from prompter.matcher import ScriptMatcher, tokenize


@dataclass
class W:
    text: str
    start: float
    end: float


def main():
    text = (Path(__file__).parent.parent / "roteiros" / "lorem.md").read_text(encoding="utf-8")
    m = ScriptMatcher(text)
    toks = tokenize(text)
    print(f"{len(toks)} palavras no roteiro")

    clock = [0.0]

    def speak(words):
        out = []
        for w in words:
            clock[0] += 0.4
            out.append(W(w, clock[0] - 0.4, clock[0]))
        return out

    # fala as primeiras 30 palavras, com erros de ASR no meio
    spoken = list(toks[:30])
    spoken[5] = "imagem"  # erro de ASR (era "consectetur")
    spoken[12] = "xis"    # erro forte (era "incididunt")
    st = None
    for i in range(0, 30, 3):
        st = m.feed(speak(spoken[i : i + 3]))
    ok1 = 27 <= st["cursor"] <= 31 and st["state"] == "tracking"
    print(f"[{'ok' if ok1 else 'FALHOU'}] 30 palavras com 2 erros: cursor={st['cursor']} state={st['state']} wps={st['wps']:.2f}")

    # "errei, volta": repete da palavra 15 em diante
    for i in range(15, 27, 3):
        st = m.feed(speak([re.sub(r"[^\w]", "", x) for x in toks[i : i + 3]]))
    ok2 = 24 <= st["cursor"] <= 28
    print(f"[{'ok' if ok2 else 'FALHOU'}] voltou pra 15 e refalou ate 27: cursor={st['cursor']} state={st['state']}")

    # improviso: palavras fora do roteiro → deve congelar (lost), cursor parado
    before = st["cursor"]
    for _ in range(3):
        st = m.feed(speak(["banana", "abacaxi", "chuchu"]))
    time.sleep(2.7)
    st = m.feed(speak(["pera", "uva", "melancia"]))
    ok3 = abs(st["cursor"] - before) <= 2 and st["state"] == "lost"
    print(f"[{'ok' if ok3 else 'FALHOU'}] improviso: cursor={st['cursor']} (era {before}) state={st['state']}")

    # retoma o roteiro de onde estava
    for i in range(27, 39, 3):
        st = m.feed(speak(toks[i : i + 3]))
    ok4 = 36 <= st["cursor"] <= 40 and st["state"] == "tracking"
    print(f"[{'ok' if ok4 else 'FALHOU'}] retomada: cursor={st['cursor']} state={st['state']}")

    # probe especulativo: cauda não confirmada casa à frente sem mexer no estado
    cur = m.cursor
    soft = m.probe(list(toks[cur : cur + 3]))
    ok5 = soft is not None and cur + 2 <= soft <= cur + 4 and m.cursor == cur
    print(f"[{'ok' if ok5 else 'FALHOU'}] probe com 3 palavras à frente: soft={soft} (cursor intacto={m.cursor == cur})")
    ok6 = m.probe(["banana", "abacaxi", "chuchu"]) is None
    print(f"[{'ok' if ok6 else 'FALHOU'}] probe com improviso: None")

    # probe não pode subir mais do que foi ouvido (palavra não falada subindo)
    m2 = ScriptMatcher("alfa bravo charlie delta eco foxtrot golf hotel india juliet kilo lima")
    m2.seek(2)
    ok7 = m2.probe(["charlie", "delta"]) == 4
    print(f"[{'ok' if ok7 else 'FALHOU'}] probe perto: casa (cursor 2 + 'charlie delta' -> 4)")
    ok8 = m2.probe(["golf", "hotel"]) is None
    print(f"[{'ok' if ok8 else 'FALHOU'}] probe longe demais pro que foi ouvido: None (teto)")
    ok9 = m2.probe(["charlie", "xis"]) is None
    print(f"[{'ok' if ok9 else 'FALHOU'}] última palavra ouvida não casa: None (âncora)")

    if not all([ok1, ok2, ok3, ok4, ok5, ok6, ok7, ok8, ok9]):
        raise SystemExit(1)
    print("todos os cenarios passaram")


if __name__ == "__main__":
    main()
