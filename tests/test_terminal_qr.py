"""Terminal QR rendering, including the non-Unicode fallback.

Run directly: uv run python tests/test_terminal_qr.py
"""

from io import StringIO

from prompter.terminal_qr import print_startup_view, render_qr, supports_unicode


class EncodedBuffer(StringIO):
    def __init__(self, encoding: str):
        super().__init__()
        self._encoding = encoding

    @property
    def encoding(self) -> str:
        return self._encoding


def check(name, condition):
    print(f"[{'ok' if condition else 'FAILED'}] {name}")
    return condition


def main():
    results = []

    rendered = render_qr("http://192.168.1.10:8710", unicode=True)
    results.append(check("Unicode QR uses block glyphs",
                         any(glyph in rendered for glyph in "▀▄█")))
    results.append(check("Unicode QR contains no ASCII modules", "#" not in rendered))
    results.append(check("Unicode QR packs two module rows", len(rendered.splitlines()) < 30))

    stream = EncodedBuffer("ascii")
    results.append(check("ASCII stream rejects block glyphs", not supports_unicode(stream)))
    print_startup_view("http://192.168.1.10:8710", stream)
    output = stream.getvalue()
    try:
        output.encode("ascii")
        ascii_only = True
    except UnicodeEncodeError:
        ascii_only = False
    results.append(check("ASCII fallback contains no Unicode", ascii_only))
    results.append(check("ASCII startup keeps the text URL",
                         "http://192.168.1.10:8710" in output))
    results.append(check("ASCII fallback renders QR modules", "##" in output))

    stream = EncodedBuffer("utf-8")
    results.append(check("UTF-8 stream accepts block glyphs", supports_unicode(stream)))
    print_startup_view("http://10.0.0.8:9000", stream)
    output = stream.getvalue()
    results.append(check("Unicode startup keeps the text URL",
                         "view:  http://10.0.0.8:9000" in output))
    results.append(check("Unicode startup renders QR modules",
                         any(glyph in output for glyph in "▀▄█")))

    if not all(results):
        raise SystemExit(1)
    print("all scenarios passed")


if __name__ == "__main__":
    main()
