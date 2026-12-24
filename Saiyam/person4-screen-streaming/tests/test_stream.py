import asyncio
import hashlib

import pytest
from PIL import Image

from pocketpc_stream import StreamSession
from pocketpc_stream.capture import Frame, encode_jpeg
from pocketpc_stream.protocol import StreamParams, pack_frame, unpack_frame
from pocketpc_stream.transfer import FileReceiver, read_chunks, safe_name


class FakeCapturer:
    instances = []

    def __init__(self):
        self.grabs, self.closed = 0, False
        FakeCapturer.instances.append(self)

    def next_frame(self, params):
        if params.monitor > 1:
            raise ValueError("no such monitor")
        self.grabs += 1
        return Frame(4, 2, b"jpeg")

    def close(self):
        self.closed = True


class Phone:
    def __init__(self, auto_ack=False, **options):
        FakeCapturer.instances.clear()
        self.json, self.frames, self.auto_ack = [], [], auto_ack
        self.session = StreamSession(self.send_json, self.send_binary,
                                     capture_factory=FakeCapturer, **options)

    async def send_json(self, data):
        self.json.append(data)

    async def send_binary(self, data):
        frame = unpack_frame(data)
        self.frames.append(frame)
        if self.auto_ack:
            await self.session.handle_message(
                {"type": "stream.ack", "stream_id": frame["stream_id"], "seq": frame["seq"]})

    async def start(self, **fields):
        await self.session.handle_message({"type": "stream.start", "fps": 30, **fields})
        await asyncio.sleep(0.3)

    def of(self, type_):
        return [m for m in self.json if m["type"] == type_]


def run(coroutine):
    return asyncio.run(coroutine)


def test_frame_round_trip():
    frame = unpack_frame(pack_frame(1, 2, 3, 640, 360, b"abc"))
    assert (frame["seq"], frame["width"], frame["jpeg"]) == (2, 640, b"abc")
    with pytest.raises(ValueError):
        unpack_frame(b"bad")


def test_params_are_clamped_and_validated():
    params = StreamParams().updated({"fps": 500, "quality": 1, "max_width": 99999})
    assert (params.fps, params.quality, params.max_width) == (30, 20, 1920)
    for bad in ({"fps": "20"}, {"fps": True}, {"monitor": -1}):
        with pytest.raises(ValueError):
            StreamParams().updated(bad)


def test_encode_keeps_aspect_ratio():
    frame = encode_jpeg(Image.new("RGB", (2560, 1600)), StreamParams(), cursor=(10, 10))
    assert (frame.width, frame.height) == (1152, 720)
    assert frame.jpeg.startswith(b"\xff\xd8")


def test_stream_and_stop_releases_capture():
    async def scenario():
        phone = Phone(auto_ack=True)
        await phone.start()
        assert len(phone.frames) >= 3
        await phone.session.handle_message({"type": "stream.stop"})
        count = len(phone.frames)
        await asyncio.sleep(0.2)
        assert len(phone.frames) == count
        assert FakeCapturer.instances[0].closed
        assert phone.of("stream.stopped")[0]["reason"] == "requested"

    run(scenario())


def test_disconnect_stops_capture():
    async def scenario():
        phone = Phone(auto_ack=True)
        await phone.start()
        await phone.session.close()
        await asyncio.sleep(0.1)
        assert not phone.session.is_streaming
        assert FakeCapturer.instances[0].closed
        assert not phone.of("stream.stopped")

    run(scenario())


def test_unacknowledged_frames_are_limited_then_time_out():
    async def scenario():
        phone = Phone(ack_timeout=0.5)
        await phone.start()
        assert len(phone.frames) == 2
        await asyncio.sleep(0.6)
        assert phone.of("stream.stopped")[0]["reason"] == "ack_timeout"
        assert FakeCapturer.instances[0].closed

    run(scenario())


def test_permission_denied_and_revocation():
    async def scenario():
        allowed = [False]
        phone = Phone(auto_ack=True, is_allowed=lambda: allowed[0])
        await phone.start()
        assert not phone.frames and phone.of("stream.error")[0]["code"] == "PERMISSION_DENIED"
        allowed[0] = True
        await phone.start()
        assert phone.frames
        allowed[0] = False
        await asyncio.sleep(0.2)
        assert not phone.session.is_streaming

    run(scenario())


def test_missing_monitor_is_reported():
    async def scenario():
        phone = Phone()
        await phone.start(monitor=5)
        assert phone.of("stream.error")[0]["code"] == "INVALID_MONITOR"

    run(scenario())


def test_other_messages_are_left_alone():
    async def scenario():
        assert await Phone().session.handle_message({"type": "volume.set"}) is False

    run(scenario())


def test_file_transfer_safety(tmp_path):
    for bad in ("../x", "a\\b", "C:x", "CON.txt", "..", ""):
        with pytest.raises(ValueError):
            safe_name(bad)
    receiver = FileReceiver(tmp_path, max_bytes=10)
    with pytest.raises(ValueError):
        receiver.begin("big.bin", 11, "0" * 64)
    for expected in ("a.txt", "a (1).txt"):
        key = receiver.begin("a.txt", 3, hashlib.sha256(b"abc").hexdigest())
        receiver.write(key, b"abc")
        assert receiver.finish(key).name == expected
    assert b"".join(read_chunks(tmp_path, "a.txt")) == b"abc"
    key = receiver.begin("b.txt", 3, "0" * 64)
    receiver.write(key, b"abc")
    with pytest.raises(ValueError):
        receiver.finish(key)
    assert not list(tmp_path.glob("*.part"))
