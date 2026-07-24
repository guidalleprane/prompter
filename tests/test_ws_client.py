"""Cliente WebSocket de fumaça: load, seek, pause/resume.

Roda com o servidor no ar: uv run python tests/test_ws_client.py
"""

import asyncio
import json

import websockets


async def main():
    async with websockets.connect("ws://localhost:8710/ws") as ws:
        async def send(obj):
            await ws.send(json.dumps(obj))

        async def recv_pos(timeout=5.0):
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
                if msg["type"] == "pos":
                    return msg

        await send({"type": "load", "name": "bras-cubas"})
        pos = await recv_pos()
        assert pos["cursor"] == 0, pos
        print(f"[ok] load: {pos}")

        await send({"type": "seek", "index": 42})
        pos = await recv_pos()
        assert pos["cursor"] == 42, pos
        print(f"[ok] seek: {pos}")

        await send({"type": "pause"})
        pos = await recv_pos()
        assert pos["state"] == "paused", pos
        print(f"[ok] pause: {pos}")

        await send({"type": "resume"})
        pos = await recv_pos()
        assert pos["state"] != "paused", pos
        print(f"[ok] resume: {pos}")

    print("websocket ok")


if __name__ == "__main__":
    asyncio.run(main())
