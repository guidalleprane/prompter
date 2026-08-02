"""Render the web view's URL as a QR code for the startup terminal."""

from __future__ import annotations

import sys
from typing import TextIO

import qrcode


def supports_unicode(stream: TextIO) -> bool:
    """Return whether *stream* can encode the block glyphs used by the QR."""
    encoding = getattr(stream, "encoding", None)
    if not encoding:
        return True
    try:
        "▀▄█".encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def render_qr(url: str, *, unicode: bool) -> str:
    """Build a compact terminal QR, using plain ASCII as a safe fallback."""
    qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()

    if not unicode:
        return "\n".join("".join("##" if cell else "  " for cell in row)
                         for row in matrix)

    # Pack two module rows into one terminal row. The final matrix is always
    # odd-sized, so append a light row to preserve the bottom quiet zone.
    lines = []
    for row_index in range(0, len(matrix), 2):
        top = matrix[row_index]
        bottom = matrix[row_index + 1] if row_index + 1 < len(matrix) else [False] * len(top)
        lines.append("".join(
            "█" if upper and lower else "▀" if upper else "▄" if lower else " "
            for upper, lower in zip(top, bottom)
        ))
    return "\n".join(lines)


def print_startup_view(url: str, stream: TextIO = sys.stdout) -> None:
    """Print the scannable view URL while retaining its textual form."""
    print(f"\n  view:  {url}  (open it on the iPad)\n", file=stream)
    print(render_qr(url, unicode=supports_unicode(stream)), file=stream)
    print(file=stream)
