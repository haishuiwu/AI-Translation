from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.siminterp.asr_presets import preset_values
from src.siminterp.cli import parse_args
from src.siminterp.config import build_config


class ASRRealtimeConfigTests(unittest.TestCase):
    def test_realtime_asr_preset_uses_low_latency_partial_settings(self) -> None:
        preset = preset_values("realtime")

        self.assertLessEqual(preset.partial_window_seconds, 1.5)
        self.assertLessEqual(preset.partial_update_interval_ms, 250)
        self.assertEqual(preset.whisper_beam_size, 1)
        self.assertEqual(preset.whisper_best_of, 1)

    def test_subtitle_font_size_allows_smaller_readable_values(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--subtitle-font-size",
                    "6",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.subtitle_font_size, 8)

    def test_balanced_preset_fills_unspecified_asr_options(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--audio-capture-mode",
                    "vad",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        preset = preset_values("balanced")
        self.assertEqual(config.asr_quality_preset, "balanced")
        self.assertEqual(config.whisper_model, preset.whisper_model)
        self.assertEqual(config.whisper_beam_size, preset.whisper_beam_size)
        self.assertEqual(config.whisper_best_of, preset.whisper_best_of)
        self.assertEqual(config.partial_window_seconds, preset.partial_window_seconds)
        self.assertEqual(config.partial_update_interval_ms, preset.partial_update_interval_ms)
        self.assertTrue(config.streaming_asr_enabled)
        self.assertFalse(config.whisper_internal_vad)

    def test_streaming_translation_can_be_disabled_from_cli(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--no-streaming-translation",
                    "--translation-stream-update-interval-ms",
                    "25",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertFalse(config.streaming_translation_enabled)
        self.assertEqual(config.translation_stream_update_interval_ms, 25)

    def test_partial_translation_model_defaults_to_qwen_turbo_for_dashscope(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--base-url",
                    "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "--model",
                    "qwen-plus",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.openai_model, "qwen-plus")
        self.assertEqual(config.partial_translation_model, "qwen-turbo")

    def test_partial_translation_model_can_be_overridden_from_cli(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--model",
                    "qwen-plus",
                    "--partial-translation-model",
                    "qwen-flash",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.partial_translation_model, "qwen-flash")

    def test_explicit_cli_values_override_preset_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--audio-capture-mode",
                    "vad",
                    "--asr-quality-preset",
                    "accurate",
                    "--whisper-model",
                    "base.en",
                    "--whisper-beam-size",
                    "2",
                    "--whisper-best-of",
                    "1",
                    "--partial-window-seconds",
                    "3",
                    "--partial-update-interval-ms",
                    "500",
                    "--whisper-internal-vad",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.asr_quality_preset, "accurate")
        self.assertEqual(config.whisper_model, "base.en")
        self.assertEqual(config.whisper_beam_size, 2)
        self.assertEqual(config.whisper_best_of, 1)
        self.assertEqual(config.partial_window_seconds, 3.0)
        self.assertEqual(config.partial_update_interval_ms, 500)
        self.assertTrue(config.whisper_internal_vad)

    def test_demo_mode_loads_recommended_realtime_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--demo-mode",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertTrue(config.demo_mode)
        self.assertEqual(config.asr_provider, "dashscope_realtime")
        self.assertEqual(config.openai_model, "qwen-plus")
        self.assertTrue(config.asr_fallback_enabled)
        self.assertEqual(config.dashscope_reconnect_attempts, 3)
        self.assertEqual(config.audio_capture_mode, "vad")
        self.assertTrue(config.vad_enabled)
        self.assertTrue(config.streaming_asr_enabled)
        self.assertFalse(config.whisper_internal_vad)
        self.assertEqual(config.vad_pre_roll_ms, 500)
        self.assertEqual(config.vad_end_silence_ms, 900)
        self.assertEqual(config.min_segment_seconds, 0.8)
        self.assertEqual(config.max_segment_seconds, 8.0)
        self.assertIn("Docker Compose", config.topic)
        self.assertIn("Kubernetes", config.whisper_initial_prompt)
        self.assertEqual(config.presentation_mode, "subtitle_only")
        self.assertFalse(config.enable_tts)

    def test_demo_mode_with_voice_presentation_uses_voice_demo_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--demo-mode",
                    "--presentation-mode",
                    "subtitle_voice",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.presentation_mode, "subtitle_voice")
        self.assertTrue(config.enable_tts)
        self.assertEqual(config.tts_provider, "edge-tts")
        self.assertEqual(config.tts_voice, "zh-CN-XiaoxiaoNeural")
        self.assertEqual(config.tts_speed, 1.0)
        self.assertEqual(config.tts_queue_max, 3)
        self.assertEqual(config.tts_delay_buffer_ms, 600)
        self.assertTrue(config.tts_compaction_enabled)
        self.assertFalse(config.tts_adaptive_speed_enabled)

    def test_no_asr_fallback_and_reconnect_attempts_are_configurable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--no-asr-fallback",
                    "--dashscope-reconnect-attempts",
                    "5",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertFalse(config.asr_fallback_enabled)
        self.assertEqual(config.dashscope_reconnect_attempts, 5)

    def test_config_normalizes_multilingual_input_and_target_languages(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--input-language",
                    "auto",
                    "--target-language",
                    "中文",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.input_language, "auto")
        self.assertEqual(config.translation_language, "zh")

    def test_tts_queue_max_is_configurable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--tts",
                    "--tts-queue-max",
                    "2",
                    "--tts-delay-buffer-ms",
                    "250",
                    "--no-tts-compaction",
                    "--tts-adaptive-speed",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertTrue(config.enable_tts)
        self.assertEqual(config.tts_queue_max, 2)
        self.assertEqual(config.tts_delay_buffer_ms, 250)
        self.assertFalse(config.tts_compaction_enabled)
        self.assertTrue(config.tts_adaptive_speed_enabled)
        self.assertTrue(config.voice_crosstalk_confirmation_required)
        self.assertEqual(config.presentation_mode, "subtitle_voice")
        self.assertFalse(config.tts_speak_revisions)

    def test_voice_crosstalk_confirmation_can_be_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--presentation-mode",
                    "subtitle_voice",
                    "--no-voice-crosstalk-confirmation",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertTrue(config.enable_tts)
        self.assertFalse(config.voice_crosstalk_confirmation_required)

    def test_tts_speak_revisions_is_configurable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--presentation-mode",
                    "subtitle_voice",
                    "--tts-speak-revisions",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertTrue(config.enable_tts)
        self.assertTrue(config.tts_speak_revisions)

    def test_default_presentation_mode_is_subtitle_only(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.presentation_mode, "subtitle_only")
        self.assertTrue(config.enable_subtitle)
        self.assertFalse(config.enable_tts)

    def test_voice_only_presentation_mode_disables_subtitles_and_enables_tts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--presentation-mode",
                    "voice_only",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.presentation_mode, "voice_only")
        self.assertFalse(config.enable_subtitle)
        self.assertTrue(config.enable_tts)
        self.assertTrue(config.enable_translation)

    def test_subtitle_voice_presentation_mode_enables_both_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--presentation-mode",
                    "subtitle_voice",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.presentation_mode, "subtitle_voice")
        self.assertTrue(config.enable_subtitle)
        self.assertTrue(config.enable_tts)

    def test_v21_audio_input_environment_options(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {
                    "OPENAI_API_KEY": "test-key",
                    "ENABLE_LOOPBACK_INPUT": "true",
                    "AUDIO_CALIBRATION_SECONDS": "5",
                    "AUDIO_QUALITY_WARNING_DISABLED": "true",
                },
                clear=True,
            ):
                config = build_config(args)

        self.assertTrue(config.enable_loopback_input)
        self.assertEqual(config.audio_calibration_seconds, 5.0)
        self.assertFalse(config.audio_quality_warning_enabled)

    def test_v2_remaining_feature_flags_are_configurable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--no-segment-versioning",
                    "--hide-subtitle-stability",
                    "--revision-ignore-locked",
                    "--no-revision-reason",
                    "--no-revision-undo",
                    "--revision-large-change-threshold",
                    "0.2",
                    "--no-adaptive-realtime",
                    "--no-session-search",
                    "--no-session-qa",
                    "--no-export-markdown",
                    "--no-export-html",
                    "--evaluation-manifest",
                    str(Path(temp_dir) / "manifest.json"),
                    "--evaluation-output-dir",
                    str(Path(temp_dir) / "reports"),
                    "--evaluation-compare-baseline",
                    str(Path(temp_dir) / "baseline.json"),
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertFalse(config.enable_segment_versioning)
        self.assertFalse(config.subtitle_show_stability)
        self.assertFalse(config.revision_respect_locked_segments)
        self.assertFalse(config.revision_reason_enabled)
        self.assertFalse(config.revision_undo_enabled)
        self.assertEqual(config.revision_large_change_threshold, 0.2)
        self.assertFalse(config.adaptive_realtime_enabled)
        self.assertFalse(config.session_search_enabled)
        self.assertFalse(config.session_qa_enabled)
        self.assertFalse(config.export_markdown_enabled)
        self.assertFalse(config.export_html_enabled)
        self.assertEqual(config.evaluation_manifest_path.name, "manifest.json")
        self.assertEqual(config.evaluation_output_dir.name, "reports")
        self.assertEqual(config.evaluation_compare_baseline.name, "baseline.json")

    def test_tts_provider_voice_speed_model_and_output_device_are_configurable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--presentation-mode",
                    "subtitle_voice",
                    "--tts-provider",
                    "edge-tts",
                    "--tts-model",
                    "edge-default",
                    "--voice",
                    "zh-CN-XiaoxiaoNeural",
                    "--tts-speed",
                    "1.25",
                    "--output-device",
                    "7",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {"OPENAI_API_KEY": "test-key"},
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.tts_provider, "edge-tts")
        self.assertEqual(config.tts_model, "edge-default")
        self.assertEqual(config.tts_voice, "zh-CN-XiaoxiaoNeural")
        self.assertEqual(config.tts_speed, 1.25)
        self.assertEqual(config.output_device_index, 7)

    def test_tts_options_can_be_loaded_from_environment(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--presentation-mode",
                    "subtitle_voice",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch("src.siminterp.config.load_environment"), patch.dict(
                "os.environ",
                {
                    "OPENAI_API_KEY": "test-key",
                    "TTS_PROVIDER": "edge-tts",
                    "TTS_VOICE": "zh-CN-YunxiNeural",
                    "TTS_SPEED": "0.9",
                },
                clear=True,
            ):
                config = build_config(args)

        self.assertEqual(config.tts_provider, "edge-tts")
        self.assertEqual(config.tts_voice, "zh-CN-YunxiNeural")
        self.assertEqual(config.tts_speed, 0.9)


if __name__ == "__main__":
    unittest.main()
