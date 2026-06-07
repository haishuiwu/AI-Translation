from __future__ import annotations

import importlib.util
import sys
import threading
from dataclasses import dataclass
from typing import Callable, Protocol

from ..input_sources import InputSource


LOOPBACK_DEVICE_INDEX = -9000
LOOPBACK_SOURCE_NAME = "系统播放音频"


@dataclass(frozen=True, slots=True)
class LoopbackPCMFormat:
    sample_rate: int = 16000
    channels: int = 1
    sample_width: int = 2


@dataclass(frozen=True, slots=True)
class LoopbackAvailability:
    available: bool
    backend: str = ""
    reason: str = ""
    pcm_format: LoopbackPCMFormat = LoopbackPCMFormat()


class LoopbackInput(Protocol):
    pcm_format: LoopbackPCMFormat

    def start(self, on_frame: Callable[[bytes], None]) -> None:
        """Start loopback capture and emit 16 kHz mono PCM16 frames."""

    def stop(self, timeout: float = 1.0) -> None:
        """Stop loopback capture and release backend resources."""


class SoundcardLoopbackInput:
    def __init__(self, *, frame_samples: int, pcm_format: LoopbackPCMFormat | None = None) -> None:
        self.pcm_format = pcm_format or LoopbackPCMFormat()
        self.frame_samples = max(1, int(frame_samples))
        self.device_name = LOOPBACK_SOURCE_NAME
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._error: Exception | None = None

    def start(self, on_frame: Callable[[bytes], None]) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._error = None
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, args=(on_frame,), daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    @property
    def error(self) -> Exception | None:
        return self._error

    def _run(self, on_frame: Callable[[bytes], None]) -> None:
        try:
            soundcard = _import_soundcard()
            microphone = _select_loopback_microphone(soundcard)
            self.device_name = str(getattr(microphone, "name", LOOPBACK_SOURCE_NAME))
            with microphone.recorder(
                samplerate=self.pcm_format.sample_rate,
                channels=self.pcm_format.channels,
                blocksize=self.frame_samples,
            ) as recorder:
                while not self._stop_event.is_set():
                    frames = recorder.record(numframes=self.frame_samples)
                    on_frame(float_frames_to_pcm16(frames))
        except Exception as error:  # pragma: no cover - depends on host audio backend
            self._error = error


def _import_soundcard():
    try:
        import soundcard  # type: ignore[import-not-found]
    except ImportError as error:  # pragma: no cover - optional dependency
        raise RuntimeError("soundcard backend 未安装，无法启用 WASAPI loopback。") from error
    return soundcard


def _select_loopback_microphone(soundcard):
    default_speaker = soundcard.default_speaker()
    try:
        return soundcard.get_microphone(str(default_speaker.name), include_loopback=True)
    except Exception:
        pass
    microphones = soundcard.all_microphones(include_loopback=True)
    for microphone in microphones:
        name = str(getattr(microphone, "name", "")).lower()
        if "loopback" in name or "speaker" in name or "扬声器" in name or "系统" in name:
            return microphone
    if microphones:
        return microphones[0]
    raise RuntimeError("未找到可用的 WASAPI loopback 输入。")


def float_frames_to_pcm16(frames) -> bytes:
    try:
        import numpy as np  # type: ignore[import-not-found]

        array = np.asarray(frames, dtype=np.float32)
        if array.ndim == 2:
            array = array.mean(axis=1)
        array = np.clip(array, -1.0, 1.0)
        return (array * 32767.0).astype("<i2").tobytes()
    except Exception:
        values = _flatten_float_frames(frames)
        data = bytearray()
        for value in values:
            sample = int(max(-1.0, min(1.0, float(value))) * 32767.0)
            data.extend(sample.to_bytes(2, "little", signed=True))
        return bytes(data)


def _flatten_float_frames(frames) -> list[float]:
    values: list[float] = []
    for item in frames:
        if isinstance(item, (list, tuple)):
            if item:
                values.append(sum(float(value) for value in item) / len(item))
        else:
            values.append(float(item))
    return values


def detect_loopback_availability(
    *,
    platform: str | None = None,
    soundcard_available: bool | None = None,
) -> LoopbackAvailability:
    platform_name = (platform or sys.platform).lower()
    if not platform_name.startswith("win"):
        return LoopbackAvailability(
            available=False,
            reason="WASAPI loopback 仅在 Windows 上可用。",
        )
    if soundcard_available is None:
        soundcard_available = importlib.util.find_spec("soundcard") is not None
    if soundcard_available:
        return LoopbackAvailability(
            available=True,
            backend="soundcard",
            reason="可通过 soundcard backend 采集系统播放音频。",
        )
    return LoopbackAvailability(
        available=False,
        reason="当前环境未检测到 loopback backend；麦克风、系统混音和虚拟声卡输入不受影响。",
    )


def loopback_input_source(availability: LoopbackAvailability) -> InputSource:
    return InputSource(
        index=LOOPBACK_DEVICE_INDEX,
        name=LOOPBACK_SOURCE_NAME,
        source_type="loopback",
        recommended=availability.available,
        risk_level="low" if availability.available else "unavailable",
        channels=availability.pcm_format.channels,
        default_sample_rate=availability.pcm_format.sample_rate,
        recommendation=availability.reason,
    )
