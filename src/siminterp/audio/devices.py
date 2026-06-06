from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

import pyaudio
from rich.console import Console


@dataclass(slots=True)
class AudioDevice:
    index: int
    name: str
    channels: int
    default_sample_rate: int = 0
    source_type: str = "unknown"


SYSTEM_SOURCE_TOKENS = (
    "stereo mix",
    "what u hear",
    "loopback",
    "system audio",
    "wasapi",
    "立体声混音",
    "系统音频",
    "系统声音",
    "电脑声音",
    "内录",
    "回环",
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


def classify_input_source(name: str) -> str:
    lowered = name.lower()
    if any(token in lowered for token in SYSTEM_SOURCE_TOKENS):
        return "system"
    if any(token in lowered for token in VIRTUAL_SOURCE_TOKENS):
        return "virtual"
    if any(token in lowered for token in MICROPHONE_SOURCE_TOKENS):
        return "microphone"
    return "unknown"


def source_type_label(source_type: str) -> str:
    return {
        "microphone": "麦克风",
        "system": "系统音频",
        "virtual": "虚拟声卡",
        "unknown": "未知输入",
    }.get(source_type, "未知输入")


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
                input_devices.append(
                    AudioDevice(
                        idx,
                        name,
                        max_input,
                        default_sample_rate,
                        classify_input_source(name),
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
