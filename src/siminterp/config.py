from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from .asr_presets import normalize_asr_preset, preset_values
from .demo import REALTIME_DEMO_SETTINGS
from .languages import normalize_language_code
from .openai_models import DEFAULT_TTS_MODEL, DEFAULT_TRANSLATION_MODEL
from .scenario_presets import normalize_scenario_preset, scenario_values
from .translation.incremental import normalize_translation_policy


PRESENTATION_MODES: tuple[str, ...] = ("subtitle_only", "voice_only", "subtitle_voice")


@dataclass(slots=True)
class AppConfig:
    """Container for user configurable runtime options."""

    api_key: str
    base_url: Optional[str]
    input_device_index: Optional[int]

    output_device_index: Optional[int]
    input_language: str
    translation_language: str
    presentation_mode: str
    enable_translation: bool
    enable_subtitle: bool
    enable_tts: bool
    audio_capture_mode: str
    vad_enabled: bool
    vad_engine: str
    vad_aggressiveness: int
    vad_pre_roll_ms: int
    vad_end_silence_ms: int
    min_segment_seconds: float
    max_segment_seconds: float
    dictionary_path: Optional[Path]
    topic: str
    scenario_preset: str
    openai_model: str
    tts_voice: str
    tts_provider: str
    tts_model: str
    tts_queue_max: int
    tts_speak_revisions: bool
    asr_provider: str
    cloud_asr_api_key: Optional[str]
    cloud_asr_base_url: Optional[str]
    cloud_asr_model: str
    dashscope_asr_api_key: Optional[str]
    dashscope_asr_base_url: str
    dashscope_asr_model: str
    asr_fallback_enabled: bool
    dashscope_reconnect_attempts: int
    demo_mode: bool
    transcriber: str
    whisper_model: str
    whisper_threads: Optional[int]
    whisper_device: str
    whisper_beam_size: int
    whisper_best_of: int
    whisper_temperature: float
    whisper_condition_on_previous_text: bool
    whisper_internal_vad: bool
    whisper_initial_prompt: str
    whisper_prompt_max_chars: int
    asr_quality_preset: str
    streaming_asr_enabled: bool
    partial_window_seconds: float
    partial_update_interval_ms: int
    final_merge_window: int
    chunk_history: int
    phrase_time_limit: int
    pause_threshold: float
    ambient_duration: float
    tts_speed: float
    log_file: Path
    translation_temperature: float
    subtitle_font_size: int
    subtitle_max_lines: int
    subtitle_always_on_top: bool
    subtitle_bilingual: bool
    asr_correction_enabled: bool
    asr_correction_window: int
    asr_correction_max_revisions: int
    correction_enabled: bool
    correction_window: int
    max_translation_queue: int
    incremental_translation_policy: str
    partial_translation_enabled: bool
    partial_translation_min_interval_ms: int
    stop_join_timeout: float
    input_source_mode: str = "device"
    audio_calibration_seconds: float = 3.0
    audio_quality_warning_enabled: bool = True
    enable_loopback_input: bool = False


def load_environment() -> None:
    """Load environment variables from .env files if present."""

    load_dotenv(override=False)


