from __future__ import annotations

import argparse
from typing import Sequence

from .openai_models import (
    DEFAULT_TTS_MODEL,
    DEFAULT_TRANSLATION_MODEL,
    TTS_MODELS,
    TRANSLATION_MODELS,
)
from .asr_presets import ASR_QUALITY_PRESETS
from .scenario_presets import SCENARIO_PRESET_KEYS
from .config import PRESENTATION_MODES
from .translation.incremental import SUPPORTED_POLICIES


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Simultaneous interpretation tool with modular speech recognition, translation, "
            "and text-to-speech components."
        )
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="Only list input and output audio devices, then exit.",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Launch the graphical user interface.",
    )
    parser.add_argument(
        "--demo-mode",
        action="store_true",
        help="Load the recommended demo configuration and show demo health status.",
    )
    parser.add_argument(
        "--input-device",
        type=int,
        help="Index of the microphone to use. Defaults to the system default device.",
    )
    parser.add_argument(
        "--output-device",
        type=int,
        help="Index of the playback device to use for audio translation.",
    )
    parser.add_argument(
        "--input-language",
        default="en",
        help="Language code expected from microphone input: auto, en, ja, ko, fr, es, or de.",
    )
    parser.add_argument(
        "--target-language",
        default="zh",
        help="Language code or name for translation output. Defaults to zh.",
    )
    parser.add_argument(
        "--scenario-preset",
        choices=SCENARIO_PRESET_KEYS,
        help="Scenario preset for live interpretation, such as technical, conference, course, fast, or accurate.",
    )
    parser.add_argument(
        "--translate",
        action="store_true",
        help="Enable translation of transcripts using the OpenAI API.",
    )
    parser.add_argument(
        "--audio-capture-mode",
        choices=["legacy", "vad"],
        default="legacy",
        help="Audio segmentation mode. legacy keeps the existing speech_recognition listener; vad uses streaming voice activity segmentation.",
    )
    parser.add_argument(
        "--vad",
        action="store_true",
        dest="vad_enabled",
        help="Shortcut for --audio-capture-mode vad.",
    )
    parser.add_argument(
        "--vad-engine",
        choices=["energy", "webrtcvad"],
        default="energy",
        help="VAD engine. webrtcvad is optional and falls back to energy if unavailable.",
    )
    parser.add_argument(
        "--vad-aggressiveness",
        type=int,
        default=None,
        help="VAD aggressiveness from 0 to 3.",
    )
    parser.add_argument(
        "--vad-pre-roll-ms",
        type=int,
        default=None,
        help="Milliseconds of audio kept before detected speech to avoid missing sentence starts.",
    )
    parser.add_argument(
        "--vad-end-silence-ms",
        type=int,
        default=None,
        help="Milliseconds of silence before a VAD segment is considered complete.",
    )
    parser.add_argument(
        "--min-segment-seconds",
        type=float,
        default=None,
        help="Minimum VAD segment duration to send to ASR.",
    )
    parser.add_argument(
        "--max-segment-seconds",
        type=float,
        default=None,
        help="Maximum VAD segment duration before a segment is forced out.",
    )
    parser.add_argument(
        "--no-subtitle",
        action="store_false",
        dest="enable_subtitle",
        help="Disable subtitle display in GUI mode.",
    )
    parser.add_argument(
        "--subtitle-font-size",
        type=int,
        default=20,
        help="Font size for subtitles, from 8 to 36.",
    )
    parser.add_argument(
        "--subtitle-max-lines",
        type=int,
        default=4,
        help="Number of recent lines shown in the floating subtitle window, from 3 to 6.",
    )
    parser.add_argument(
        "--subtitle-bilingual",
        action="store_true",
        help="Show source text above Chinese subtitles.",
    )
    parser.add_argument(
        "--hide-subtitle-stability",
        action="store_false",
        dest="subtitle_show_stability",
        default=None,
        help="Hide realtime stability markers such as temporary and revised labels in subtitle text.",
    )
    parser.add_argument(
        "--subtitle-window-not-top",
        action="store_false",
        dest="subtitle_always_on_top",
        default=True,
        help="Do not keep the floating subtitle window always on top.",
    )
    parser.add_argument(
        "--no-asr-correction",
        action="store_false",
        dest="asr_correction_enabled",
        default=True,
        help="Disable automatic correction of recent ASR source transcripts.",
    )
    parser.add_argument(
        "--no-segment-versioning",
        action="store_true",
        dest="segment_versioning_disabled",
        help="Disable V2 segment version checks and stale-event protection.",
    )
    parser.add_argument(
        "--asr-correction-window",
        type=int,
        default=None,
        help="Number of recent source transcript segments that may be corrected, from 1 to 3.",
    )
    parser.add_argument(
        "--asr-correction-max-revisions",
        type=int,
        default=None,
        help="Maximum ASR source revisions allowed per segment.",
    )
    parser.add_argument(
        "--no-correction",
        action="store_false",
        dest="correction_enabled",
        help="Disable automatic correction of recent subtitle lines.",
    )
    parser.add_argument(
        "--revision-ignore-locked",
        action="store_false",
        dest="revision_respect_locked_segments",
        default=None,
        help="Allow revision components to ignore locked-segment protection where supported.",
    )
    parser.add_argument(
        "--no-revision-reason",
        action="store_true",
        dest="revision_reason_disabled",
        help="Do not request/display structured reasons for automatic revisions.",
    )
    parser.add_argument(
        "--no-revision-undo",
        action="store_true",
        dest="revision_undo_disabled",
        help="Disable GUI undo for the latest automatic revision.",
    )
    parser.add_argument(
        "--revision-large-change-threshold",
        type=float,
        default=None,
        help="Ratio threshold from 0.0 to 1.0 used to mark a revision as a large change.",
    )
    parser.add_argument(
        "--correction-window",
        type=int,
        default=None,
        help="Number of recent subtitle lines that may be corrected, from 1 to 3.",
    )
    parser.add_argument(
        "--max-translation-queue",
        type=int,
        default=None,
        help="Maximum pending transcript chunks waiting for translation before stale chunks are dropped.",
    )
    parser.add_argument(
        "--incremental-translation-policy",
        choices=SUPPORTED_POLICIES,
        default=None,
        help="Incremental translation policy for partial/final scheduling: fast, balanced, or accurate.",
    )
    parser.add_argument(
        "--partial-translation",
        action="store_true",
        dest="partial_translation_enabled",
        default=None,
        help="Enable partial translation scheduling before final ASR results.",
    )
    parser.add_argument(
        "--no-partial-translation",
        action="store_false",
        dest="partial_translation_enabled",
        help="Disable partial translation while keeping final translation enabled.",
    )
    parser.add_argument(
        "--partial-translation-min-interval-ms",
        type=int,
        default=None,
        help="Override the policy minimum interval between partial translation calls. Use 0 for policy default.",
    )
    parser.add_argument(
        "--streaming-translation",
        action="store_true",
        dest="streaming_translation_enabled",
        default=None,
        help="Stream translation tokens into the subtitle view as they arrive.",
    )
    parser.add_argument(
        "--no-streaming-translation",
        action="store_false",
        dest="streaming_translation_enabled",
        help="Disable token-level streaming subtitle previews for translation.",
    )
    parser.add_argument(
        "--translation-stream-update-interval-ms",
        type=int,
        default=None,
        help="Minimum interval between streaming subtitle preview updates.",
    )
    parser.add_argument(
        "--no-adaptive-realtime",
        action="store_false",
        dest="adaptive_realtime_enabled",
        default=None,
        help="Disable adaptive partial ASR/translation throttling under realtime pressure.",
    )
    parser.add_argument(
        "--stop-join-timeout",
        type=float,
        default=0.8,
        help="Seconds to wait for each worker during shutdown.",
    )
    parser.add_argument(
        "--base-url",
        help="Base URL for the OpenAI API (e.g. for using a proxy or compatible service).",
    )
    parser.add_argument(
        "--tts",
        action="store_true",
        help="Enable audio playback of translations via OpenAI text-to-speech.",
    )
    parser.add_argument(
        "--presentation-mode",
        choices=PRESENTATION_MODES,
        help=(
            "Presentation mode for translated output: subtitle_only, voice_only, or subtitle_voice. "
            "When set, it explicitly controls subtitle and TTS output."
        ),
    )
    parser.add_argument(
        "--model",
        help=(
            "OpenAI model identifier to use for translation. "
            "Currently supported options include gpt-5, gpt-5-mini, gpt-5-nano, gpt-4o, gpt-4o-mini, deepseek-chat, and deepseek-reasoner. "
            "Can be set via OPENAI_TRANSLATION_MODEL env var."
        ),
    )
    parser.add_argument(
        "--partial-translation-model",
        help=(
            "Model identifier used for temporary partial subtitles. "
            "Can be set via PARTIAL_TRANSLATION_MODEL env var."
        ),
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.0,
        help="Sampling temperature for translation responses.",
    )
    parser.add_argument(
        "--tts-provider",
        choices=["openai", "coqui", "edge-tts"],
        default=None,
        help="Text-to-speech provider to use (openai, coqui, or edge-tts).",
    )
    parser.add_argument(
        "--tts-model",
        help=(
            "OpenAI text-to-speech model to use when --tts is enabled. "
            "Select from the latest releases such as gpt-4o-mini-tts, gpt-4.1-tts, or gpt-4.1-mini-tts. "
            "Can be set via OPENAI_TTS_MODEL env var."
        ),
    )
    parser.add_argument(
        "--voice",
        default=None,
        help="Voice preset for text-to-speech playback.",
    )
    parser.add_argument(
        "--tts-speed",
        type=float,
        default=None,
        help="Playback speed multiplier for text-to-speech audio.",
    )
    parser.add_argument(
        "--tts-queue-max",
        type=int,
        default=None,
        help="Maximum stable translation speech tasks kept before older speech tasks are dropped.",
    )
    parser.add_argument(
        "--tts-delay-buffer-ms",
        type=int,
        default=None,
        help="Milliseconds to buffer stable translations before speaking, allowing near-term revisions to replace them.",
    )
    parser.add_argument(
        "--no-tts-compaction",
        action="store_true",
        dest="tts_compaction_disabled",
        help="Disable dropping old speech tasks when the TTS queue is full.",
    )
    parser.add_argument(
        "--tts-adaptive-speed",
        action="store_true",
        dest="tts_adaptive_speed_enabled",
        help="Slightly speed up TTS playback while speech backlog is present.",
    )
    parser.add_argument(
        "--no-voice-crosstalk-confirmation",
        action="store_true",
        dest="voice_crosstalk_confirmation_disabled",
        help="Do not require confirmation for high-risk microphone plus speaker voice output.",
    )
    parser.add_argument(
        "--tts-speak-revisions",
        action="store_true",
        help="Speak revised translations even when an earlier version of the same segment has already started playing.",
    )
    parser.add_argument(
        "--no-session-search",
        action="store_true",
        dest="session_search_disabled",
        help="Disable session-memory search features where exposed by the UI.",
    )
    parser.add_argument(
        "--no-session-qa",
        action="store_true",
        dest="session_qa_disabled",
        help="Disable grounded Q&A over the current session.",
    )
    parser.add_argument(
        "--no-export-markdown",
        action="store_true",
        dest="export_markdown_disabled",
        help="Skip Markdown when exporting session reports.",
    )
    parser.add_argument(
        "--no-export-html",
        action="store_true",
        dest="export_html_disabled",
        help="Skip self-contained HTML when exporting session reports.",
    )
    parser.add_argument(
        "--evaluation-report",
        action="store_true",
        help="Generate a lightweight V2 evaluation fixture readiness report and exit.",
    )
    parser.add_argument(
        "--evaluation-manifest",
        dest="evaluation_manifest_path",
        help="Path to the evaluation fixture manifest. Defaults to tests/fixtures/evaluation_manifest.json.",
    )
    parser.add_argument(
        "--evaluation-output-dir",
        help="Directory for evaluation report JSON and Markdown outputs.",
    )
    parser.add_argument(
        "--evaluation-compare-baseline",
        help="Optional baseline evaluation JSON report path for regression comparison.",
    )
    parser.add_argument(
        "--evaluation-run-id",
        default=None,
        help="Run identifier used in generated evaluation reports.",
    )
    parser.add_argument(
        "--transcriber",
        choices=["whispercpp", "faster-whisper"],
        default="faster-whisper",
        help="Speech-to-text backend to use.",
    )
    parser.add_argument(
        "--asr-provider",
        choices=["local_faster_whisper", "cloud_openai", "dashscope_realtime"],
        help=(
            "ASR provider. local_faster_whisper uses the local faster-whisper backend; "
            "cloud_openai uses a cloud OpenAI-compatible audio transcription API; "
            "dashscope_realtime uses Alibaba DashScope realtime ASR."
        ),
    )
    parser.add_argument(
        "--no-asr-fallback",
        action="store_false",
        dest="asr_fallback_enabled",
        default=True,
        help="Disable automatic fallback from cloud ASR providers to local faster-whisper.",
    )
    parser.add_argument(
        "--asr-quality-preset",
        choices=ASR_QUALITY_PRESETS,
        default=None,
        help="ASR quality preset used to fill unspecified realtime decoding settings.",
    )
    parser.add_argument(
        "--cloud-asr-api-key",
        help="API key for cloud ASR. Can be set via CLOUD_ASR_API_KEY.",
    )
    parser.add_argument(
        "--cloud-asr-base-url",
        help="Base URL for cloud ASR. Can be set via CLOUD_ASR_BASE_URL.",
    )
    parser.add_argument(
        "--cloud-asr-model",
        help="Model name for cloud ASR. Can be set via CLOUD_ASR_MODEL.",
    )
    parser.add_argument(
        "--dashscope-asr-api-key",
        help="API key for DashScope realtime ASR. Can be set via DASHSCOPE_ASR_API_KEY.",
    )
    parser.add_argument(
        "--dashscope-asr-base-url",
        help="WebSocket URL for DashScope realtime ASR. Can be set via DASHSCOPE_ASR_BASE_URL.",
    )
    parser.add_argument(
        "--dashscope-asr-model",
        help="Model name for DashScope realtime ASR. Can be set via DASHSCOPE_ASR_MODEL.",
    )
    parser.add_argument(
        "--dashscope-reconnect-attempts",
        type=int,
        default=None,
        help="Maximum reconnect attempts for DashScope realtime ASR before falling back or reporting an error.",
    )
    parser.add_argument(
        "--whisper-model",
        default=None,
        help="Model name or path for the Whisper backend (e.g., tiny, base.en, small, medium, custom path).",
    )
    parser.add_argument(
        "--whisper-threads",
        type=int,
        help="Number of CPU threads for whisper.cpp. Defaults to automatic selection.",
    )
    parser.add_argument(
        "--whisper-device",
        default="auto",
        choices=["cpu", "cuda", "auto"],
        help="Device to use for inference (cpu, cuda, or auto). Default is auto.",
    )
    parser.add_argument(
        "--whisper-beam-size",
        type=int,
        default=None,
        help="Beam size for faster-whisper decoding. Higher values can improve accuracy at higher latency.",
    )
    parser.add_argument(
        "--whisper-best-of",
        type=int,
        default=None,
        help="Number of candidates for faster-whisper sampling fallback.",
    )
    parser.add_argument(
        "--whisper-temperature",
        type=float,
        default=0.0,
        help="Temperature for faster-whisper decoding.",
    )
    parser.add_argument(
        "--no-whisper-condition-on-previous-text",
        action="store_false",
        dest="whisper_condition_on_previous_text",
        default=True,
        help="Disable faster-whisper conditioning on previous text within the same audio chunk.",
    )
    parser.add_argument(
        "--whisper-initial-prompt",
        default="",
        help="Short prompt to help Whisper recognise topic-specific terms.",
    )
    parser.add_argument(
        "--whisper-prompt-max-chars",
        type=int,
        default=600,
        help="Maximum characters kept in the generated Whisper initial prompt.",
    )
    parser.add_argument(
        "--whisper-internal-vad",
        action="store_true",
        dest="whisper_internal_vad",
        default=None,
        help="Enable faster-whisper internal VAD filtering.",
    )
    parser.add_argument(
        "--no-whisper-internal-vad",
        action="store_false",
        dest="whisper_internal_vad",
        help="Disable faster-whisper internal VAD filtering.",
    )
    parser.add_argument(
        "--streaming-asr",
        action="store_true",
        dest="streaming_asr_enabled",
        default=True,
        help="Enable rolling-window partial ASR in VAD mode.",
    )
    parser.add_argument(
        "--no-streaming-asr",
        action="store_false",
        dest="streaming_asr_enabled",
        help="Disable rolling-window partial ASR.",
    )
    parser.add_argument(
        "--partial-window-seconds",
        type=float,
        default=None,
        help="Seconds of recent audio used for each partial ASR update.",
    )
    parser.add_argument(
        "--partial-update-interval-ms",
        type=int,
        default=None,
        help="Minimum interval between partial ASR updates.",
    )
    parser.add_argument(
        "--final-merge-window",
        type=int,
        default=3,
        help="Number of recent segments considered when merging final and revised subtitles.",
    )
    parser.add_argument(
        "--history",
        type=int,
        default=None,
        help="Number of previous translated chunks to include as context.",
    )
    parser.add_argument(
        "--phrase-time-limit",
        type=int,
        default=8,
        help="Maximum length of captured phrases in seconds.",
    )
    parser.add_argument(
        "--pause-threshold",
        type=float,
        default=0.8,
        help="Seconds of non-speaking audio before a phrase is considered complete.",
    )
    parser.add_argument(
        "--ambient-duration",
        type=float,
        default=2.0,
        help="Seconds to sample ambient noise before listening starts.",
    )
    parser.add_argument(
        "--dictionary",
        help="Path to a custom dictionary mapping domain-specific terminology (term=translation).",
    )
    parser.add_argument(
        "--topic",
        default="",
        help="Optional description of the conversation topic to guide translation tone.",
    )
    parser.add_argument(
        "--log-file",
        default="logfile.txt",
        help="Path to the file where transcripts and translations are appended.",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    return parser.parse_args(argv)
