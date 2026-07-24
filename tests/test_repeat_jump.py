"""Reproduz o sintoma: repetir uma frase faz o cursor pular demais/oscilar.

Feed palavra a palavra (como o ASR real), falando 0..N, voltando e refalando.
Imprime a trajetória do cursor pra enxergar saltos espúrios.
"""

from dataclasses import dataclass
from pathlib import Path

from prompter.matcher import ScriptMatcher, tokenize


@dataclass
class W:
    text: str
    start: float
    end: float


def main():
    text = (Path(__file__).parent.parent / "roteiros" / "bras-cubas.md").read_text(encoding="utf-8")
    toks = tokenize(text)
    m = ScriptMatcher(text)

    clock = [0.0]

    def feed_one(word):
        clock[0] += 0.38
        return m.feed([W(word, clock[0] - 0.38, clock[0])])

    traj = []

    # fala as palavras 0..24
    for i in range(25):
        st = feed_one(toks[i])
        traj.append((f"fala {i}", st["cursor"], st["state"]))

    # errou! PAUSA (como acontece de verdade) e refala da palavra 12
    clock[0] += 1.4
    print("--- pausa de 1,4s; repetindo da palavra 12 ---")
    jump_at = None
    for i in range(12, 30):
        st = feed_one(toks[i])
        if jump_at is None and st["cursor"] <= i + 2 and st["cursor"] >= 12:
            jump_at = i
        traj.append((f"refala {i}", st["cursor"], st["state"]))

    prev = 0
    max_jump = 0
    oscillations = 0
    direction = 0
    for label, cursor, state in traj:
        delta = cursor - prev
        if delta:
            new_dir = 1 if delta > 0 else -1
            if direction and new_dir != direction and abs(delta) > 3:
                oscillations += 1
            direction = new_dir
        mark = " <<<" if abs(delta) > 6 else ""
        print(f"{label:>10}: cursor={cursor:3d} (d={delta:+3d}) {state}{mark}")
        max_jump = max(max_jump, abs(delta))
        prev = cursor

    print(f"\nmaior salto: {max_jump} palavras; oscilacoes grandes: {oscillations}")
    print(f"volta detectada na refala da palavra {jump_at} (quanto menor, melhor; era 15)")
    print(f"cursor final: {m.cursor} (esperado ~30)")


if __name__ == "__main__":
    main()
