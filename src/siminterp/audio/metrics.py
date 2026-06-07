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
    peak: int = 0
    clipping_ratio: float = 0.0
    level_percent: float = 0.0
    quality: str = "waiting"
    noise_dbfs: Optional[float] = None
    vad_state: str = "silence"
    sample_rate: int = 0
    channels: int = 0
    device_name: str = ""
    source_type: str = "unknown"
    recommendation: str = ""

    @property
    def speech_label(self) -> str:
        return "speech" if self.is_speech else "silence"


@dataclass(slots=True)
class PipelineMetrics:
    stage: str
    audio_queue: int = 0
    transcription_queue: int = 0
    translation_queue: int = 0
    tts_queue: int = 0
    asr_ms: Optional[float] = None
    translation_ms: Optional[float] = None
    tts_ms: Optional[float] = None
    total_ms: Optional[float] = None
    message: str = ""
    tts_spoken_count: int = 0
    tts_dropped_count: int = 0
    tts_failed_count: int = 0
    tts_current_text: str = ""
    asr_status: str = ""
    translation_status: str = ""
    mic_status: str = ""
    demo_status: str = ""
    tts_status: str = ""
    realtime_strategy: str = ""
    partial_dropped_count: int = 0
    partial_translation_interval_ms: int = 0
    partial_asr_interval_ms: int = 0


def pcm16_rms(frame: bytes) -> float:
    sample_count = len(frame) // 2
    if sample_count == 0:
        return 0.0

    total = 0
    for index in range(0, len(frame) - 1, 2):
        sample = int.from_bytes(frame[index : index + 2], "little", signed=True)
        total += sample * sample
    return math.sqrt(total / sample_count)


def pcm16_peak(frame: bytes) -> int:
    peak = 0
    for index in range(0, len(frame) - 1, 2):
        sample = abs(int.from_bytes(frame[index : index + 2], "little", signed=True))
        if sample > peak:
            peak = sample
    return peak


def pcm16_clipping_ratio(frame: bytes, threshold: int = 32700) -> float:
    sample_count = len(frame) // 2
    if sample_count == 0:
        return 0.0
    clipped = 0
    threshold = max(1, int(threshold))
    for index in range(0, len(frame) - 1, 2):
        sample = abs(int.from_bytes(frame[index : index + 2], "little", signed=True))
        if sample >= threshold:
            clipped += 1
    return clipped / sample_count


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


def audio_level_percent(dbfs: float) -> float:
    if dbfs <= -65:
        return 0.0
    if dbfs >= -6:
        return 100.0
    return max(0.0, min(100.0, ((dbfs + 65.0) / 59.0) * 100.0))


def classify_quality(
    *,
    dbfs: float,
    is_speech: bool,
    clipping_ratio: float,
    noise_dbfs: Optional[float] = None,
) -> str:
    if clipping_ratio >= 0.01 or dbfs > -6:
        return "clipping"
    if dbfs <= -65:
        return "silent"
    if noise_dbfs is not None and noise_dbfs > -38 and not is_speech:
        return "noisy"
    if is_speech and -45 <= dbfs <= -12:
        return "good"
    if is_speech and dbfs < -45:
        return "low"
    if is_speech and dbfs > -12:
        return "high"
    return "waiting"


def recommendation_for_quality(quality: str, source_type: str = "unknown") -> str:
    if quality == "good":
        return "音量适合实时识别。"
    if quality == "silent":
        return "未检测到有效输入，请检查输入设备或播放音量。"
    if quality == "low":
        return "输入偏低，建议靠近声源或提高播放/麦克风音量。"
    if quality == "high":
        return "输入偏高，建议降低音量，避免识别失真。"
    if quality == "clipping":
        return "检测到过载削波，请降低音量。"
    if quality == "noisy":
        return "背景噪声偏高，建议降低环境噪声或改用系统/虚拟音频输入。"
    if quality == "unstable":
        return "输入音量波动较大，建议固定声源距离或改用系统/虚拟音频输入。"
    if source_type in {"system", "virtual"}:
        return "当前输入源适合接收电脑音频，建议让音量保持在 -45 到 -12 dBFS。"
    if source_type == "microphone":
        return "等待稳定输入；观看视频、会议或网课时可优先选择系统混音或虚拟声卡。"
    return "等待稳定输入，建议让音量保持在 -45 到 -12 dBFS。"


def build_audio_metrics(
    frame: bytes,
    *,
    is_speech: bool,
    segment_ms: int,
    frame_ms: int,
    noise_dbfs: Optional[float] = None,
    sample_rate: int = 0,
    channels: int = 0,
    device_name: str = "",
    source_type: str = "unknown",
) -> AudioMetrics:
    rms = pcm16_rms(frame)
    dbfs = rms_to_dbfs(rms)
    peak = pcm16_peak(frame)
    clipping_ratio = pcm16_clipping_ratio(frame)
    quality = classify_quality(
        dbfs=dbfs,
        is_speech=is_speech,
        clipping_ratio=clipping_ratio,
        noise_dbfs=noise_dbfs,
    )
    return AudioMetrics(
        rms=rms,
        dbfs=dbfs,
        is_speech=is_speech,
        segment_ms=max(0, int(segment_ms)),
        frame_ms=max(0, int(frame_ms)),
        hint=classify_audio(rms, dbfs, is_speech),
        peak=peak,
        clipping_ratio=clipping_ratio,
        level_percent=audio_level_percent(dbfs),
        quality=quality,
        noise_dbfs=noise_dbfs,
        vad_state="speech" if is_speech else "silence",
        sample_rate=max(0, int(sample_rate)),
        channels=max(0, int(channels)),
        device_name=device_name.strip(),
        source_type=source_type,
        recommendation=recommendation_for_quality(quality, source_type),
    )
