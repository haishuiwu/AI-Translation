from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional


PCM16_MAX = 32768.0


@dataclass(slots=True)
class AudioMetrics:
    rms: float
    dbfs: float
    is_speech: bool
    segment_ms: int
    frame_ms: int
    hint: str = ""

    @property
    def speech_label(self) -> str:
        return "speech" if self.is_speech else "silence"


@dataclass(slots=True)
class PipelineMetrics:
    stage: str
    audio_queue: int = 0
    transcription_queue: int = 0
    translation_queue: int = 0
    asr_ms: Optional[float] = None
    translation_ms: Optional[float] = None
    total_ms: Optional[float] = None
    message: str = ""


def pcm16_rms(frame: bytes) -> float:
    sample_count = len(frame) // 2
    if sample_count == 0:
        return 0.0

    total = 0
    for index in range(0, len(frame) - 1, 2):
        sample = int.from_bytes(frame[index : index + 2], "little", signed=True)
        total += sample * sample
    return math.sqrt(total / sample_count)


def rms_to_dbfs(rms: float) -> float:
    if rms <= 0:
        return -90.0
    return max(-90.0, 20.0 * math.log10(min(rms, PCM16_MAX) / PCM16_MAX))


def classify_audio(rms: float, dbfs: float, is_speech: bool) -> str:
    if rms <= 0 or dbfs <= -65:
        return "volume too low"
    if is_speech and dbfs > -12:
        return "volume high"
    if not is_speech and dbfs > -35:
        return "background noise high"
    return "ok"


def build_audio_metrics(
    frame: bytes,
    *,
    is_speech: bool,
    segment_ms: int,
    frame_ms: int,
) -> AudioMetrics:
    rms = pcm16_rms(frame)
    dbfs = rms_to_dbfs(rms)
    return AudioMetrics(
        rms=rms,
        dbfs=dbfs,
        is_speech=is_speech,
        segment_ms=max(0, int(segment_ms)),
        frame_ms=max(0, int(frame_ms)),
        hint=classify_audio(rms, dbfs, is_speech),
    )
