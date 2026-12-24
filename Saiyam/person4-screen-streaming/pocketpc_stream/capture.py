"""Screen capture and JPEG encoding.

A Capturer must be created, used and closed on the same thread (mss requirement).
"""
import io
import sys
from dataclasses import dataclass

import mss
from PIL import Image, ImageDraw

from .protocol import StreamParams

_Mss = getattr(mss, "MSS", None) or mss.mss


def _enable_dpi_awareness() -> None:
    """Make Windows report real pixels, so the cursor lines up with the image."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


def _cursor_position():
    """Mouse position on the virtual desktop, or None if it cannot be read."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    point = wintypes.POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
        return None
    return point.x, point.y


@dataclass(frozen=True)
class Frame:
    width: int
    height: int
    jpeg: bytes


def list_monitors() -> list[dict]:
    with _Mss() as sct:
        return [{"monitor": i, "width": m["width"], "height": m["height"]}
                for i, m in enumerate(sct.monitors) if i > 0]


def encode_jpeg(image: Image.Image, params: StreamParams, cursor=None) -> Frame:
    """Shrink to fit inside max_width x max_height (never enlarge), then encode."""
    scale = min(1.0, params.max_width / image.width, params.max_height / image.height)
    if scale < 1.0:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(size, Image.Resampling.BILINEAR)
    if cursor is not None:
        # mss does not capture the mouse pointer, so draw one for the phone user.
        x, y = cursor[0] * scale, cursor[1] * scale
        if 0 <= x < image.width and 0 <= y < image.height:
            shape = [(0, 0), (0, 17), (4, 13), (7, 19), (10, 18), (7, 12), (12, 12)]
            ImageDraw.Draw(image).polygon(
                [(x + dx, y + dy) for dx, dy in shape], fill="white", outline="black")
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=params.quality)
    return Frame(image.width, image.height, buffer.getvalue())


class Capturer:
    def __init__(self):
        _enable_dpi_awareness()
        self._sct = _Mss()
        self._last = None

    def next_frame(self, params: StreamParams,
                   skip_unchanged: bool = True) -> Frame | None:
        """Grab the screen. Returns None if nothing changed since the last call."""
        monitors = self._sct.monitors
        if not 0 <= params.monitor < len(monitors):
            raise ValueError("monitor does not exist")
        area = monitors[params.monitor]
        shot = self._sct.grab(area)
        cursor = _cursor_position()
        if cursor is not None:
            cursor = (cursor[0] - area["left"], cursor[1] - area["top"])
        raw = bytes(shot.bgra)
        current = (params, cursor, raw)
        if skip_unchanged and current == self._last:
            return None  # idle screen: save CPU and Wi-Fi
        image = Image.frombytes("RGB", shot.size, raw, "raw", "BGRX")
        frame = encode_jpeg(image, params, cursor)
        self._last = current
        return frame

    def close(self) -> None:
        self._sct.close()
