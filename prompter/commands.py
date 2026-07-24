"""Voice commands with a fluent grammar: "prompter, back to the paragraph".

After the wake word, words are canonicalized (synonyms + fuzzy matching),
articles/prepositions are dropped, and the resulting sequence is matched
against phrase patterns — so "skip the sentence", "make the font bigger"
and their equivalents in any locale work the way people actually speak.
Words consumed by a command never reach the matcher.

Everything language-specific (fillers, synonyms, patterns) lives in
prompter/locales/ — one module per language.
"""

from rapidfuzz import fuzz

from .locales import DEFAULT, Locale, get_locale
from .matcher import normalize

MATCH_MIN = 80        # min fuzz.ratio to recognize the wake word / vocabulary
ARM_TIMEOUT_S = 3.0   # audio-time to start the command after the wake word
WORD_WAIT_S = 0.8     # wait for one more word extending the sequence


class CommandDetector:
    def __init__(self, wake: str = "prompter", locale: Locale | str = DEFAULT):
        self.locale = get_locale(locale)
        self.wake = normalize(wake)
        self._collecting = False
        self._buffer: list[str] = []
        self._last_end = 0.0  # audio-time of the command's last useful word
        # "prompter, script <name>": free capture of a name that is, by
        # definition, outside the vocabulary
        self._script_mode = False
        self._name_words: list[str] = []

    @property
    def has_pending(self) -> bool:
        return self._collecting and (bool(self._buffer) or self._script_mode)

    def _canonicalize(self, n: str) -> str | None:
        best, best_score = None, 0
        for word, canon in self.locale.canon.items():
            score = fuzz.ratio(n, word)
            if score >= MATCH_MIN and score > best_score:
                best, best_score = canon, score
        return best

    def _lookup(self, buffer: tuple) -> tuple[str | None, bool]:
        """(exact action for this buffer, is there a longer pattern extending it?)"""
        exact = self.locale.patterns.get(buffer)
        extendable = any(
            len(p) > len(buffer) and p[: len(buffer)] == buffer
            for p in self.locale.patterns
        )
        return exact, extendable

    def _resolve_script(self) -> str:
        name = " ".join(self._name_words)
        if not name:
            return "script_next"  # bare "prompter, script": cycle to the next
        if name in self.locale.script_prev:
            return "script_prev"
        if name in self.locale.script_next:
            return "script_next"
        return "script:" + name  # the server fuzzy-matches against the files

    def poll(self) -> str | None:
        """Resolve on silence (timer): fire the exact action, if any."""
        if not self._collecting:
            return None
        if self._script_mode:
            action = self._resolve_script()
            self._reset()
            return action
        exact, _ = self._lookup(tuple(self._buffer))
        self._reset()
        return exact

    def _reset(self):
        self._collecting = False
        self._buffer = []
        self._script_mode = False
        self._name_words = []

    def feed(self, words) -> tuple[list[str], list]:
        """Returns (actions fired, words that pass through to the matcher)."""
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
                    # the command window closed before this word
                    if self._script_mode:
                        actions.append(self._resolve_script())
                    else:
                        exact, _ = self._lookup(tuple(self._buffer))
                        if exact:
                            actions.append(exact)
                    self._reset()
                    # the current word follows the normal flow (below)

            if not self._collecting:
                if fuzz.ratio(n, self.wake) >= MATCH_MIN:
                    self._collecting = True
                    self._buffer = []
                    self._last_end = w.end
                else:
                    passthrough.append(w)
                continue

            # collecting the command
            if self._script_mode:
                # script name: free capture (fillers out, everything else in)
                if n not in self.locale.fillers:
                    self._name_words.append(n)
                self._last_end = w.end
                continue
            if n in self.locale.fillers:
                self._last_end = w.end
                continue
            canon = self._canonicalize(n)
            if canon == self.locale.script_word and not self._buffer:
                self._script_mode = True
                self._last_end = w.end
                continue
            if canon is None:
                # word outside the vocabulary: if the buffer already resolves
                # to a command, fire it and hand the word back to the flow;
                # otherwise it's noise, keep waiting
                exact, _ = self._lookup(tuple(self._buffer))
                if exact:
                    actions.append(exact)
                    self._reset()
                    passthrough.append(w)
                continue

            self._buffer.append(canon)
            self._last_end = w.end
            exact, extendable = self._lookup(tuple(self._buffer))
            if exact and not extendable:
                actions.append(exact)
                self._reset()
            elif not exact and not extendable:
                self._reset()  # sequence leads nowhere
        return actions, passthrough
