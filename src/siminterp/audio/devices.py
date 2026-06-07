from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

import pyaudio
from rich.console import Console

from ..input_sources import (
    VIRTUAL_SOURCE_TOKENS,
    build_input_source,
    classify_input_source,
    normalize_source_type,
)
from ..presentation import normalize_presentation_mode


@dataclass(slots=True)
class AudioDevice:
    index: int
    name: str
    channels: int
    default_sample_rate: int = 0
    source_type: str = "unknown"


@dataclass(frozen=True, slots=True)
class CrosstalkRisk:
    level: str
    requires_confirmation: bool
    message: str
    recommendation: str


HEADPHONE_OUTPUT_TOKENS = (
    "headphone",
    "headphones",
    "headset",
    "earphone",
    "earbuds",
    "bluetooth",
    "airpods",
    "buds",
    "耳机",
    "耳麦",
    "头戴式",
)
SPEAKER_OUTPUT_TOKENS = (
    "speaker",
    "speakers",
    "扬声器",
    "喇叭",
    "realtek",
    "monitor",
    "display audio",
    "hdmi",
)


def classify_output_target(name: str | None, *, is_default: bool = False) -> str:
    if is_default:
        return "speaker"
    lowered = (name or "").lower()
    if any(token in lowered for token in VIRTUAL_SOURCE_TOKENS):
        return "virtual"
    if any(token in lowered for token in HEADPHONE_OUTPUT_TOKENS):
        return "headphones"
    if any(token in lowered for token in SPEAKER_OUTPUT_TOKENS):
        return "speaker"
    return "unknown"


def assess_crosstalk_risk(
    *,
    input_source_type: str,
    output_target_type: str,
    presentation_mode: str,
) -> CrosstalkRisk:
    mode = normalize_presentation_mode(presentation_mode, default="subtitle_only").value
    if mode == "subtitle_only":
        return CrosstalkRisk(
            level="none",
            requires_confirmation=False,
            message="仅字幕模式不会播放语音。",
            recommendation="无需防串音确认。",
        )
    input_source_type = normalize_source_type(input_source_type)
    output_target_type = (output_target_type or "unknown").strip().lower()
    if input_source_type == "microphone" and output_target_type == "speaker":
        return CrosstalkRisk(
            level="high",
            requires_confirmation=True,
            message="当前输入像普通麦克风，输出像扬声器，中文播报可能被麦克风再次收入。",
            recommendation="建议佩戴耳机、降低扬声器音量、使用定向麦克风，或改用系统/虚拟音频输入。",
        )
    if input_source_type in {"system", "virtual", "loopback"} and output_target_type == "speaker":
        return CrosstalkRisk(
            level="low",
            requires_confirmation=False,
            message="当前输入更像系统/虚拟/回放音频，扬声器输出通常不会直接回灌到输入链路。",
            recommendation="仍建议控制扬声器音量，避免现场回声影响演示。",
        )
    if input_source_type == "unknown" and output_target_type == "speaker":
        return CrosstalkRisk(
            level="medium",
            requires_confirmation=False,
            message="无法确定输入源类型，若它实际是麦克风，语音播报可能被再次采集。",
            recommendation="建议确认输入设备类型，或改用耳机、系统音频、虚拟声卡输入。",
        )
    return CrosstalkRisk(
        level="low",
        requires_confirmation=False,
        message="当前输入/输出组合串音风险较低。",
        recommendation="语音演示可以继续，现场建议优先使用耳机或独立输出设备。",
    )


def should_prompt_for_crosstalk(risk: CrosstalkRisk, *, confirmation_required: bool = True) -> bool:
    return bool(confirmation_required and risk.requires_confirmation and risk.level == "high")


def source_type_label(source_type: str) -> str:
    source_type = normalize_source_type(source_type)
    return {
        "microphone": "麦克风",
        "system": "系统音频",
        "loopback": "系统回放",
        "virtual": "虚拟声卡",
        "unknown": "未知输入",
    }.get(source_type, "未知输入")


def output_target_label(output_target_type: str) -> str:
    return {
        "speaker": "扬声器",
        "headphones": "耳机",
        "virtual": "虚拟输出",
        "unknown": "未知输出",
    }.get(output_target_type, "未知输出")


def enumerate_devices() -> Tuple[List[AudioDevice], List[AudioDevice]]:
    audio = pyaudio.PyAudio()
    input_devices: List[AudioDevice] = []
    output_devices: List[AudioDevice] = []
    try:
        for idx in range(audio.get_device_count()):
            info = audio.get_device_info_by_index(idx)
            max_input = int(info.get("maxInputChannels", 0))
            max_output = int(info.get("maxOutputChannels", 0))
            name = str(info.get("name", f"Device {idx}"))
            default_sample_rate = int(float(info.get("defaultSampleRate", 0) or 0))
            if max_input > 0:
                source = build_input_source(
                    index=idx,
                    name=name,
                    channels=max_input,
                    default_sample_rate=default_sample_rate,
                )
                input_devices.append(
                    AudioDevice(
                        idx,
                        name,
                        max_input,
                        default_sample_rate,
                        source.source_type,
                    )
                )
            if max_output > 0:
                output_devices.append(AudioDevice(idx, name, max_output, default_sample_rate))
    finally:
        audio.terminate()
    return input_devices, output_devices


def print_devices(console: Console) -> None:
    inputs, outputs = enumerate_devices()
    console.print("#### INPUT DEVICES")
    for device in inputs:
        sample_rate = f", default rate: {device.default_sample_rate} Hz" if device.default_sample_rate else ""
        console.print(
            f"{device.index}: {device.name} "
            f"(channels: {device.channels}{sample_rate}, source: {source_type_label(device.source_type)})"
        )
    console.print("\n#### OUTPUT DEVICES")
    for device in outputs:
        sample_rate = f", default rate: {device.default_sample_rate} Hz" if device.default_sample_rate else ""
        console.print(f"{device.index}: {device.name} (channels: {device.channels}{sample_rate})")
