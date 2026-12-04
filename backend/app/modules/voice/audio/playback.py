from __future__ import annotations

import threading


class Playback:
    """One output stream. stop() aborts it within one callback period."""

    def __init__(self) -> None:
        self._sd = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.available = False
        self.reason = "sounddevice is not installed."
        try:
            import sounddevice  # type: ignore

            self._sd = sounddevice
            self.available = True
            self.reason = ""
        except Exception as exc:
            self.reason = exc.__class__.__name__

    def stop(self) -> None:
        self._stop.set()
        stream = getattr(self, "_stream", None)
        if stream is not None:
            try:
                stream.abort()
            except Exception:
                pass

    def reset(self) -> None:
        self._stop.clear()

    def play(self, samples: list[float], rate: int = 22_050) -> bool:
        if self._sd is None or not samples or self._stop.is_set():
            return False
        try:
            stream = self._sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
            self._stream = stream
            stream.start()
            block = 1024
            for index in range(0, len(samples), block):
                if self._stop.is_set():
                    break
                chunk = samples[index : index + block]
                if hasattr(stream, "write"):
                    import numpy as np  # type: ignore

                    stream.write(np.array(chunk, dtype=np.float32))
            stream.stop()
            stream.close()
            return True
        except Exception as exc:
            self.reason = exc.__class__.__name__
            return False
        finally:
            self._stream = None

    def stop_requested(self) -> bool:
        return self._stop.is_set()
