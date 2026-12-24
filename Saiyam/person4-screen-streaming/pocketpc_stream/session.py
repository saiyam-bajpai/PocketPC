"""One screen-stream session per connected phone. Transport independent."""
import asyncio
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress

from . import capture
from .protocol import StreamParams, message, pack_frame

log = logging.getLogger(__name__)

CAPTURE_RETRY_SECONDS = 3.0  # covers short failures such as a UAC prompt
STATS_EVERY_SECONDS = 2.0


class _Worker:
    """Owns the capturer. Every method runs on the session's single capture thread."""

    def __init__(self, factory):
        self._factory = factory
        self._capturer = None

    def next_frame(self, params):
        if self._capturer is None:
            self._capturer = self._factory()
        return self._capturer.next_frame(params)

    def close(self):
        if self._capturer is not None:
            self._capturer.close()
            self._capturer = None


class StreamSession:
    """Create one per authenticated connection.

    send_json(dict) and send_binary(bytes) are async callables from the transport.
    is_allowed() returns False when screen viewing is disabled or the device revoked.
    Call handle_message() for incoming messages and close() when the connection ends.
    """

    def __init__(self, send_json, send_binary, *, is_allowed=lambda: True,
                 capture_factory=capture.Capturer,
                 monitor_lister=capture.list_monitors,
                 ack_timeout=5.0, send_timeout=5.0, max_in_flight=2):
        self._send_json = send_json
        self._send_binary = send_binary
        self._is_allowed = is_allowed
        self._capture_factory = capture_factory
        self._monitor_lister = monitor_lister
        self._ack_timeout = ack_timeout
        self._send_timeout = send_timeout
        self._max_in_flight = max_in_flight

        self._lock = asyncio.Lock()
        self._task = None
        self._stop_requested = False
        self._params = StreamParams()
        self._stream_id = 0
        self._pending = {}  # seq -> time the capture of that frame started
        self._ack_event = asyncio.Event()
        self._latencies = []
        self._first_frame_ms = None
        self._started_at = 0.0
        self._closed = False

    @property
    def is_streaming(self) -> bool:
        return self._task is not None and not self._task.done()

    async def handle_message(self, msg: dict) -> bool:
        """Returns False if the message is not a stream message."""
        type_ = msg.get("type") if isinstance(msg, dict) else None
        if not isinstance(type_, str) or not type_.startswith("stream."):
            return False
        if type_ == "stream.ack":
            self._on_ack(msg)
            return True
        async with self._lock:
            if self._closed:
                return True
            if type_ == "stream.stop":
                await self._stop("requested")
            elif not self._is_allowed():
                await self._stop("permission_denied")
                await self._error("PERMISSION_DENIED", "screen viewing is disabled")
            elif type_ == "stream.start":
                await self._start(msg)
            elif type_ == "stream.config":
                try:
                    self._params = self._params.updated(msg)
                except ValueError as exc:
                    await self._error("INVALID_ARGUMENT", str(exc))
            elif type_ == "stream.monitors":
                try:
                    monitors = await asyncio.to_thread(self._monitor_lister)
                except Exception:
                    log.exception("could not list monitors")
                    await self._error("CAPTURE_FAILED", "could not list monitors")
                else:
                    await self._send_json(message("stream.monitors", monitors=monitors))
            else:
                await self._error("UNKNOWN_TYPE", type_)
        return True

    async def close(self) -> None:
        """Connection lost or closing: stop capture at once, send nothing."""
        self._closed = True
        async with self._lock:
            await self._stop(None)

    async def _start(self, msg):
        try:
            params = StreamParams().updated(msg)
        except ValueError as exc:
            await self._error("INVALID_ARGUMENT", str(exc))
            return
        await self._stop("restarted")
        self._params = params
        self._stream_id += 1
        self._pending.clear()
        self._latencies.clear()
        self._first_frame_ms = None
        self._stop_requested = False
        self._started_at = time.monotonic()
        await self._send_json(message(
            "stream.started", stream_id=self._stream_id, fps=params.fps,
            quality=params.quality, monitor=params.monitor))
        self._task = asyncio.create_task(self._run(self._stream_id))

    async def _stop(self, reason):
        task, self._task = self._task, None
        if task is None or task.done():
            return
        self._stop_requested = True
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        if reason is not None:
            await self._notify_stopped(self._stream_id, reason)

    def _on_ack(self, msg):
        seq = msg.get("seq")
        if msg.get("stream_id") != self._stream_id or type(seq) is not int:
            return
        sent_at = self._pending.pop(seq, None)
        if sent_at is None:
            return
        now = time.monotonic()
        self._latencies.append((now - sent_at) * 1000)
        if self._first_frame_ms is None:
            self._first_frame_ms = round((now - self._started_at) * 1000)
        self._ack_event.set()

    async def _run(self, stream_id):
        loop = asyncio.get_running_loop()
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capture")
        worker = _Worker(self._capture_factory)
        reason = error = None
        seq = 0
        failing_since = None
        window_start, window_cpu = time.monotonic(), time.process_time()
        frames = sent_bytes = 0
        try:
            while not self._stop_requested:
                if not self._is_allowed():
                    reason, error = "permission_denied", "PERMISSION_DENIED"
                    break
                tick = time.monotonic()
                if self._pending and tick - min(self._pending.values()) > self._ack_timeout:
                    reason = "ack_timeout"
                    break

                if tick - window_start >= STATS_EVERY_SECONDS:
                    elapsed = tick - window_start
                    cpu = time.process_time() - window_cpu
                    latencies, self._latencies = self._latencies, []
                    await asyncio.wait_for(self._send_json(message(
                        "stream.stats", stream_id=stream_id,
                        fps=round(frames / elapsed, 1),
                        kbps=round(sent_bytes * 8 / elapsed / 1000),
                        latency_ms=round(sum(latencies) / len(latencies)) if latencies else None,
                        first_frame_ms=self._first_frame_ms,
                        cpu_percent=round(100 * cpu / elapsed / (os.cpu_count() or 1), 1),
                    )), self._send_timeout)
                    window_start, window_cpu = tick, time.process_time()
                    frames = sent_bytes = 0

                # Flow control: never queue old frames on a slow network.
                if len(self._pending) >= self._max_in_flight:
                    self._ack_event.clear()
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self._ack_event.wait(), 0.1)
                    continue

                params = self._params
                try:
                    frame = await loop.run_in_executor(executor, worker.next_frame, params)
                    failing_since = None
                except ValueError:
                    reason, error = "error", "INVALID_MONITOR"
                    break
                except Exception:
                    log.exception("screen capture failed")
                    failing_since = failing_since or tick
                    if tick - failing_since >= CAPTURE_RETRY_SECONDS:
                        reason, error = "error", "CAPTURE_FAILED"
                        break
                    executor.submit(worker.close)  # reopen on the next try
                    await asyncio.sleep(0.5)
                    continue

                if frame is not None:
                    seq += 1
                    packet = pack_frame(stream_id, seq, int(time.time() * 1000),
                                        frame.width, frame.height, frame.jpeg)
                    self._pending[seq] = tick
                    await asyncio.wait_for(self._send_binary(packet), self._send_timeout)
                    frames += 1
                    sent_bytes += len(packet)

                await asyncio.sleep(max(0.0, 1 / params.fps - (time.monotonic() - tick)))
        except Exception:
            log.info("stream send failed", exc_info=True)
            reason = "connection_lost"
        finally:
            executor.submit(worker.close)
            executor.shutdown(wait=False)

        if reason is not None:
            if error:
                with suppress(Exception):
                    await asyncio.wait_for(self._error(error, reason), self._send_timeout)
            await self._notify_stopped(stream_id, reason)

    async def _notify_stopped(self, stream_id, reason):
        with suppress(Exception):
            await asyncio.wait_for(self._send_json(message(
                "stream.stopped", stream_id=stream_id, reason=reason)), self._send_timeout)

    async def _error(self, code, detail):
        await self._send_json(message("stream.error", code=code, detail=detail))
