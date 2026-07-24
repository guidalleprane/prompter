"""Matches heard words against the script (fuzzy, local window, accepts going back)."""

import re
import time
import unicodedata
from collections import deque

from rapidfuzz import fuzz

# how far the search window looks behind/ahead of the cursor (in words)
BACK_WINDOW = 30
FWD_WINDOW = 45
TAIL = 5            # how many recent words anchor the match
MIN_AVG = 0.72      # minimum mean score to accept a match
MIN_GOOD = 3        # tail words that must score high
JUMP_PENALTY = 12   # long jumps demand a better match
LOST_AFTER_S = 2.5  # speaking without matching for this long → "improvising"
RESTART_GAP_S = 0.7     # speech pause that suggests "I slipped, let me redo"
RESTART_WINDOW_S = 2.5  # how long after the pause the go-back stays aggressive


def normalize(token: str) -> str:
    t = unicodedata.normalize("NFD", token.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", t)


def tokenize(text: str) -> list[str]:
    """Tokenization shared with the view: whitespace split of the raw text."""
    return [w for w in re.split(r"\s+", text) if w]


SENT_END_RE = re.compile(r"[.!?…]['\")\]]*$")


def boundaries(text: str) -> tuple[list[int], list[int]]:
    """Sentence-start and paragraph-start indices (the edit's cut points)."""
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
        self.cursor = 0  # index of the next word to be spoken
        self.heard: deque = deque(maxlen=8)  # (norm_text, end_time)
        self.last_match_at = time.monotonic()
        self.state = "silence"  # tracking | lost | silence
        self._last_heard_end: float | None = None  # audio clock
        self._restart_until = -1.0  # post-pause window of aggressive go-back
        self._now_audio = 0.0
        # callback(audio_time, index) when a match accepts a long jump back —
        # that is retake detection, used by the recording markers
        self.on_jump = None

    def feed(self, words) -> dict:
        """Takes confirmed HeardWords; returns the state for broadcast."""
        if words:
            # a pause in speech arms the "likely take repetition" window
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
        """Last start ≤ from_idx; if already at its beginning, the one before."""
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
        """Start BEFORE the current block (not the current block's start)."""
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
        """Start of the last paragraph — ready to read the outro."""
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
        """Estimated words/second from the latest confirmations."""
        if len(self.heard) < 3:
            return 0.0
        ts = [t for _, t in self.heard]
        span = ts[-1] - ts[0]
        if span <= 0.2:
            return 0.0
        return min(6.0, (len(ts) - 1) / span)

    def probe(self, texts: list[str]) -> int | None:
        """Speculative cursor from the ASR's NOT-YET-CONFIRMED tail.

        Stateless and forward-only: it feeds the view's scrolling (which
        self-corrects if the tail gets revised). The real cursor, commands
        and markers still wait for confirmation — the bar here is looser
        on purpose.
        """
        tail = [normalize(t) for t in texts]
        tail = [t for t in tail if t][-TAIL:]
        if len(tail) < 2:
            return None
        lo = self.cursor
        hi = min(len(self.norm) - 1, self.cursor + 20)
        # never advance more than what was HEARD (+ confirmation-latency
        # slack) — otherwise unspoken words crawl up the screen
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
            # the LAST heard word anchors the target: without it matching
            # well, the rest is extrapolation — which turns into text climbing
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
        # continuation failed: may be "slipped, redoing" — a dedicated
        # detector that reacts in 3 words instead of waiting the long tail out
        return self._match_repetition()

    def _match_continuation(self) -> bool:
        tail = [n for n, _ in list(self.heard)[-TAIL:]]
        if len(tail) < MIN_GOOD:
            return False

        lo = max(len(tail) - 1, self.cursor - BACK_WINDOW)
        hi = min(len(self.norm) - 1, self.cursor + FWD_WINDOW)
        best_j, best_score = -1, 0.0

        for j in range(lo, hi + 1):
            # align the heard tail so it ends on script word j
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
            # a long jump (went back/skipped) needs a more convincing match
            dist = abs(j - (self.cursor - 1))
            need = MIN_AVG + (0.10 if dist > JUMP_PENALTY else 0.0)
            if avg >= need and avg > best_score:
                best_j, best_score = j, avg

        if best_j < 0:
            return False
        self._accept(best_j)
        return True

    def _match_repetition(self) -> bool:
        """Backwards-only, high bar — take repetition.

        Normally requires 3 words; right after a pause (people who slip
        pause before restarting) it accepts 2 distinctive, unambiguous
        words — shaving ~0.5 s off the go-back.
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
            return False  # the passage appears twice behind: wait for the next word
        self._accept(hits[0][1])
        return True

    def _accept(self, j: int):
        moved_back = (self.cursor - 1) - j
        self.cursor = j + 1
        if moved_back > 5:
            if self.on_jump is not None:
                # the retake started ~at the first words of the matched tail
                ts = [t for _, t in self.heard]
                at = ts[-min(3, len(ts))] - 0.4 if ts else 0.0
                self.on_jump(max(0.0, at), j)
            # a real go-back: history from before the slip only hurts —
            # a mixed tail causes spurious jumps on the next words
            recent = list(self.heard)[-3:]
            self.heard.clear()
            self.heard.extend(recent)
