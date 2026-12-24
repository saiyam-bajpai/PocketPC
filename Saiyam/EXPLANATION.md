# My work: screen streaming and advanced data (Person 4)

## Goal
Show the Windows PC screen on the phone over local Wi-Fi: 720p, 15+ FPS, first frame within 2 s, and no capture after the viewer closes.

## How it works
1. The phone sends `stream.start`.
2. The PC grabs the screen (mss), draws the mouse pointer, shrinks the image and encodes JPEG (Pillow).
3. The frame goes to the phone as one binary message.
4. The phone displays it and sends `stream.ack`.
5. `stream.stop`, disconnect, missing acks or a removed permission end the capture.

## Files
| File | Purpose |
|---|---|
| `pocketpc_stream/protocol.py` | Message version, settings limits, binary frame format |
| `pocketpc_stream/capture.py` | Screen grab, cursor, resize, JPEG, monitor list |
| `pocketpc_stream/session.py` | Start/stop/config, FPS, flow control, statistics, cleanup |
| `pocketpc_stream/transfer.py` | V1.0 clipboard and file transfer building blocks, not connected |
| `mobile/screen_stream_client.dart` | Phone-side frame receiver |
| `dev/` | Temporary test server, test client, benchmark |
| `tests/` | Automated tests |

## Design decisions
- **JPEG frames over WebSocket:** simple and enough for the MVP.
- **Ack-based flow control:** a slow network lowers FPS instead of building up delay.
- **Skip unchanged screens:** an idle PC sends nothing, so FPS reads 0 when nothing moves. This is expected.
- **One capture thread per stream:** mss must be used on the thread that created it.
- **Settings are clamped:** the phone cannot request a huge resolution or FPS.

## Run it (Windows PowerShell, inside this folder)
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest
python -m dev.dev_server          # terminal 1
python -m dev.test_client         # terminal 2 (activate .venv again); saves first_frame.jpg
python -m dev.benchmark           # play a video while it runs
```
For a real phone: `python -m dev.dev_server --host 0.0.0.0 --token <secret>`, then connect to `ws://<PC-IP>:8765/?token=<secret>`. This is unencrypted: use a trusted network and stop it afterwards.

## What has been verified
On a Linux virtual display (not Windows, not a phone, not real Wi-Fi):
- 10 automated tests pass.
- A moving 1080p screen streamed at 720p at about 19 FPS (target setting 20), first frame under 0.1 s.
- The Dart client passed `dart analyze` and received frames from the Python server.

Not yet verified: Windows capture, cursor and display scaling, Flutter rendering, Wi-Fi performance, clipboard.

## My measurements (fill in from the Windows PC and phone)
| Setting | FPS | Latency ms | First frame ms | CPU % | kbps |
|---|---|---|---|---|---|
| 540p, quality 60 | | | | | |
| 720p, quality 60 | | | | | |
| 1080p, quality 60 | | | | | |

`latency_ms` is capture start to acknowledgement received, so it needs no clock sync.

## V1.0 (later)
- **WebRTC:** would give video compression (H.264/VP8) and much lower bandwidth, for example with `aiortc` on the PC and `flutter_webrtc` on the phone. It needs signalling over Person 3's channel. Do it only if JPEG measurements miss the targets.
- **Multi-monitor:** already supported through `monitor` and `stream.monitors`; needs testing.
- **Clipboard and files:** `transfer.py` has safe-name checks, size limits and SHA-256 verification. Before release it needs protocol messages, a permission toggle, PC-side approval and a security review.
- **Faster capture:** DXGI (`dxcam`) can replace mss if Windows capture is too slow.
