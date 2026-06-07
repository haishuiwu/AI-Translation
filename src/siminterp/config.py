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
from .presentation import (
    PRESENTATION_MODE_VALUES,
    normalize_presentation_mode as _normalize_presentation_mode,
    presentation_flags as _presentation_flags,
)
from .scenario_presets import normalize_scenario_preset, scenario_values
from .translation.incremental import normalize_translation_policy


PRESENTATION_MODES: tuple[str, ...] = PRESENTATION_MODE_VALUES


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
    partial_translation_model: str
    tts_voice: str
    tts_provider: str
    tts_model: str
    tts_queue_max: int
    tts_delay_buffer_ms: int
    tts_compaction_enabled: bool
    tts_adaptive_speed_enabled: bool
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
    streaming_translation_enabled: bool
    translation_stream_update_interval_ms: int
    adaptive_realtime_enabled: bool
    stop_join_timeout: float
    enable_segment_versioning: bool = True
    subtitle_show_stability: bool = True
    revision_respect_locked_segments: bool = True
    revision_reason_enabled: bool = True
    revision_undo_enabled: bool = True
    revision_large_change_threshold: float = 0.45
    session_search_enabled: bool = True
    session_qa_enabled: bool = True
    export_markdown_enabled: bool = True
    export_html_enabled: bool = True
    evaluation_manifest_path: Path = Path("tests/fixtures/evaluation_manifest.json")
    evaluation_output_dir: Path = Path("eval/reports")
    evaluation_compare_baseline: Optional[Path] = None
    input_source_mode: str = "device"
    audio_calibration_seconds: float = 3.0
    audio_quality_warning_enabled: bool = True
    enable_loopback_input: bool = False
    voice_crosstalk_confirmation_required: bool = True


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
    streaming_translation_arg = getattr(args, "streaming_translation_enabled", None)
    if streaming_translation_arg is None:
        streaming_translation_enabled = _env_bool("STREAMING_TRANSLATION_ENABLED", True)
    else:
        streaming_translation_enabled = bool(streaming_translation_arg)
    if _env_truthy("STREAMING_TRANSLATION_DISABLED"):
        streaming_translation_enabled = False
    translation_stream_update_interval_ms = max(
        0,
        int(
            _value_or_default(
                getattr(args, "translation_stream_update_interval_ms", None),
                os.getenv("TRANSLATION_STREAM_UPDATE_INTERVAL_MS") or 80,
            )
        ),
    )
    adaptive_realtime_enabled = _env_bool("ADAPTIVE_REALTIME_ENABLED", True)
    adaptive_arg = getattr(args, "adaptive_realtime_enabled", None)
    if adaptive_arg is not None:
        adaptive_realtime_enabled = bool(adaptive_arg)
    if _env_truthy("ADAPTIVE_REALTIME_DISABLED"):
        adaptive_realtime_enabled = False
    stop_join_timeout = max(0.2, float(getattr(args, "stop_join_timeout", 0.8)))
    enable_segment_versioning = not (
        bool(getattr(args, "segment_versioning_disabled", False)) or _env_truthy("SEGMENT_VERSIONING_DISABLED")
    )
    subtitle_show_stability_arg = getattr(args, "subtitle_show_stability", None)
    subtitle_show_stability = _env_bool("SUBTITLE_SHOW_STABILITY", True)
    if subtitle_show_stability_arg is not None:
        subtitle_show_stability = bool(subtitle_show_stability_arg)
    revision_respect_arg = getattr(args, "revision_respect_locked_segments", None)
    revision_respect_locked_segments = _env_bool("REVISION_RESPECT_LOCKED_SEGMENTS", True)
    if revision_respect_arg is not None:
        revision_respect_locked_segments = bool(revision_respect_arg)
    revision_reason_enabled = not (
        bool(getattr(args, "revision_reason_disabled", False)) or _env_truthy("REVISION_REASON_DISABLED")
    )
    revision_undo_enabled = not (
        bool(getattr(args, "revision_undo_disabled", False)) or _env_truthy("REVISION_UNDO_DISABLED")
    )
    revision_threshold_arg = getattr(args, "revision_large_change_threshold", None)
    revision_threshold_value = (
        revision_threshold_arg
        if revision_threshold_arg is not None
        else os.getenv("REVISION_LARGE_CHANGE_THRESHOLD") or 0.45
    )
    revision_large_change_threshold = _clamped_float(
        revision_threshold_value,
        minimum=0.0,
        maximum=1.0,
    )
    session_search_enabled = not (
        bool(getattr(args, "session_search_disabled", False)) or _env_truthy("SESSION_SEARCH_DISABLED")
    )
    session_qa_enabled = not (
        bool(getattr(args, "session_qa_disabled", False)) or _env_truthy("SESSION_QA_DISABLED")
    )
    export_markdown_enabled = not (
        bool(getattr(args, "export_markdown_disabled", False)) or _env_truthy("EXPORT_MARKDOWN_DISABLED")
    )
    export_html_enabled = not (
        bool(getattr(args, "export_html_disabled", False)) or _env_truthy("EXPORT_HTML_DISABLED")
    )
    evaluation_manifest_path = Path(
        getattr(args, "evaluation_manifest_path", None)
        or os.getenv("EVALUATION_MANIFEST_PATH")
        or "tests/fixtures/evaluation_manifest.json"
    ).expanduser()
    evaluation_output_dir = Path(
        getattr(args, "evaluation_output_dir", None)
        or os.getenv("EVALUATION_OUTPUT_DIR")
        or "eval/reports"
    ).expanduser()
    baseline_value = getattr(args, "evaluation_compare_baseline", None) or os.getenv("EVALUATION_COMPARE_BASELINE")
    evaluation_compare_baseline = Path(baseline_value).expanduser() if baseline_value else None
    input_source_mode = (os.getenv("INPUT_SOURCE_MODE") or "device").strip() or "device"
    audio_calibration_seconds = max(3.0, min(5.0, float(os.getenv("AUDIO_CALIBRATION_SECONDS") or 3.0)))
    audio_quality_warning_enabled = not _env_truthy("AUDIO_QUALITY_WARNING_DISABLED")
    enable_loopback_input = _env_truthy("ENABLE_LOOPBACK_INPUT")
    voice_crosstalk_confirmation_required = _env_bool("VOICE_CROSSTALK_CONFIRMATION_REQUIRED", True)
    if bool(getattr(args, "voice_crosstalk_confirmation_disabled", False)) or _env_truthy(
        "VOICE_CROSSTALK_CONFIRMATION_DISABLED"
    ):
        voice_crosstalk_confirmation_required = False

    # Priority: CLI args > Environment variables > Default values
    openai_model = (
        getattr(args, "model", None)
        or os.getenv("OPENAI_TRANSLATION_MODEL")
        or DEFAULT_TRANSLATION_MODEL
    )
    if demo_mode and not getattr(args, "model", None) and not os.getenv("OPENAI_TRANSLATION_MODEL"):
        openai_model = REALTIME_DEMO_SETTINGS.openai_model
    partial_translation_model = (
        getattr(args, "partial_translation_model", None)
        or os.getenv("PARTIAL_TRANSLATION_MODEL")
        or os.getenv("OPENAI_PARTIAL_TRANSLATION_MODEL")
        or default_partial_translation_model(openai_model, base_url)
    )
    tts_model = (
        getattr(args, "tts_model", None)
        or os.getenv("OPENAI_TTS_MODEL")
        or DEFAULT_TTS_MODEL
    )
    tts_provider = getattr(args, "tts_provider", None) or os.getenv("TTS_PROVIDER") or "openai"
    tts_voice = getattr(args, "voice", None) or os.getenv("TTS_VOICE") or "alloy"
    tts_speed = max(0.25, float(getattr(args, "tts_speed", None) or os.getenv("TTS_SPEED") or 1.0))
    tts_queue_max = max(1, int(getattr(args, "tts_queue_max", None) or os.getenv("TTS_QUEUE_MAX") or 3))
    tts_delay_buffer_ms = max(
        0,
        int(getattr(args, "tts_delay_buffer_ms", None) or os.getenv("TTS_DELAY_BUFFER_MS") or 600),
    )
    tts_compaction_enabled = _env_bool("TTS_COMPACTION_ENABLED", True)
    if bool(getattr(args, "tts_compaction_disabled", False)) or _env_truthy("TTS_COMPACTION_DISABLED"):
        tts_compaction_enabled = False
    tts_adaptive_speed_enabled = bool(getattr(args, "tts_adaptive_speed_enabled", False)) or _env_truthy(
        "TTS_ADAPTIVE_SPEED_ENABLED"
    )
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
        partial_translation_model=partial_translation_model,
        tts_voice=tts_voice,
        tts_provider=tts_provider,
        tts_model=tts_model,
        tts_queue_max=tts_queue_max,
        tts_delay_buffer_ms=tts_delay_buffer_ms,
        tts_compaction_enabled=tts_compaction_enabled,
        tts_adaptive_speed_enabled=tts_adaptive_speed_enabled,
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
        streaming_translation_enabled=streaming_translation_enabled,
        translation_stream_update_interval_ms=translation_stream_update_interval_ms,
        adaptive_realtime_enabled=adaptive_realtime_enabled,
        stop_join_timeout=stop_join_timeout,
        enable_segment_versioning=enable_segment_versioning,
        subtitle_show_stability=subtitle_show_stability,
        revision_respect_locked_segments=revision_respect_locked_segments,
        revision_reason_enabled=revision_reason_enabled,
        revision_undo_enabled=revision_undo_enabled,
        revision_large_change_threshold=revision_large_change_threshold,
        session_search_enabled=session_search_enabled,
        session_qa_enabled=session_qa_enabled,
        export_markdown_enabled=export_markdown_enabled,
        export_html_enabled=export_html_enabled,
        evaluation_manifest_path=evaluation_manifest_path,
        evaluation_output_dir=evaluation_output_dir,
        evaluation_compare_baseline=evaluation_compare_baseline,
        input_source_mode=input_source_mode,
        audio_calibration_seconds=audio_calibration_seconds,
        audio_quality_warning_enabled=audio_quality_warning_enabled,
        enable_loopback_input=enable_loopback_input,
        voice_crosstalk_confirmation_required=voice_crosstalk_confirmation_required,
    )


def _value_or_default(value, default):
    return default if value is None else value


def _env_truthy(name: str) -> bool:
    value = os.getenv(name, "").strip().casefold()
    return value in {"1", "true", "yes", "on"}


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().casefold() in {"1", "true", "yes", "on"}


def _clamped_float(value, *, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, float(value)))


def default_partial_translation_model(openai_model: str, base_url: str | None) -> str:
    model = str(openai_model or "").strip()
    endpoint = str(base_url or "").strip().casefold()
    if model.startswith("qwen") or "dashscope.aliyuncs.com" in endpoint:
        return "qwen-turbo"
    return model


def _default_partial_translation_model(openai_model: str, base_url: str | None) -> str:
    return default_partial_translation_model(openai_model, base_url)


def normalize_presentation_mode(value: str | None, *, default: str = "subtitle_only") -> str:
    return _normalize_presentation_mode(value, default=default).value


def presentation_flags(mode: str) -> tuple[bool, bool]:
    return _presentation_flags(mode)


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
