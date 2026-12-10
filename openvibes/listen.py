"""Listen to a bar through the computer's microphone (PortAudio via
``sounddevice``: ALSA/PulseAudio/PipeWire on Linux, WASAPI/MME on Windows).

``StrikeDetector`` takes blocks of samples and returns a recording each time the
bar is struck: a sudden jump in level, above both the room's noise and whatever
was still ringing. ``Microphone`` runs it on a live input stream and also keeps a
short rolling buffer for a live spectrum display. Nothing here touches the
network: it's the local half of the tuning app (``openvibes listen``, and the
"this computer" microphone in ``openvibes app``)."""

from __future__ import annotations

import queue
import threading
from collections import deque
from typing import Callable

import numpy as np


class StrikeDetector:
    def __init__(self, rate: int, seconds: float = 3.0, preroll: float = 0.05, warmup: float = 1.0):
        self.rate = rate
        self.seconds = seconds
        self.preroll = preroll
        self.ring = np.zeros(int(rate * (seconds + preroll + 1.0)), dtype=np.float32)
        self.w = 0
        self.floor = 1e-4
        self.recent = 1e-4
        self.capturing = -1
        self.strike_at = 0
        self.cooldown = int(rate * warmup)   # devices glitch as they start

    def push(self, block: np.ndarray) -> np.ndarray | None:
        block = np.asarray(block, dtype=np.float32).ravel()
        n = len(self.ring)
        idx = (self.w + np.arange(len(block))) % n
        self.ring[idx] = block
        start_of_block = self.w
        self.w = (self.w + len(block)) % n
        rms = float(np.sqrt(np.mean(block.astype(float) ** 2))) if len(block) else 0.0
        prev = self.recent
        self.recent = 0.9 * self.recent + 0.1 * rms
        if self.capturing >= 0:
            self.capturing -= len(block)
            if self.capturing < 0:
                return self._finish()
            return None
        if self.cooldown > 0:
            self.cooldown -= len(block)
            return None
        if rms > max(8 * self.floor, 1.8 * prev, 0.004):
            self.capturing = int(self.rate * self.seconds)
            self.strike_at = start_of_block
            return None
        if rms < 3 * self.floor:
            self.floor = 0.995 * self.floor + 0.005 * rms
        return None

    def _finish(self) -> np.ndarray:
        n = len(self.ring)
        pre = int(self.rate * self.preroll)
        length = pre + int(self.rate * self.seconds)
        idx = (self.strike_at - pre + np.arange(length)) % n
        self.capturing = -1
        self.cooldown = int(self.rate * 0.5)
        return self.ring[idx].copy()

    @property
    def level(self) -> float:
        return self.recent


def devices() -> list[dict]:
    import sounddevice as sd
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            out.append({"index": i, "name": d["name"], "rate": d["default_samplerate"],
                        "default": i == sd.default.device[0]})
    return out


class Microphone:
    """A live input stream feeding a StrikeDetector; ``on_strike(samples, rate)``
    is called from a worker thread for every strike."""

    def __init__(self, on_strike: Callable[[np.ndarray, int], None], device=None, rate: int | None = None,
                 seconds: float = 3.0, block: int = 1024):
        import sounddevice as sd

        info = sd.query_devices(device, "input")
        self.rate = int(rate or info["default_samplerate"])
        self.device = device
        self.detector = StrikeDetector(self.rate, seconds)
        self.on_strike = on_strike
        self.recent = deque(maxlen=int(self.rate * 0.75) // block + 1)   # for the live spectrum
        self.q: queue.Queue = queue.Queue()
        self.stream = sd.InputStream(device=device, channels=1, samplerate=self.rate, blocksize=block,
                                     dtype="float32", callback=self._cb)
        self._stop = threading.Event()
        self.worker = threading.Thread(target=self._run, daemon=True)

    def _cb(self, indata, frames, t, status):
        self.q.put(indata[:, 0].copy())

    def _run(self):
        while not self._stop.is_set():
            try:
                blk = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            self.recent.append(blk)
            rec = self.detector.push(blk)
            if rec is not None:
                try:
                    self.on_strike(rec, self.rate)
                except Exception as e:  # never kill the audio thread
                    print(f"strike handler failed: {e}")

    def start(self):
        self.worker.start()
        self.stream.start()
        return self

    def stop(self):
        self._stop.set()
        self.stream.stop()
        self.stream.close()

    def spectrum(self, fmin=50.0, fmax=12000.0, points=400):
        """Latest ~0.75 s as a log-frequency spectrum in dB (for display)."""
        if not self.recent:
            return None
        x = np.concatenate(list(self.recent)).astype(float)
        win = x * np.hanning(len(x))
        spec = np.abs(np.fft.rfft(win, 1 << int(np.ceil(np.log2(len(win) * 2)))))
        fr = np.fft.rfftfreq((len(spec) - 1) * 2, 1 / self.rate)
        fq = np.geomspace(fmin, min(fmax, self.rate / 2 * 0.98), points)
        db = 20 * np.log10(np.interp(fq, fr, spec) / (len(x) / 4) + 1e-9)
        return fq, db
