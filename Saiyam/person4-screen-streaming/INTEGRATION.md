# Connection and integration guide (Person 4: screen streaming)

## 1. Who does what
| Part | Owner |
|---|---|
| Capture, JPEG, frame delivery, FPS/resolution, stream start/stop | Person 4 (this folder) |
| WebSocket, TLS, discovery, pairing, authentication, revocation | Person 3 |
| Feature permission ("screen viewing on/off"), PC agent app | Person 2 |
| Viewer screen: rendering, zoom, pan, landscape | Person 1 |

## 2. Protocol (proposal: agree with Persons 1 and 3 in Week 1)
JSON text messages: `{"v": 1, "type": "...", ...}`. Person 3's transport must reject other versions.

Phone to PC:

| type | fields |
|---|---|
| `stream.start` | optional `max_width` (320-1920, 1280), `max_height` (180-1080, 720), `fps` (1-30, 20), `quality` (20-90, 60), `monitor` (1 = first, 0 = all) |
| `stream.config` | any of the start fields; applies while streaming |
| `stream.stop` | none |
| `stream.ack` | `stream_id`, `seq` (from the frame header) |
| `stream.monitors` | none |

PC to phone:

| type | fields |
|---|---|
| `stream.started` | `stream_id`, `fps`, `quality`, `monitor` |
| `stream.stopped` | `stream_id`, `reason`: requested, restarted, permission_denied, ack_timeout, connection_lost, error |
| `stream.stats` | every ~2 s: `fps`, `kbps`, `latency_ms`, `first_frame_ms`, `cpu_percent` |
| `stream.error` | `code`: PERMISSION_DENIED, INVALID_ARGUMENT, INVALID_MONITOR, CAPTURE_FAILED, UNKNOWN_TYPE; `detail` |
| `stream.monitors` | `monitors`: list of `{monitor, width, height}` |

Binary message = one frame: 24-byte big-endian header, then the JPEG.

| offset | size | field |
|---|---|---|
| 0 | 2 | `PP` |
| 2 | 1 | version (1) |
| 3 | 1 | flags (0) |
| 4 | 4 | stream_id |
| 8 | 4 | seq |
| 12 | 8 | timestamp, ms since 1970 (PC clock) |
| 20 | 2 | width |
| 22 | 2 | height |

Flow control: at most 2 frames are unacknowledged. With no ack for 5 s the stream stops.

## 3. With Person 3 (transport and security)
Create one session per connection, **only after authentication succeeds**.

```python
from pocketpc_stream import StreamSession

async def on_authenticated(conn, device):
    session = StreamSession(
        send_json=conn.send_json,      # async, takes a dict
        send_binary=conn.send_bytes,   # async, takes bytes
        is_allowed=lambda: permissions.screen_enabled() and not device.revoked,
    )
    try:
        async for msg in conn.json_messages():
            if await session.handle_message(msg):
                continue
            await router.handle(msg)   # everything that is not stream.*
    finally:
        await session.close()          # stops capture immediately
```
`conn`, `device`, `permissions` and `router` are placeholders for the team's own objects.

Requirements for the transport:
- `send_*` must be safe when called from more than one task, and safe to cancel.
- Allow messages of at least 4 MB from PC to phone.
- Run a WebSocket heartbeat (ping) so a dead connection is noticed, then end the loop so `close()` runs. On a static screen no frames are sent, so the heartbeat is what detects a lost phone.
- On revocation, close the connection.

## 4. With Person 2 (Windows agent)
- `is_allowed` must read Person 2's screen-viewing permission. It is checked continuously, so turning it off stops a live stream. Keep it fast and non-blocking.
- The default `is_allowed` returns True. **Always pass the real check.**
- Add `mss` and `Pillow` to the agent's installer, and use Python 3.11 or newer.
- Capture runs on its own thread, so it does not block the agent's asyncio loop.

## 5. With Person 1 (Flutter app)
Copy `mobile/screen_stream_client.dart` into `lib/`.

```dart
final client = ScreenStreamClient((text) => socket.add(text));
socket.listen(client.handleMessage);   // or call it from Person 3's dispatcher

StreamFrame? current;
client.frames.listen((frame) {
  if (!mounted) return;
  setState(() => current = frame);
  WidgetsBinding.instance.addPostFrameCallback((_) => client.ack(frame));
});
client.start();

// in build():
current == null
    ? const CircularProgressIndicator()
    : InteractiveViewer(child: Image.memory(current!.jpeg, gaplessPlayback: true));

// when the viewer closes or the app is paused:
client.stop();
```
Also: `socket.listen` can only be attached once, so share one dispatcher with the other features. Show `events` of type `stream.error` and `stream.stopped` to the user. Release builds need the `android.permission.INTERNET` permission.

## 6. Integration order
1. Week 1: agree on section 2.
2. Weeks 3-4: run the dev server (EXPLANATION.md), Person 1 connects the viewer to it.
3. Weeks 5-6: replace the dev server with Person 3's transport and Person 2's permission check.
4. Weeks 7-8: run the checklist below on real devices.

## 7. Acceptance checklist
- [ ] 720p at 15+ FPS while the screen is changing
- [ ] First frame within 2 s
- [ ] Closing the viewer stops capture
- [ ] Turning Wi-Fi off stops capture
- [ ] Unpaired or revoked phone gets no frames
- [ ] Disabling screen viewing stops a live stream
- [ ] Cursor position is correct at 100% and 150% display scaling
- [ ] Second monitor works
- [ ] Lock screen / UAC prompt gives a clear error or recovers
