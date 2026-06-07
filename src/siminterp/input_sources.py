from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


SOURCE_TYPES = ("microphone", "virtual", "system", "loopback", "unknown")

LOOPBACK_SOURCE_TOKENS = (
    "loopback",
    "wasapi loopback",
    "system playback",
    "speaker capture",
    "系统播放音频",
    "系统回放",
    "回放",
    "回环",
)
SYSTEM_SOURCE_TOKENS = (
    "stereo mix",
    "what u hear",
    "system audio",
    "wasapi",
    "立体声混音",
    "系统音频",
    "系统声音",
    "电脑声音",
    "内录",
    "speaker",
    "speakers",
    "扬声器",
    "电脑扬声器",
)
VIRTUAL_SOURCE_TOKENS = (
    "vb-audio",
    "virtual",
    "cable",
    "blackhole",
    "voicemeeter",
    "虚拟",
    "虚拟声卡",
    "音频线",
)
MICROPHONE_SOURCE_TOKENS = ("microphone", "mic", "麦克风", "话筒", "array")


@dataclass(frozen=True, slots=True)
class InputSource:
    index: int
    name: str
    source_type: str
    recommended: bool
    risk_level: str
    channels: int = 0
    default_sample_rate: int = 0
    recommendation: str = ""


def normalize_source_type(source_type: str) -> str:
    value = (source_type or "unknown").strip().lower()
    return value if value in SOURCE_TYPES else "unknown"


def classify_input_source(name: str) -> str:
    lowered = (name or "").lower()
    if any(token in lowered for token in LOOPBACK_SOURCE_TOKENS):
        return "loopback"
    if any(token in lowered for token in SYSTEM_SOURCE_TOKENS):
        return "system"
    if any(token in lowered for token in VIRTUAL_SOURCE_TOKENS):
        return "virtual"
    if any(token in lowered for token in MICROPHONE_SOURCE_TOKENS):
        return "microphone"
    return "unknown"


def input_source_recommendation(source_type: str) -> tuple[bool, str, str]:
    normalized = normalize_source_type(source_type)
    if normalized == "loopback":
        return True, "low", "系统播放音频直采优先用于视频、会议和网课。"
    if normalized in {"system", "virtual"}:
        return True, "low", "适合接收电脑音频，可减少外放进麦克风造成的回声。"
    if normalized == "microphone":
        return True, "medium", "适合现场讲话；播放电脑音频时建议优先使用系统/虚拟输入。"
    return False, "unknown", "无法判断输入源类型，请确认设备是否能稳定采集目标声音。"


def build_input_source(
    *,
    index: int,
    name: str,
    channels: int = 0,
    default_sample_rate: int = 0,
    source_type: str | None = None,
) -> InputSource:
    normalized = normalize_source_type(source_type or classify_input_source(name))
    recommended, risk_level, recommendation = input_source_recommendation(normalized)
    return InputSource(
        index=int(index),
        name=str(name or f"Input {index}").strip(),
        source_type=normalized,
        recommended=recommended,
        risk_level=risk_level,
        channels=max(0, int(channels)),
        default_sample_rate=max(0, int(default_sample_rate)),
        recommendation=recommendation,
    )


def input_sources_from_devices(devices: Iterable[object]) -> list[InputSource]:
    sources: list[InputSource] = []
    for device in devices:
        index = int(getattr(device, "index", -1))
        name = str(getattr(device, "name", f"Input {index}"))
        channels = int(getattr(device, "channels", 0))
        default_sample_rate = int(getattr(device, "default_sample_rate", 0))
        source_type = str(getattr(device, "source_type", "") or "")
        sources.append(
            build_input_source(
                index=index,
                name=name,
                channels=channels,
                default_sample_rate=default_sample_rate,
                source_type=source_type or None,
            )
        )
    return sources
