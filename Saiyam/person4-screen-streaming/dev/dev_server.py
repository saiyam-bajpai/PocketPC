"""TEMPORARY test server. It stands in for Person 3's secure transport.

No TLS and no pairing: never ship it or merge it into the agent.
    python -m dev.dev_server                                  # this PC only
    python -m dev.dev_server --host 0.0.0.0 --token abc123    # phone on the same Wi-Fi
"""
import argparse
import asyncio
import hmac
import json
import logging
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from pocketpc_stream import StreamSession


def make_handler(token=None, **session_options):
    async def handler(ws):
        if token:
            given = parse_qs(urlsplit(ws.request.path).query).get("token", [""])[0]
            if not hmac.compare_digest(given.encode(), token.encode()):
                await ws.close(1008, "bad token")
                return

        async def send_json(data):
            await ws.send(json.dumps(data))

        session = StreamSession(send_json, ws.send, **session_options)
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                await session.handle_message(msg)
        except ConnectionClosed:
            pass
        finally:
            await session.close()

    return handler


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token")
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost") and not args.token:
        parser.error("--token is required when other devices can connect")
    logging.basicConfig(level=logging.INFO)
    async with serve(make_handler(args.token), args.host, args.port):
        print(f"DEV server on ws://{args.host}:{args.port} (Ctrl+C to stop)")
        await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
