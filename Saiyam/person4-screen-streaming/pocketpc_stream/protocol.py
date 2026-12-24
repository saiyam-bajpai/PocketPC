"""Stream messages and the binary frame format.

Proposal to agree with Person 3, who owns the versioned JSON protocol.
"""
import struct
from dataclasses import dataclass, replace

VERSION = 1

# Big-endian: magic, version, flags, stream_id, seq, timestamp_ms, width, height
HEADER = struct.Struct("!2sBBIIQHH")
MAGIC = b"PP"

# name: (default, minimum, maximum)
LIMITS = {
    "max_width": (1280, 320, 1920),
    "max_height": (720, 180, 1080),
    "fps": (20, 1, 30),
    "quality": (60, 20, 90),
    "monitor": (1, 0, 16),  # 1 = first monitor, 0 = all monitors together
}


@dataclass(frozen=True)
class StreamParams:
    max_width: int = LIMITS["max_width"][0]
    max_height: int = LIMITS["max_height"][0]
    fps: int = LIMITS["fps"][0]
    quality: int = LIMITS["quality"][0]
    monitor: int = LIMITS["monitor"][0]

    def updated(self, message: dict) -> "StreamParams":
        """Return a copy with the message's settings, clamped to safe limits."""
        changes = {}
        for name, (_, low, high) in LIMITS.items():
            if name not in message:
                continue
            value = message[name]
            if type(value) is not int:  # also rejects bool
                raise ValueError(f"{name} must be an integer")
            if name == "monitor" and not low <= value <= high:
                raise ValueError("monitor is out of range")
            changes[name] = max(low, min(high, value))
        return replace(self, **changes)


def pack_frame(stream_id: int, seq: int, timestamp_ms: int,
               width: int, height: int, jpeg: bytes) -> bytes:
    header = HEADER.pack(MAGIC, VERSION, 0, stream_id, seq, timestamp_ms, width, height)
    return header + jpeg


def unpack_frame(data: bytes) -> dict:
    if len(data) < HEADER.size:
        raise ValueError("frame too short")
    magic, version, _, stream_id, seq, timestamp_ms, width, height = HEADER.unpack_from(data)
    if magic != MAGIC or version != VERSION:
        raise ValueError("not a PocketPC frame")
    return {"stream_id": stream_id, "seq": seq, "timestamp_ms": timestamp_ms,
            "width": width, "height": height, "jpeg": data[HEADER.size:]}


def message(type_: str, **fields) -> dict:
    return {"v": VERSION, "type": type_, **fields}
