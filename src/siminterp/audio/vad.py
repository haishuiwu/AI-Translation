from __future__ import annotations

import math
import threading
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional


@dataclass(slots=True)
class AudioSegment:
    data: bytes
    duration_ms: int
    forced: bool = False


class VoiceActivityDetector:
    def __init__(
        self,
        engine: str = "energy",
        aggressiveness: int = 2,
        sample_rate: int = 16000,
        sample_width: int = 2,
    ) -> None:
        self.engine = engine
        self.aggressiveness = max(0, min(3, int(aggressiveness)))
        self.sample_rate = sample_rate
        self.sample_width = sample_width
        self.fallback_reason = ""
        self._webrtcvad = None

        if engine == "webrtcvad":
            try:
                import webrtcvad  # type: ignore
            except ImportError:
                self.engine = "energy"
                self.fallback_reason = "webrtcvad is not installed; using energy VAD."
            else:
                self._webrtcvad = webrtcvad.Vad(self.aggressiveness)

    def is_speech(self, frame: bytes) -> bool:
        if not frame:
            return False
        if self.engine == "webrtcvad" and self._webrtcvad is not None:
            return bool(self._webrtcvad.is_speech(frame, self.sample_rate))
        return self._rms(frame) >= self._energy_threshold()

    def _energy_threshold(self) -> float:
        return (250, 400, 600, 850)[self.aggressiveness]

    def _rms(self, frame: bytes) -> float:
        if self.sample_width != 2:
            raise ValueError("Energy VAD currently expects 16-bit PCM audio.")
        sample_count = len(frame) // 2
        if sample_count == 0:
            return 0.0
        total = 0
        for index in range(0, len(frame) - 1, 2):
            sample = int.from_bytes(frame[index : index + 2], "little", signed=True)
            total += sample * sample
        return math.sqrt(total / sample_count)


class VADSegmenter:
    def __init__(
        self,
        detector: VoiceActivityDetector,
        frame_duration_ms: int = 30,
        pre_roll_ms: int = 300,
        end_silence_ms: int = 700,
        min_segment_ms: int = 500,
        max_segment_ms: int = 10000,
    ) -> None:
        self.detector = detector
        self.frame_duration_ms = max(10, int(frame_duration_ms))
        self.pre_roll_ms = max(0, int(pre_roll_ms))
        self.end_silence_ms = max(self.frame_duration_ms, int(end_silence_ms))
        self.min_segment_ms = max(self.frame_duration_ms, int(min_segment_ms))
        self.max_segment_ms = max(self.min_segment_ms, int(max_segment_ms))
        pre_roll_frames = max(0, self.pre_roll_ms // self.frame_duration_ms)
        self._pre_roll: Deque[bytes] = deque(maxlen=pre_roll_frames)
        self._buffer: list[bytes] = []
        self._in_speech = False
        self._silence_ms = 0
        self._segment_ms = 0
        self._lock = threading.Lock()

    @property
    def current_segment_ms(self) -> int:
        return self._segment_ms

    def process_frame(self, frame: bytes, speech: Optional[bool] = None) -> list[AudioSegment]:
        with self._lock:
            return self._process_frame(frame, speech)

    def flush(self) -> list[AudioSegment]:
        with self._lock:
            return [segment] if (segment := self._emit_segment(forced=True)) else []

    def reset(self) -> None:
        with self._lock:
            self._reset()

    def _process_frame(self, frame: bytes, speech: Optional[bool]) -> list[AudioSegment]:
        if not frame:
            return []

        speech = self.detector.is_speech(frame) if speech is None else speech
        if not self._in_speech:
            if not speech:
                self._pre_roll.append(frame)
                return []
            self._in_speech = True
            self._buffer = [*self._pre_roll, frame]
            self._segment_ms = len(self._buffer) * self.frame_duration_ms
            self._pre_roll.clear()
            self._silence_ms = 0
            return self._emit_if_too_long()

        self._buffer.append(frame)
        self._segment_ms += self.frame_duration_ms
        self._silence_ms = 0 if speech else self._silence_ms + self.frame_duration_ms

        if self._segment_ms >= self.max_segment_ms:
            segment = self._emit_segment(forced=True)
            return [segment] if segment else []

        if self._silence_ms >= self.end_silence_ms:
            segment = self._emit_segment(forced=False)
            return [segment] if segment else []

        return []

    def _emit_if_too_long(self) -> list[AudioSegment]:
        if self._segment_ms < self.max_segment_ms:
            return []
        segment = self._emit_segment(forced=True)
        return [segment] if segment else []

    def _emit_segment(self, forced: bool) -> Optional[AudioSegment]:
        if not self._buffer:
            self._reset()
            return None

        duration_ms = self._segment_ms
        data = b"".join(self._buffer)
        self._reset()
        if duration_ms < self.min_segment_ms:
            return None
        return AudioSegment(data=data, duration_ms=duration_ms, forced=forced)

    def _reset(self) -> None:
        self._buffer = []
        self._pre_roll.clear()
        self._in_speech = False
        self._silence_ms = 0
        self._segment_ms = 0
