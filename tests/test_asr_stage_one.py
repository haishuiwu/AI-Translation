from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.siminterp.cli import parse_args
from src.siminterp.config import build_config
from src.siminterp.transcription.engines import FasterWhisperTranscriber


class FakeWhisperModel:
    def __init__(self) -> None:
        self.kwargs = {}

    def transcribe(self, audio_path: str, **kwargs):
        self.audio_path = audio_path
        self.kwargs = kwargs
        return [SimpleNamespace(text=" hello"), SimpleNamespace(text=" world")], None


class ASRStageOneTests(unittest.TestCase):
    def test_cli_and_config_accept_whisper_decoding_options(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--whisper-model",
                    "small",
                    "--whisper-beam-size",
                    "7",
                    "--whisper-best-of",
                    "3",
                    "--whisper-temperature",
                    "0.2",
                    "--whisper-initial-prompt",
                    "Technical talk about Kubernetes.",
                    "--whisper-prompt-max-chars",
                    "120",
                    "--audio-capture-mode",
                    "vad",
                    "--vad-engine",
                    "energy",
                    "--vad-aggressiveness",
                    "3",
                    "--vad-pre-roll-ms",
                    "250",
                    "--vad-end-silence-ms",
                    "650",
                    "--min-segment-seconds",
                    "0.4",
                    "--max-segment-seconds",
                    "9",
                    "--no-whisper-condition-on-previous-text",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}, clear=True):
                config = build_config(args)

        self.assertEqual(config.whisper_model, "small")
        self.assertEqual(config.whisper_beam_size, 7)
        self.assertEqual(config.whisper_best_of, 3)
        self.assertEqual(config.whisper_temperature, 0.2)
        self.assertEqual(config.whisper_initial_prompt, "Technical talk about Kubernetes.")
        self.assertEqual(config.whisper_prompt_max_chars, 120)
        self.assertFalse(config.whisper_condition_on_previous_text)
        self.assertEqual(config.input_language, "en")
        self.assertEqual(config.audio_capture_mode, "vad")
        self.assertTrue(config.vad_enabled)
        self.assertEqual(config.vad_engine, "energy")
        self.assertEqual(config.vad_aggressiveness, 3)
        self.assertEqual(config.vad_pre_roll_ms, 250)
        self.assertEqual(config.vad_end_silence_ms, 650)
        self.assertEqual(config.min_segment_seconds, 0.4)
        self.assertEqual(config.max_segment_seconds, 9.0)

    def test_faster_whisper_transcriber_passes_decoding_options(self) -> None:
        fake_model = FakeWhisperModel()
        transcriber = FasterWhisperTranscriber.__new__(FasterWhisperTranscriber)
        transcriber.model = fake_model
        transcriber.beam_size = 7
        transcriber.best_of = 3
        transcriber.temperature = 0.2
        transcriber.condition_on_previous_text = False
        transcriber.initial_prompt = "Docker, Kubernetes, React."

        text = transcriber.transcribe_file(Path("sample.wav"), "en")

        self.assertEqual(text, " hello world")
        self.assertEqual(fake_model.audio_path, "sample.wav")
        self.assertEqual(fake_model.kwargs["language"], "en")
        self.assertEqual(fake_model.kwargs["beam_size"], 7)
        self.assertEqual(fake_model.kwargs["best_of"], 3)
        self.assertEqual(fake_model.kwargs["temperature"], 0.2)
        self.assertFalse(fake_model.kwargs["condition_on_previous_text"])
        self.assertEqual(fake_model.kwargs["initial_prompt"], "Docker, Kubernetes, React.")
        self.assertTrue(fake_model.kwargs["vad_filter"])

    def test_faster_whisper_transcriber_uses_none_for_auto_language(self) -> None:
        fake_model = FakeWhisperModel()
        transcriber = FasterWhisperTranscriber.__new__(FasterWhisperTranscriber)
        transcriber.model = fake_model
        transcriber.beam_size = 5
        transcriber.best_of = 5
        transcriber.temperature = 0.0
        transcriber.condition_on_previous_text = True
        transcriber.initial_prompt = ""
        transcriber.internal_vad = False

        transcriber.transcribe_file(Path("sample.wav"), "auto")

        self.assertIsNone(fake_model.kwargs["language"])
        self.assertFalse(fake_model.kwargs["vad_filter"])


if __name__ == "__main__":
    unittest.main()
