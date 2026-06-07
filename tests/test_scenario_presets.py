from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.siminterp.cli import parse_args
from src.siminterp.config import build_config
from src.siminterp.scenario_presets import scenario_values


class ScenarioPresetConfigTests(unittest.TestCase):
    def test_fast_preset_is_realtime_first(self) -> None:
        preset = scenario_values("fast")

        self.assertLessEqual(preset.partial_window_seconds, 1.5)
        self.assertLessEqual(preset.partial_update_interval_ms, 250)
        self.assertLessEqual(preset.vad_end_silence_ms, 350)
        self.assertLessEqual(preset.min_segment_seconds, 0.2)

    def test_technical_preset_fills_runtime_options(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--scenario-preset",
                    "technical",
                    "--audio-capture-mode",
                    "vad",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}, clear=True):
                config = build_config(args)

        preset = scenario_values("technical")
        self.assertEqual(config.scenario_preset, "technical")
        self.assertEqual(config.asr_quality_preset, preset.asr_quality_preset)
        self.assertEqual(config.vad_pre_roll_ms, preset.vad_pre_roll_ms)
        self.assertEqual(config.vad_end_silence_ms, preset.vad_end_silence_ms)
        self.assertEqual(config.min_segment_seconds, preset.min_segment_seconds)
        self.assertEqual(config.max_segment_seconds, preset.max_segment_seconds)
        self.assertEqual(config.partial_window_seconds, preset.partial_window_seconds)
        self.assertEqual(config.partial_update_interval_ms, preset.partial_update_interval_ms)
        self.assertEqual(config.asr_correction_window, preset.asr_correction_window)
        self.assertEqual(config.correction_window, preset.correction_window)
        self.assertEqual(config.chunk_history, preset.chunk_history)

    def test_explicit_values_override_scenario_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--scenario-preset",
                    "accurate",
                    "--audio-capture-mode",
                    "vad",
                    "--vad-pre-roll-ms",
                    "250",
                    "--vad-end-silence-ms",
                    "650",
                    "--partial-window-seconds",
                    "3",
                    "--partial-update-interval-ms",
                    "500",
                    "--asr-correction-window",
                    "1",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}, clear=True):
                config = build_config(args)

        self.assertEqual(config.scenario_preset, "accurate")
        self.assertEqual(config.vad_pre_roll_ms, 250)
        self.assertEqual(config.vad_end_silence_ms, 650)
        self.assertEqual(config.partial_window_seconds, 3.0)
        self.assertEqual(config.partial_update_interval_ms, 500)
        self.assertEqual(config.asr_correction_window, 1)


if __name__ == "__main__":
    unittest.main()
