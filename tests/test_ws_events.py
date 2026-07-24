"""Valida eventos novos: level (VU) e scripts_changed (recarga).

Roda com o servidor no ar: uv run python tests/test_ws_events.py
"""

import asyncio
import json
import os
import time
from pathlib import Path

import websockets

SCRIPT = Path(__file__).parent.parent / "roteiros" / "bras-cubas.md"


async def main():
    async with websockets.connect("ws://localhost:8710/ws") as ws:
        got_level = False
        got_changed = False

        # dispara uma edição no roteiro (mtime) daqui a pouco
        async def touch():
            await asyncio.sleep(0.5)
            os.utime(SCRIPT, (time.time(), time.time()))

        asyncio.ensure_future(touch())

        deadline = asyncio.get_event_loop().time() + 8
        while asyncio.get_event_loop().time() < deadline and not (got_level and got_changed):
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 2))
            except asyncio.TimeoutError:
                continue
            if msg["type"] == "level" and not got_level:
                got_level = True
                print(f"[ok] level: rms={msg['rms']}")
            elif msg["type"] == "scripts_changed":
                got_changed = True
                print(f"[ok] scripts_changed: {msg['names']}")

        assert got_level, "nenhum evento level recebido"
        assert got_changed, "nenhum evento scripts_changed recebido"
        print("eventos ok")


if __name__ == "__main__":
    asyncio.run(main())
