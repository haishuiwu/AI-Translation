from __future__ import annotations

import tempfile
import threading
import wave
from collections import deque
from pathlib import Path
from typing import Deque


class RollingAudioBuffer:
    """Keep a bounded window of PCM frames and write snapshots as WAV files."""

    def __init__(
        self,
        *,
        sample_rate: int,
        sample_width: int,
        channels: int,
        max_seconds: float,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.sample_width = int(sample_width)
        self.channels = int(channels)
        self.max_seconds = max(1.0, float(max_seconds))
        self._max_bytes = int(self.sample_rate * self.sample_width * self.channels * self.max_seconds)
        self._frames: Deque[bytes] = deque()
        self._size_bytes = 0
        self._lock = threading.Lock()

    def append(self, frame: bytes) -> None:
        if not frame:
            return
        data = bytes(frame)
        with self._lock:
            self._frames.append(data)
            self._size_bytes += len(data)
            self._trim_locked()

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()
            self._size_bytes = 0

    def duration_seconds(self) -> float:
        with self._lock:
            return self._duration_seconds_locked()

    def snapshot(self, duration_seconds: float) -> bytes:
        duration_seconds = max(0.1, float(duration_seconds))
        max_bytes = int(self.sample_rate * self.sample_width * self.channels * duration_seconds)
        with self._lock:
            if not self._frames:
                return b""
            chunks: list[bytes] = []
            remaining = max_bytes
            for frame in reversed(self._frames):
                if remaining <= 0:
                    break
                if len(frame) <= remaining:
                    chunks.append(frame)
                    remaining -= len(frame)
                else:
                    chunks.append(frame[-remaining:])
                    remaining = 0
            chunks.reverse()
            return b"".join(chunks)

    def write_snapshot_wav(self, duration_seconds: float, *, min_seconds: float = 0.3) -> Path | None:
        data = self.snapshot(duration_seconds)
        if not data:
            return None
        min_bytes = int(self.sample_rate * self.sample_width * self.channels * max(0.0, min_seconds))
        if len(data) < min_bytes:
            return None

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as buffer:
            path = Path(buffer.name)
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(self.channels)
            handle.setsampwidth(self.sample_width)
            handle.setframerate(self.sample_rate)
            handle.writeframes(data)
        return path

    def _trim_locked(self) -> None:
        while self._size_bytes > self._max_bytes and self._frames:
            frame = self._frames.popleft()
            self._size_bytes -= len(frame)

    def _duration_seconds_locked(self) -> float:
        bytes_per_second = self.sample_rate * self.sample_width * self.channels
        if bytes_per_second <= 0:
            return 0.0
        return self._size_bytes / bytes_per_second
