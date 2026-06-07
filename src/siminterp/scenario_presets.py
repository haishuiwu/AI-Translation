from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class ScenarioPreset:
    key: str
    label: str
    asr_quality_preset: str
    vad_pre_roll_ms: int
    vad_end_silence_ms: int
    min_segment_seconds: float
    max_segment_seconds: float
    partial_window_seconds: float
    partial_update_interval_ms: int
    correction_window: int
    asr_correction_window: int
    asr_correction_max_revisions: int
    chunk_history: int
    max_translation_queue: int
    translation_style: str
    topic_hint: str = ""


SCENARIO_PRESETS: dict[str, ScenarioPreset] = {
    "general": ScenarioPreset(
        key="general",
        label="通用模式",
        asr_quality_preset="balanced",
        vad_pre_roll_ms=300,
        vad_end_silence_ms=700,
        min_segment_seconds=0.5,
        max_segment_seconds=10.0,
        partial_window_seconds=6.0,
        partial_update_interval_ms=1000,
        correction_window=3,
        asr_correction_window=3,
        asr_correction_max_revisions=2,
        chunk_history=10,
        max_translation_queue=3,
        translation_style="Use faithful, natural Chinese suitable for general live interpretation.",
        topic_hint="General conversation",
    ),
    "technical": ScenarioPreset(
        key="technical",
        label="技术分享模式",
        asr_quality_preset="accurate",
        vad_pre_roll_ms=500,
        vad_end_silence_ms=900,
        min_segment_seconds=0.8,
        max_segment_seconds=8.0,
        partial_window_seconds=6.0,
        partial_update_interval_ms=900,
        correction_window=3,
        asr_correction_window=3,
        asr_correction_max_revisions=2,
        chunk_history=12,
        max_translation_queue=3,
        translation_style=(
            "Translate technical talks accurately and concisely. Preserve API names, product names, "
            "framework names, abbreviations, command names, and code terms unless a terminology rule says otherwise."
        ),
        topic_hint="Technical talk, engineering sharing, or code-focused course",
    ),
    "conference": ScenarioPreset(
        key="conference",
        label="国际会议模式",
        asr_quality_preset="balanced",
        vad_pre_roll_ms=450,
        vad_end_silence_ms=850,
        min_segment_seconds=0.7,
        max_segment_seconds=9.0,
        partial_window_seconds=6.0,
        partial_update_interval_ms=1000,
        correction_window=3,
        asr_correction_window=3,
        asr_correction_max_revisions=2,
        chunk_history=14,
        max_translation_queue=3,
        translation_style="Use natural, fluent Chinese for speeches and meeting remarks while preserving the speaker's intent.",
        topic_hint="International meeting, keynote, or conference speech",
    ),
    "course": ScenarioPreset(
        key="course",
        label="网课模式",
        asr_quality_preset="balanced",
        vad_pre_roll_ms=600,
        vad_end_silence_ms=1100,
        min_segment_seconds=0.9,
        max_segment_seconds=10.0,
        partial_window_seconds=8.0,
        partial_update_interval_ms=1200,
        correction_window=3,
        asr_correction_window=3,
        asr_correction_max_revisions=2,
        chunk_history=14,
        max_translation_queue=4,
        translation_style="Prioritize stable, clear Chinese explanations for online courses and learning materials.",
        topic_hint="Online course or lecture",
    ),
    "fast": ScenarioPreset(
        key="fast",
        label="极速模式",
        asr_quality_preset="realtime",
        vad_pre_roll_ms=220,
        vad_end_silence_ms=350,
        min_segment_seconds=0.2,
        max_segment_seconds=5.0,
        partial_window_seconds=1.5,
        partial_update_interval_ms=250,
        correction_window=1,
        asr_correction_window=1,
        asr_correction_max_revisions=1,
        chunk_history=6,
        max_translation_queue=2,
        translation_style="Keep Chinese output short and fast. Prefer concise subtitles over polished long sentences.",
        topic_hint="Fast live interpretation",
    ),
    "accurate": ScenarioPreset(
        key="accurate",
        label="高精度模式",
        asr_quality_preset="accurate",
        vad_pre_roll_ms=600,
        vad_end_silence_ms=1200,
        min_segment_seconds=1.0,
        max_segment_seconds=12.0,
        partial_window_seconds=8.0,
        partial_update_interval_ms=1200,
        correction_window=3,
        asr_correction_window=3,
        asr_correction_max_revisions=3,
        chunk_history=16,
        max_translation_queue=4,
        translation_style="Prioritize accuracy, context consistency, and terminology correctness over minimum latency.",
        topic_hint="High-accuracy interpretation",
    ),
}


SCENARIO_PRESET_KEYS = tuple(SCENARIO_PRESETS)
SCENARIO_PRESET_LABELS = tuple(preset.label for preset in SCENARIO_PRESETS.values())


def normalize_scenario_preset(value: str | None) -> str:
    text = (value or "general").strip()
    if not text:
        return "general"
    lowered = text.lower()
    if lowered in SCENARIO_PRESETS:
        return lowered
    for key, preset in SCENARIO_PRESETS.items():
        if text == preset.label:
            return key
    return "general"


def scenario_values(value: str | None) -> ScenarioPreset:
    return SCENARIO_PRESETS[normalize_scenario_preset(value)]


def scenario_label(value: str | None) -> str:
    return scenario_values(value).label


def scenario_options() -> Iterable[str]:
    return SCENARIO_PRESET_LABELS
