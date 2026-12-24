"""Acts like the phone: starts a stream, acknowledges frames, prints statistics.

    python -m dev.test_client --seconds 15
"""
import argparse
import asyncio
import json
import time
from pathlib import Path

from websockets.asyncio.client import connect

from pocketpc_stream.protocol import message, unpack_frame


async def run(url: str, seconds: float, save: str | None = "first_frame.jpg") -> dict:
    result = {"frames": 0, "first_frame_ms": None, "width": 0, "height": 0, "errors": []}
    async with connect(url, max_size=8 * 1024 * 1024) as ws:
        started = time.monotonic()
        await ws.send(json.dumps(message("stream.start")))
        while (left := started + seconds - time.monotonic()) > 0:
            try:
                data = await asyncio.wait_for(ws.recv(), left)
            except TimeoutError:
                break
            if isinstance(data, str):
                info = json.loads(data)
                print(info)
                if info["type"] == "stream.error":
                    result["errors"].append(info["code"])
                    break
                continue
            frame = unpack_frame(data)
            await ws.send(json.dumps(message(
                "stream.ack", stream_id=frame["stream_id"], seq=frame["seq"])))
            if result["frames"] == 0:
                result["first_frame_ms"] = round((time.monotonic() - started) * 1000)
                result["width"], result["height"] = frame["width"], frame["height"]
                if save:
                    Path(save).write_bytes(frame["jpeg"])
            result["frames"] += 1
        await ws.send(json.dumps(message("stream.stop")))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:8765")
    parser.add_argument("--seconds", type=float, default=10)
    args = parser.parse_args()
    print(asyncio.run(run(args.url, args.seconds)))
