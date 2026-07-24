"""Voice-command locales: one module per language.

A locale packs everything language-specific about the command grammar:
filler words, the synonym -> canonical map, the phrase patterns and the
script-switching words. The pattern values (actions) are language-neutral
strings handled by main.py, so adding a language never touches the server.

To add a language: create a module here defining LOCALE and register it in
LOCALES below.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Locale:
    code: str            # CLI value: --language pt
    name: str            # human-readable label
    asr_language: str    # language code passed to faster-whisper
    fillers: frozenset   # words ignored inside a command ("volta O parágrafo")
    canon: dict          # synonym -> canonical word
    patterns: dict       # tuple of canonicals -> action
    script_word: str     # canonical that opens script-name capture
    script_prev: frozenset  # captured names meaning "previous script"
    script_next: frozenset  # captured names meaning "next script"


from . import en, pt_br  # noqa: E402  (these modules import Locale above)

LOCALES: dict[str, Locale] = {loc.code: loc for loc in (pt_br.LOCALE, en.LOCALE)}
DEFAULT = "pt"


def get_locale(locale: "Locale | str") -> Locale:
    if isinstance(locale, Locale):
        return locale
    try:
        return LOCALES[locale]
    except KeyError:
        raise ValueError(
            f"unknown locale {locale!r}; available: {', '.join(sorted(LOCALES))}"
        ) from None
