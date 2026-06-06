from __future__ import annotations

import unittest
from types import SimpleNamespace

from src.siminterp.demo import apply_realtime_demo_settings
from src.siminterp.openai_models import TRANSLATION_MODELS


class DemoModeTests(unittest.TestCase):
    def test_realtime_demo_settings_require_live_capture_path(self) -> None:
        config = SimpleNamespace(
            demo_mode=False,
            scenario_preset="general",
            asr_provider="local_faster_whisper",
            openai_model="gpt-4o",
            input_language="en",
            translation_language="zh",
            audio_capture_mode="legacy",
            vad_enabled=False,
            vad_pre_roll_ms=300,
            vad_end_silence_ms=700,
            min_segment_seconds=0.5,
            max_segment_seconds=10.0,
            streaming_asr_enabled=False,
            whisper_internal_vad=True,
            asr_quality_preset="balanced",
            correction_enabled=False,
            asr_correction_enabled=False,
            topic="",
            whisper_initial_prompt="",
        )

        settings = apply_realtime_demo_settings(config)

        self.assertTrue(config.demo_mode)
        self.assertEqual(settings.audio_capture_mode, "vad")
        self.assertEqual(config.audio_capture_mode, "vad")
        self.assertTrue(config.vad_enabled)
        self.assertTrue(config.streaming_asr_enabled)
        self.assertFalse(config.whisper_internal_vad)
        self.assertEqual(config.asr_provider, "dashscope_realtime")
        self.assertEqual(config.openai_model, "qwen-plus")
        self.assertIn("Docker Compose", config.topic)
        self.assertIn("Kubernetes", config.whisper_initial_prompt)

    def test_qwen_plus_is_available_for_demo_gui_selection(self) -> None:
        self.assertIn("qwen-plus", TRANSLATION_MODELS)


if __name__ == "__main__":
    unittest.main()
