from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.siminterp.asr_presets import preset_values
from src.siminterp.cli import parse_args
from src.siminterp.config import build_config


class ASRRealtimeConfigTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