def build_config(args) -> AppConfig:
    """Create an :class:`AppConfig` instance from parsed CLI arguments."""

    load_environment()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError(
            "OPENAI_API_KEY environment variable not set. Configure it in your environment or .env file."
        )

    base_url = getattr(args, "base_url", None) or os.getenv("OPENAI_BASE_URL") or None

    dictionary_path: Optional[Path] = None
    dictionary_value = getattr(args, "dictionary", None) or os.getenv("DICTIONARY_PATH")
    if dictionary_value:
        dictionary_path = Path(dictionary_value).expanduser()
        if not dictionary_path.exists():
            raise FileNotFoundError(f"Dictionary file not found: {dictionary_path}")

    log_file = Path(getattr(args, "log_file", "logfile.txt")).expanduser()
    log_file.parent.mkdir(parents=True, exist_ok=True)

    whisper_threads = getattr(args, "whisper_threads", None)
    if whisper_threads is not None and whisper_threads <= 0:
        raise ValueError("--whisper-threads must be a positive integer if provided")

    demo_mode = bool(getattr(args, "demo_mode", False))
    scenario_preset = normalize_scenario_preset(
        getattr(args, "scenario_preset", None) or os.getenv("SCENARIO_PRESET")
    )
    if demo_mode and not getattr(args, "scenario_preset", None) and not os.getenv("SCENARIO_PRESET"):
        scenario_preset = "technical"
    scenario = scenario_values(scenario_preset)
    asr_quality_preset = normalize_asr_preset(
        getattr(args, "asr_quality_preset", None)
        or os.getenv("ASR_QUALITY_PRESET")
        or scenario.asr_quality_preset
    )
    preset = preset_values(asr_quality_preset)

    whisper_model = getattr(args, "whisper_model", None) or os.getenv("WHISPER_MODEL") or preset.whisper_model
    whisper_beam_size = max(1, int(getattr(args, "whisper_beam_size", None) or preset.whisper_beam_size))
    whisper_best_of = max(1, int(getattr(args, "whisper_best_of", None) or preset.whisper_best_of))
    whisper_temperature = max(0.0, float(getattr(args, "whisper_temperature", 0.0)))
    whisper_prompt_max_chars = max(0, int(getattr(args, "whisper_prompt_max_chars", 600)))
    audio_capture_mode = getattr(args, "audio_capture_mode", "legacy")
    if demo_mode and audio_capture_mode == "legacy":
        audio_capture_mode = "vad"
    vad_enabled = bool(getattr(args, "vad_enabled", False) or audio_capture_mode == "vad")
    if vad_enabled:
        audio_capture_mode = "vad"
    vad_aggressiveness = max(0, min(3, int(_value_or_default(getattr(args, "vad_aggressiveness", None), 2))))
    demo_vad_pre_roll_ms = 500 if demo_mode else scenario.vad_pre_roll_ms
    demo_vad_end_silence_ms = 900 if demo_mode else scenario.vad_end_silence_ms
    demo_min_segment_seconds = 0.8 if demo_mode else scenario.min_segment_seconds
    demo_max_segment_seconds = 8.0 if demo_mode else scenario.max_segment_seconds
    vad_pre_roll_ms = max(0, int(_value_or_default(getattr(args, "vad_pre_roll_ms", None), demo_vad_pre_roll_ms)))
    vad_end_silence_ms = max(100, int(_value_or_default(getattr(args, "vad_end_silence_ms", None), demo_vad_end_silence_ms)))
    min_segment_seconds = max(0.1, float(_value_or_default(getattr(args, "min_segment_seconds", None), demo_min_segment_seconds)))
    max_segment_seconds = max(
        min_segment_seconds,
        float(_value_or_default(getattr(args, "max_segment_seconds", None), demo_max_segment_seconds)),
    )
    whisper_internal_vad_arg = getattr(args, "whisper_internal_vad", None)
    if whisper_internal_vad_arg is None:
        whisper_internal_vad = not vad_enabled
    else:
        whisper_internal_vad = bool(whisper_internal_vad_arg)
    streaming_asr_enabled = bool(getattr(args, "streaming_asr_enabled", True))
    if audio_capture_mode != "vad":
        streaming_asr_enabled = False
    partial_window_seconds = max(
        1.0,
        float(_value_or_default(getattr(args, "partial_window_seconds", None), scenario.partial_window_seconds)),
    )
    partial_update_interval_ms = max(
        200,
        int(_value_or_default(getattr(args, "partial_update_interval_ms", None), scenario.partial_update_interval_ms)),
    )
    final_merge_window = max(1, min(5, int(getattr(args, "final_merge_window", 3))))

    chunk_history = max(1, int(_value_or_default(getattr(args, "history", None), scenario.chunk_history)))
    subtitle_font_size = max(8, min(36, int(getattr(args, "subtitle_font_size", 20))))
    subtitle_max_lines = max(3, min(6, int(getattr(args, "subtitle_max_lines", 4))))
    asr_correction_window = max(1, min(3, int(_value_or_default(getattr(args, "asr_correction_window", None), scenario.asr_correction_window))))
    asr_correction_max_revisions = max(1, int(_value_or_default(getattr(args, "asr_correction_max_revisions", None), scenario.asr_correction_max_revisions)))
    correction_window = max(1, min(3, int(_value_or_default(getattr(args, "correction_window", None), scenario.correction_window))))
    max_translation_queue = max(1, int(_value_or_default(getattr(args, "max_translation_queue", None), scenario.max_translation_queue)))
    default_translation_policy = scenario_preset if scenario_preset in {"fast", "accurate"} else "balanced"
    incremental_translation_policy = normalize_translation_policy(
        getattr(args, "incremental_translation_policy", None)
        or os.getenv("INCREMENTAL_TRANSLATION_POLICY")
        or default_translation_policy
    )
    partial_translation_arg = getattr(args, "partial_translation_enabled", None)
    if partial_translation_arg is None:
        partial_translation_enabled = not _env_truthy("PARTIAL_TRANSLATION_DISABLED")
    else:
        partial_translation_enabled = bool(partial_translation_arg)
    partial_translation_min_interval_ms = max(
        0,
        int(
            _value_or_default(
                getattr(args, "partial_translation_min_interval_ms", None),
                os.getenv("PARTIAL_TRANSLATION_MIN_INTERVAL_MS") or 0,
            )
        ),
    )
    stop_join_timeout = max(0.2, float(getattr(args, "stop_join_timeout", 0.8)))
    input_source_mode = (os.getenv("INPUT_SOURCE_MODE") or "device").strip() or "device"
    audio_calibration_seconds = max(3.0, min(5.0, float(os.getenv("AUDIO_CALIBRATION_SECONDS") or 3.0)))
    audio_quality_warning_enabled = not _env_truthy("AUDIO_QUALITY_WARNING_DISABLED")
    enable_loopback_input = _env_truthy("ENABLE_LOOPBACK_INPUT")

    # Priority: CLI args > Environment variables > Default values
    openai_model = (
        getattr(args, "model", None)
        or os.getenv("OPENAI_TRANSLATION_MODEL")
        or DEFAULT_TRANSLATION_MODEL
    )
    if demo_mode and not getattr(args, "model", None) and not os.getenv("OPENAI_TRANSLATION_MODEL"):
        openai_model = REALTIME_DEMO_SETTINGS.openai_model
    tts_model = (
        getattr(args, "tts_model", None)
        or os.getenv("OPENAI_TTS_MODEL")
        or DEFAULT_TTS_MODEL
    )
    tts_provider = getattr(args, "tts_provider", None) or os.getenv("TTS_PROVIDER") or "openai"
    tts_voice = getattr(args, "voice", None) or os.getenv("TTS_VOICE") or "alloy"
    tts_speed = max(0.25, float(getattr(args, "tts_speed", None) or os.getenv("TTS_SPEED") or 1.0))
    tts_queue_max = max(1, int(getattr(args, "tts_queue_max", None) or os.getenv("TTS_QUEUE_MAX") or 3))
    tts_speak_revisions = bool(getattr(args, "tts_speak_revisions", False)) or _env_truthy(
        "TTS_SPEAK_REVISIONS"
    )
    presentation_mode, presentation_explicit = _presentation_mode_from_args(args)
    enable_subtitle, enable_tts = presentation_flags(presentation_mode)
    if demo_mode and enable_tts:
        if not getattr(args, "tts_provider", None) and not os.getenv("TTS_PROVIDER"):
            tts_provider = REALTIME_DEMO_SETTINGS.voice_tts_provider
        if not getattr(args, "voice", None) and not os.getenv("TTS_VOICE"):
            tts_voice = REALTIME_DEMO_SETTINGS.voice_tts_voice
        if not getattr(args, "tts_speed", None) and not os.getenv("TTS_SPEED"):
            tts_speed = REALTIME_DEMO_SETTINGS.voice_tts_speed
        if not getattr(args, "tts_queue_max", None) and not os.getenv("TTS_QUEUE_MAX"):
            tts_queue_max = REALTIME_DEMO_SETTINGS.voice_tts_queue_max
    enable_translation = bool(
        getattr(args, "translate", False)
        or getattr(args, "gui", False)
        or presentation_explicit
    )
    asr_provider = (
        getattr(args, "asr_provider", None)
        or os.getenv("ASR_PROVIDER")
        or "local_faster_whisper"
    )
    if demo_mode and not getattr(args, "asr_provider", None) and not os.getenv("ASR_PROVIDER"):
        asr_provider = "dashscope_realtime"
    asr_fallback_enabled = bool(getattr(args, "asr_fallback_enabled", True))
    dashscope_reconnect_attempts = max(
        0,
        int(getattr(args, "dashscope_reconnect_attempts", None) or os.getenv("DASHSCOPE_RECONNECT_ATTEMPTS") or 3),
    )
    cloud_asr_api_key = getattr(args, "cloud_asr_api_key", None) or os.getenv("CLOUD_ASR_API_KEY")
    cloud_asr_base_url = (
        getattr(args, "cloud_asr_base_url", None)
        or os.getenv("CLOUD_ASR_BASE_URL")
        or None
    )
    cloud_asr_model = (
        getattr(args, "cloud_asr_model", None)
        or os.getenv("CLOUD_ASR_MODEL")
        or "whisper-1"
    )
    dashscope_asr_api_key = (
        getattr(args, "dashscope_asr_api_key", None)
        or os.getenv("DASHSCOPE_ASR_API_KEY")
    )
    dashscope_asr_base_url = (
        getattr(args, "dashscope_asr_base_url", None)
        or os.getenv("DASHSCOPE_ASR_BASE_URL")
        or "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
    )
    dashscope_asr_model = (
        getattr(args, "dashscope_asr_model", None)
        or os.getenv("DASHSCOPE_ASR_MODEL")
        or "qwen3-asr-flash-realtime"
    )
    if asr_provider == "dashscope_realtime":
        audio_capture_mode = "vad"
        vad_enabled = True
        streaming_asr_enabled = True
        whisper_internal_vad = False

    return AppConfig(
        api_key=api_key,
        base_url=base_url,
        input_device_index=getattr(args, "input_device", None),
        output_device_index=getattr(args, "output_device", None),
        input_language=normalize_language_code(getattr(args, "input_language", "en"), default="en"),
        translation_language=normalize_language_code(getattr(args, "target_language", "zh"), default="zh"),
        presentation_mode=presentation_mode,
        enable_translation=enable_translation,
        enable_subtitle=enable_subtitle,
        enable_tts=enable_tts,
        audio_capture_mode=audio_capture_mode,
        vad_enabled=vad_enabled,
        vad_engine=getattr(args, "vad_engine", "energy"),
        vad_aggressiveness=vad_aggressiveness,
        vad_pre_roll_ms=vad_pre_roll_ms,
        vad_end_silence_ms=vad_end_silence_ms,
        min_segment_seconds=min_segment_seconds,
        max_segment_seconds=max_segment_seconds,
        dictionary_path=dictionary_path,
        topic=getattr(args, "topic", "") or (REALTIME_DEMO_SETTINGS.topic if demo_mode else ""),
        scenario_preset=scenario_preset,
        openai_model=openai_model,
        tts_voice=tts_voice,
        tts_provider=tts_provider,
        tts_model=tts_model,
        tts_queue_max=tts_queue_max,
        tts_speak_revisions=tts_speak_revisions,
        asr_provider=asr_provider,
        cloud_asr_api_key=cloud_asr_api_key,
        cloud_asr_base_url=cloud_asr_base_url,
        cloud_asr_model=cloud_asr_model,
        dashscope_asr_api_key=dashscope_asr_api_key,
        dashscope_asr_base_url=dashscope_asr_base_url,
        dashscope_asr_model=dashscope_asr_model,
        asr_fallback_enabled=asr_fallback_enabled,
        dashscope_reconnect_attempts=dashscope_reconnect_attempts,
        demo_mode=demo_mode,
        transcriber=getattr(args, "transcriber", "faster-whisper"),
        whisper_model=whisper_model,
        whisper_threads=whisper_threads,
        whisper_device=getattr(args, "whisper_device", "auto"),
        whisper_beam_size=whisper_beam_size,
        whisper_best_of=whisper_best_of,
        whisper_temperature=whisper_temperature,
        whisper_condition_on_previous_text=bool(
            getattr(args, "whisper_condition_on_previous_text", True)
        ),
        whisper_internal_vad=whisper_internal_vad,
        whisper_initial_prompt=getattr(args, "whisper_initial_prompt", "")
        or (REALTIME_DEMO_SETTINGS.whisper_initial_prompt if demo_mode else ""),
        whisper_prompt_max_chars=whisper_prompt_max_chars,
        asr_quality_preset=asr_quality_preset,
        streaming_asr_enabled=streaming_asr_enabled,
        partial_window_seconds=partial_window_seconds,
        partial_update_interval_ms=partial_update_interval_ms,
        final_merge_window=final_merge_window,
        chunk_history=chunk_history,
        phrase_time_limit=max(1, int(getattr(args, "phrase_time_limit", 8))),
        pause_threshold=max(0.1, float(getattr(args, "pause_threshold", 0.8))),
        ambient_duration=max(0.0, float(getattr(args, "ambient_duration", 2.0))),
        tts_speed=tts_speed,
        log_file=log_file,
        translation_temperature=float(getattr(args, "temperature", 0.0)),
        subtitle_font_size=subtitle_font_size,
        subtitle_max_lines=subtitle_max_lines,
        subtitle_always_on_top=bool(getattr(args, "subtitle_always_on_top", True)),
        subtitle_bilingual=bool(getattr(args, "subtitle_bilingual", False)),
        asr_correction_enabled=bool(getattr(args, "asr_correction_enabled", True)),
        asr_correction_window=asr_correction_window,
        asr_correction_max_revisions=asr_correction_max_revisions,
        correction_enabled=bool(getattr(args, "correction_enabled", True)),
        correction_window=correction_window,
        max_translation_queue=max_translation_queue,
        incremental_translation_policy=incremental_translation_policy,
        partial_translation_enabled=partial_translation_enabled,
        partial_translation_min_interval_ms=partial_translation_min_interval_ms,
        stop_join_timeout=stop_join_timeout,
        input_source_mode=input_source_mode,
        audio_calibration_seconds=audio_calibration_seconds,
        audio_quality_warning_enabled=audio_quality_warning_enabled,
        enable_loopback_input=enable_loopback_input,
    )


