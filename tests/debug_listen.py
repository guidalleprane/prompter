"""Listens to the WS for a few seconds and dumps level/heard/pos — diagnostics."""

import asyncio
import json
import sys

import websockets


async def main(seconds=8):
    seen = {"level": 0, "heard": [], "pos": None, "max_rms": 0.0}
    async with websockets.connect("ws://localhost:8710/ws") as ws:
        try:
            end = asyncio.get_event_loop().time() + seconds
            while asyncio.get_event_loop().time() < end:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 2))
                if msg["type"] == "level":
                    seen["level"] += 1
                    seen["max_rms"] = max(seen["max_rms"], msg["rms"])
                elif msg["type"] == "heard":
                    seen["heard"] += msg["words"]
                elif msg["type"] == "pos":
                    seen["pos"] = msg
        except asyncio.TimeoutError:
            pass
    print(f"levels received: {seen['level']} (max rms {seen['max_rms']})")
    print(f"words heard: {seen['heard'][-30:]}")
    print(f"last pos: {seen['pos']}")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 8))
