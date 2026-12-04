from __future__ import annotations

import queue
import threading

BLOCK_FRAMES = 480
RATE = 48_000
MAX_BLOCKS = 50


def resample_to_16k(samples: list[float] | list[int], rate: int = RATE) -> list[int]:
    """Linear group-average resampler from an integer ratio to 16 kHz."""
    if not samples:
        return []
    values = [float(sample) for sample in samples]
    target = 16_000
    if rate == target:
        resampled = values
    elif rate > target and rate % target == 0:
        factor = rate // target
        resampled = [
            sum(values[index : index + factor]) / factor
            for index in range(0, len(values) - factor + 1, factor)
        ]
    else:
        ratio = target / float(rate)
        count = max(1, int(len(values) * ratio))
        resampled = []
        for index in range(count):
            position = index / ratio
            left = int(position)
            right = min(left + 1, len(values) - 1)
            fraction = position - left
            resampled.append(values[left] * (1 - fraction) + values[right] * fraction)
    return [max(-32768, min(32767, int(round(value * 32767)))) for value in resampled]


def rms(samples: list[int] | list[float]) -> float:
    if not samples:
        return 0.0
    total = sum(float(sample) ** 2 for sample in samples)
    return min(1.0, (total / len(samples)) ** 0.5 / 32768.0)


class BlockQueue:
    """Bounded callback-to-worker queue. The oldest block is dropped on overrun."""

    def __init__(self, max_blocks: int = MAX_BLOCKS) -> None:
        self._queue: queue.Queue = queue.Queue(maxsize=max_blocks)
        self._lock = threading.Lock()
        self.overruns = 0

    def put(self, block: list[float]) -> None:
        with self._lock:
            if self._queue.full():
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
                self.overruns += 1
            try:
                self._queue.put_nowait(block)
            except queue.Full:
                self.overruns += 1

    def get(self, timeout: float = 0.2) -> list[float] | None:
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def clear(self) -> None:
        with self._lock:
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    return


class CaptureStream:
    """Thin sounddevice wrapper. The callback only copies frames into the queue."""

    def __init__(self, blocks: BlockQueue, *, rate: int = RATE) -> None:
        self.blocks = blocks
        self.rate = rate
        self._stream = None
        self.available = False
        self.reason = "sounddevice is not installed."
        try:
            import sounddevice  # type: ignore

            self._sd = sounddevice
            self.available = True
            self.reason = ""
        except Exception as exc:
            self._sd = None
            self.reason = exc.__class__.__name__

    def open(self) -> bool:
        if self._sd is None:
            return False
        def callback(indata, _frames, _time, status) -> None:
            if status:
                return
            try:
                self.blocks.put([float(value) for value in indata.reshape(-1)])
            except Exception:
                return

        try:
            self._stream = self._sd.InputStream(
                samplerate=self.rate,
                channels=1,
                dtype="float32",
                blocksize=BLOCK_FRAMES,
                callback=callback,
            )
            self._stream.start()
            return True
        except Exception as exc:
            self._stream = None
            if self.rate != 16_000:
                try:
                    self.rate = 16_000
                    self._stream = self._sd.InputStream(
                        samplerate=self.rate,
                        channels=1,
                        dtype="float32",
                        blocksize=BLOCK_FRAMES,
                        callback=callback,
                    )
                    self._stream.start()
                    return True
                except Exception as retry_exc:
                    self.reason = retry_exc.__class__.__name__
                    self._stream = None
                    return False
            self.reason = exc.__class__.__name__
            return False

    def close(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is None:
            return
        try:
            stream.stop()
            stream.close()
        except Exception:
            return

    def device_name(self) -> str:
        if self._sd is None:
            return ""
        try:
            device = self._sd.query_devices(kind="input")
            return str(device.get("name") or "")
        except Exception:
            return ""
