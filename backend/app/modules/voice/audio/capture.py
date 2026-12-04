from __future__ import annotations

import queue
import threading

BLOCK_FRAMES = 480
RATE = 48_000
MAX_BLOCKS = 50


def _pcm(unit: float) -> int:
    scaled = int(round(unit * 32767.0))
    if scaled > 32767:
        return 32767
    if scaled < -32768:
        return -32768
    return scaled


def resample_to_16k(samples: list[float] | list[int], rate: int = RATE) -> list[int]:
    """Linear group-average resampler from an integer ratio to 16 kHz."""
    count = len(samples)
    if count == 0:
        return []
    target = 16_000
    if rate == target:
        return [_pcm(float(sample)) for sample in samples]
    if rate > target and rate % target == 0:
        factor = rate // target
        usable = count - (count % factor)
        output: list[int] = []
        append = output.append
        for index in range(0, usable, factor):
            total = 0.0
            for offset in range(factor):
                total += float(samples[index + offset])
            append(_pcm(total / factor))
        return output
    ratio = target / float(rate)
    produced = max(1, int(count * ratio))
    output = []
    append = output.append
    last = count - 1
    for index in range(produced):
        position = index / ratio
        left = int(position)
        if left >= last:
            append(_pcm(float(samples[last])))
            continue
        fraction = position - left
        mixed = float(samples[left]) * (1.0 - fraction) + float(samples[left + 1]) * fraction
        append(_pcm(mixed))
    return output


def rms(samples: list[int] | list[float], *, unit: bool = False) -> float:
    count = len(samples)
    if count == 0:
        return 0.0
    total = 0.0
    for sample in samples:
        value = float(sample)
        total += value * value
    mean = (total / count) ** 0.5
    if not unit:
        mean /= 32768.0
    return 1.0 if mean > 1.0 else mean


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
                self.blocks.put(indata.reshape(-1).tolist())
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