def _value_or_default(value, default):
    return default if value is None else value


def _env_truthy(name: str) -> bool:
    value = os.getenv(name, "").strip().casefold()
    return value in {"1", "true", "yes", "on"}


def normalize_presentation_mode(value: str | None, *, default: str = "subtitle_only") -> str:
    raw = str(value or "").strip()
    if not raw:
        return default
    if "(" in raw and ")" in raw:
        raw = raw[raw.rfind("(") + 1 : raw.rfind(")")].strip()
    normalized = raw.replace("-", "_").replace(" ", "_").casefold()
    aliases = {
        "subtitle": "subtitle_only",
        "subtitles": "subtitle_only",
        "subtitle_only": "subtitle_only",
        "text": "subtitle_only",
        "仅字幕": "subtitle_only",
        "字幕": "subtitle_only",
        "voice": "voice_only",
        "voice_only": "voice_only",
        "audio": "voice_only",
        "speech": "voice_only",
        "仅语音": "voice_only",
        "语音": "voice_only",
        "subtitle_voice": "subtitle_voice",
        "subtitles_voice": "subtitle_voice",
        "subtitle_and_voice": "subtitle_voice",
        "voice_subtitle": "subtitle_voice",
        "字幕语音": "subtitle_voice",
        "字幕+语音": "subtitle_voice",
    }
    return aliases.get(normalized, default)


def presentation_flags(mode: str) -> tuple[bool, bool]:
    normalized = normalize_presentation_mode(mode)
    return normalized != "voice_only", normalized in {"voice_only", "subtitle_voice"}


def _presentation_mode_from_args(args) -> tuple[str, bool]:
    explicit_value = getattr(args, "presentation_mode", None) or os.getenv("PRESENTATION_MODE")
    if explicit_value:
        return normalize_presentation_mode(explicit_value), True

    enable_subtitle = bool(getattr(args, "enable_subtitle", True))
    enable_tts = bool(getattr(args, "tts", False))
    if enable_tts and not enable_subtitle:
        return "voice_only", False
    if enable_tts:
        return "subtitle_voice", False
    return "subtitle_only", False
