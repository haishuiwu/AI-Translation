from __future__ import annotations

from dataclasses import dataclass
from typing import Any


DEMO_TOPIC = "Technical talk about Docker Compose, Kubernetes, API, React, and realtime AI interpretation"
DEMO_ASR_PROMPT = "Expected terminology: Docker Compose, Kubernetes, API, React, DashScope, faster-whisper."


@dataclass(frozen=True, slots=True)
class RealtimeDemoSettings:
    scenario_preset: str = "technical"
    asr_provider: str = "dashscope_realtime"
    openai_model: str = "qwen-plus"
    input_language: str = "en"
    translation_language: str = "zh"
    audio_capture_mode: str = "vad"
    vad_enabled: bool = True
    vad_pre_roll_ms: int = 500
    vad_end_silence_ms: int = 900
    min_segment_seconds: float = 0.8
    max_segment_seconds: float = 8.0
    streaming_asr_enabled: bool = True
    whisper_internal_vad: bool = False
    asr_quality_preset: str = "accurate"
    correction_enabled: bool = True
    asr_correction_enabled: bool = True
    topic: str = DEMO_TOPIC
    whisper_initial_prompt: str = DEMO_ASR_PROMPT
    voice_presentation_mode: str = "subtitle_voice"
    voice_tts_provider: str = "edge-tts"
    voice_tts_voice: str = "zh-CN-XiaoxiaoNeural"
    voice_tts_speed: float = 1.0
    voice_tts_queue_max: int = 3


REALTIME_DEMO_SETTINGS = RealtimeDemoSettings()


def apply_realtime_demo_settings(config: Any) -> RealtimeDemoSettings:
    """Apply the competition demo preset without bypassing live microphone capture."""

    settings = REALTIME_DEMO_SETTINGS
    config.demo_mode = True
    config.scenario_preset = settings.scenario_preset
    config.asr_provider = settings.asr_provider
    config.openai_model = settings.openai_model
    config.input_language = settings.input_language
    config.translation_language = settings.translation_language
    config.audio_capture_mode = settings.audio_capture_mode
    config.vad_enabled = settings.vad_enabled
    config.vad_pre_roll_ms = settings.vad_pre_roll_ms
    config.vad_end_silence_ms = settings.vad_end_silence_ms
    config.min_segment_seconds = settings.min_segment_seconds
    config.max_segment_seconds = settings.max_segment_seconds
    config.streaming_asr_enabled = settings.streaming_asr_enabled
    config.whisper_internal_vad = settings.whisper_internal_vad
    config.asr_quality_preset = settings.asr_quality_preset
    config.correction_enabled = settings.correction_enabled
    config.asr_correction_enabled = settings.asr_correction_enabled
    config.topic = settings.topic
    config.whisper_initial_prompt = settings.whisper_initial_prompt
    return settings


def apply_voice_demo_settings(config: Any) -> RealtimeDemoSettings:
    """Apply the competition preset for subtitle plus Chinese speech output."""

    settings = apply_realtime_demo_settings(config)
    config.presentation_mode = settings.voice_presentation_mode
    config.enable_subtitle = True
    config.enable_tts = True
    config.enable_translation = True
    config.tts_provider = settings.voice_tts_provider
    config.tts_voice = settings.voice_tts_voice
    config.tts_speed = settings.voice_tts_speed
    config.tts_queue_max = settings.voice_tts_queue_max
    return settings
