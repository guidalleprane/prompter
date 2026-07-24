"""Reproduces the symptom: repeating a line makes the cursor overshoot/oscillate.

Feeds word by word (like the real ASR), speaking 0..N, then going back and
re-reading. Prints the cursor trajectory so spurious jumps are visible.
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
    text = (Path(__file__).parent.parent / "roteiros" / "lorem.md").read_text(encoding="utf-8")
    toks = tokenize(text)
    m = ScriptMatcher(text)

    clock = [0.0]

    def feed_one(word):
        clock[0] += 0.38
        return m.feed([W(word, clock[0] - 0.38, clock[0])])

    traj = []

    for i in range(25):
        st = feed_one(toks[i])
        traj.append((f"read {i}", st["cursor"], st["state"]))

    clock[0] += 1.4  # the pause that happens for real before a retake
    print("--- 1.4 s pause; repeating from word 12 ---")
    jump_at = None
    for i in range(12, 30):
        st = feed_one(toks[i])
        if jump_at is None and st["cursor"] <= i + 2 and st["cursor"] >= 12:
            jump_at = i
        traj.append((f"re-read {i}", st["cursor"], st["state"]))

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
        print(f"{label:>12}: cursor={cursor:3d} (d={delta:+3d}) {state}{mark}")
        max_jump = max(max_jump, abs(delta))
        prev = cursor

    print(f"\nlargest jump: {max_jump} words; large oscillations: {oscillations}")
    print(f"go-back detected while re-reading word {jump_at} (lower is better; was 15)")
    print(f"final cursor: {m.cursor} (expected ~30)")


if __name__ == "__main__":
    main()
