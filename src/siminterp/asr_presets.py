from __future__ import annotations

from dataclasses import dataclass
from typing import Any


ASR_QUALITY_PRESETS = ("realtime", "balanced", "accurate")


@dataclass(frozen=True, slots=True)
class ASRQualityPreset:
    name: str
    whisper_model: str
    whisper_beam_size: int
    whisper_best_of: int
    partial_window_seconds: float
    partial_update_interval_ms: int


PRESETS: dict[str, ASRQualityPreset] = {
    "realtime": ASRQualityPreset(
        name="realtime",
        whisper_model="base.en",
        whisper_beam_size=1,
        whisper_best_of=1,
        partial_window_seconds=4.0,
        partial_update_interval_ms=700,
    ),
    "balanced": ASRQualityPreset(
        name="balanced",
        whisper_model="small",
        whisper_beam_size=3,
        whisper_best_of=3,
        partial_window_seconds=6.0,
        partial_update_interval_ms=1000,
    ),
    "accurate": ASRQualityPreset(
        name="accurate",
        whisper_model="medium",
        whisper_beam_size=5,
        whisper_best_of=5,
        partial_window_seconds=8.0,
        partial_update_interval_ms=1200,
    ),
}


def normalize_asr_preset(value: str | None) -> str:
    preset = (value or "balanced").strip().lower()
    return preset if preset in PRESETS else "balanced"


def preset_values(value: str | None) -> ASRQualityPreset:
    return PRESETS[normalize_asr_preset(value)]


def apply_asr_preset(config: Any, preset_name: str) -> None:
    preset = preset_values(preset_name)
    config.asr_quality_preset = preset.name
    config.whisper_model = preset.whisper_model
    config.whisper_beam_size = preset.whisper_beam_size
    config.whisper_best_of = preset.whisper_best_of
    config.partial_window_seconds = preset.partial_window_seconds
    config.partial_update_interval_ms = preset.partial_update_interval_ms
