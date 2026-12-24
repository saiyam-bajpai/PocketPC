"""Measure capture + encode speed on this PC (no network).

    python -m dev.benchmark          # play a video full screen for realistic sizes
"""
import csv
import os
import time

from pocketpc_stream.capture import Capturer
from pocketpc_stream.protocol import StreamParams

PRESETS = {"540p": (960, 540), "720p": (1280, 720), "1080p": (1920, 1080)}


def main(seconds: float = 10.0):
    rows = []
    for label, (width, height) in PRESETS.items():
        for quality in (45, 60, 75):
            params = StreamParams(max_width=width, max_height=height, quality=quality)
            capturer = Capturer()
            frames = total = 0
            start, cpu = time.monotonic(), time.process_time()
            while time.monotonic() - start < seconds:
                frame = capturer.next_frame(params, skip_unchanged=False)
                frames += 1
                total += len(frame.jpeg)
            elapsed = time.monotonic() - start
            capturer.close()
            rows.append({
                "preset": label, "quality": quality,
                "max_fps": round(frames / elapsed, 1),
                "avg_kb": round(total / max(frames, 1) / 1024, 1),
                "mbps_at_15fps": round(total / max(frames, 1) * 8 * 15 / 1e6, 1),
                "cpu_percent": round(100 * (time.process_time() - cpu) / elapsed
                                     / (os.cpu_count() or 1), 1),
            })
            print(rows[-1])
    with open("benchmark.csv", "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
