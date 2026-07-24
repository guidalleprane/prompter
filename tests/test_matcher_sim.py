"""Matcher simulation: ASR errors, going back, improvising, resuming.

Run directly: uv run python tests/test_matcher_sim.py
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
    print(f"{len(toks)} words in the script")

    clock = [0.0]

    def speak(words):
        out = []
        for w in words:
            clock[0] += 0.4
            out.append(W(w, clock[0] - 0.4, clock[0]))
        return out

    spoken = list(toks[:30])
    spoken[5] = "imagem"  # mild ASR error
    spoken[12] = "xis"    # severe ASR error
    st = None
    for i in range(0, 30, 3):
        st = m.feed(speak(spoken[i : i + 3]))
    ok1 = 27 <= st["cursor"] <= 31 and st["state"] == "tracking"
    print(f"[{'ok' if ok1 else 'FAILED'}] 30 words with 2 errors: cursor={st['cursor']} state={st['state']} wps={st['wps']:.2f}")

    for i in range(15, 27, 3):
        st = m.feed(speak([re.sub(r"[^\w]", "", x) for x in toks[i : i + 3]]))
    ok2 = 24 <= st["cursor"] <= 28
    print(f"[{'ok' if ok2 else 'FAILED'}] went back to 15 and re-read to 27: cursor={st['cursor']} state={st['state']}")

    before = st["cursor"]
    for _ in range(3):
        st = m.feed(speak(["banana", "abacaxi", "chuchu"]))
    time.sleep(2.7)
    st = m.feed(speak(["pera", "uva", "melancia"]))
    ok3 = abs(st["cursor"] - before) <= 2 and st["state"] == "lost"
    print(f"[{'ok' if ok3 else 'FAILED'}] improvising freezes: cursor={st['cursor']} (was {before}) state={st['state']}")

    for i in range(27, 39, 3):
        st = m.feed(speak(toks[i : i + 3]))
    ok4 = 36 <= st["cursor"] <= 40 and st["state"] == "tracking"
    print(f"[{'ok' if ok4 else 'FAILED'}] resumed: cursor={st['cursor']} state={st['state']}")

    cur = m.cursor
    soft = m.probe(list(toks[cur : cur + 3]))
    ok5 = soft is not None and cur + 2 <= soft <= cur + 4 and m.cursor == cur
    print(f"[{'ok' if ok5 else 'FAILED'}] probe 3 words ahead: soft={soft} (cursor untouched={m.cursor == cur})")
    ok6 = m.probe(["banana", "abacaxi", "chuchu"]) is None
    print(f"[{'ok' if ok6 else 'FAILED'}] probe while improvising: None")

    m2 = ScriptMatcher("alfa bravo charlie delta eco foxtrot golf hotel india juliet kilo lima")
    m2.seek(2)
    ok7 = m2.probe(["charlie", "delta"]) == 4
    print(f"[{'ok' if ok7 else 'FAILED'}] probe nearby: matches (cursor 2 + 'charlie delta' -> 4)")
    ok8 = m2.probe(["golf", "hotel"]) is None
    print(f"[{'ok' if ok8 else 'FAILED'}] probe further than what was heard: None (cap)")
    ok9 = m2.probe(["charlie", "xis"]) is None
    print(f"[{'ok' if ok9 else 'FAILED'}] last heard word doesn't match: None (anchor)")

    if not all([ok1, ok2, ok3, ok4, ok5, ok6, ok7, ok8, ok9]):
        raise SystemExit(1)
    print("all scenarios passed")


if __name__ == "__main__":
    main()
