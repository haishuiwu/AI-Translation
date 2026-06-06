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


if __name__ == "__main__":
    unittest.main()
