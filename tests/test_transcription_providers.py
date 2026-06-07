from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.siminterp.events import (
    ASRStreamEvent,
    STABILITY_STABILIZING,
    STABILITY_UNSTABLE,
    STATUS_FINAL,
    STATUS_PARTIAL,
)
from src.siminterp.cli import parse_args
from src.siminterp.config import build_config
from src.siminterp.transcription.providers import (
    ASREvent,
    CloudOpenAITranscriber,
    DashScopeRealtimeTranscriber,
    StreamingCallbacks,
    create_transcriber_from_config,
)


class FakeTranscriptions:
    def __init__(self) -> None:
        self.kwargs = {}

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(text="hello from cloud")


class FakeAudio:
    def __init__(self) -> None:
        self.transcriptions = FakeTranscriptions()


class FakeClient:
    def __init__(self) -> None:
        self.audio = FakeAudio()


class TranscriptionProviderTests(unittest.TestCase):
    def test_provider_asr_event_uses_canonical_stream_event(self) -> None:
        self.assertIs(ASREvent, ASRStreamEvent)

    def test_config_accepts_cloud_asr_settings_without_reusing_translation_key(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--asr-provider",
                    "cloud_openai",
                    "--cloud-asr-base-url",
                    "https://asr.example/v1",
                    "--cloud-asr-model",
                    "cloud-whisper",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch.dict("os.environ", {"OPENAI_API_KEY": "translation-key"}, clear=True):
                config = build_config(args)

        self.assertEqual(config.asr_provider, "cloud_openai")
        self.assertIsNone(config.cloud_asr_api_key)
        self.assertEqual(config.cloud_asr_base_url, "https://asr.example/v1")
        self.assertEqual(config.cloud_asr_model, "cloud-whisper")

    def test_cloud_provider_requires_separate_key(self) -> None:
        config = SimpleNamespace(
            asr_provider="cloud_openai",
            cloud_asr_api_key=None,
            cloud_asr_base_url=None,
            cloud_asr_model="whisper-1",
            whisper_initial_prompt="",
        )

        with self.assertRaisesRegex(ValueError, "CLOUD_ASR_API_KEY"):
            create_transcriber_from_config(config)  # type: ignore[arg-type]

    def test_cloud_transcriber_calls_audio_transcriptions_api(self) -> None:
        fake_client = FakeClient()
        transcriber = CloudOpenAITranscriber(
            api_key="cloud-key",
            base_url="https://asr.example/v1",
            model="cloud-whisper",
            initial_prompt="Docker, Kubernetes",
            client=fake_client,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            audio_path = Path(temp_dir) / "sample.wav"
            audio_path.write_bytes(b"fake wav data")
            text = transcriber.transcribe_file(audio_path, "en")

        self.assertEqual(text, "hello from cloud")
        kwargs = fake_client.audio.transcriptions.kwargs
        self.assertEqual(kwargs["model"], "cloud-whisper")
        self.assertEqual(kwargs["language"], "en")
        self.assertEqual(kwargs["prompt"], "Docker, Kubernetes")

    def test_cloud_transcriber_omits_language_for_auto_detect(self) -> None:
        fake_client = FakeClient()
        transcriber = CloudOpenAITranscriber(
            api_key="cloud-key",
            base_url="https://asr.example/v1",
            model="cloud-whisper",
            client=fake_client,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            audio_path = Path(temp_dir) / "sample.wav"
            audio_path.write_bytes(b"fake wav data")
            transcriber.transcribe_file(audio_path, "auto")

        kwargs = fake_client.audio.transcriptions.kwargs
        self.assertNotIn("language", kwargs)

    def test_config_accepts_dashscope_realtime_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            args = parse_args(
                [
                    "--gui",
                    "--asr-provider",
                    "dashscope_realtime",
                    "--dashscope-asr-api-key",
                    "dashscope-key",
                    "--dashscope-asr-model",
                    "qwen3-asr-flash-realtime",
                    "--dashscope-asr-base-url",
                    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
                    "--log-file",
                    str(Path(temp_dir) / "log.txt"),
                ]
            )

            with patch.dict("os.environ", {"OPENAI_API_KEY": "translation-key"}, clear=True):
                config = build_config(args)

        self.assertEqual(config.asr_provider, "dashscope_realtime")
        self.assertEqual(config.dashscope_asr_api_key, "dashscope-key")
        self.assertEqual(config.dashscope_asr_model, "qwen3-asr-flash-realtime")
        self.assertEqual(config.dashscope_asr_base_url, "wss://dashscope.aliyuncs.com/api-ws/v1/realtime")
        self.assertEqual(config.audio_capture_mode, "vad")
        self.assertTrue(config.vad_enabled)
        self.assertTrue(config.streaming_asr_enabled)
        self.assertFalse(config.whisper_internal_vad)

    def test_dashscope_provider_requires_key(self) -> None:
        config = SimpleNamespace(
            asr_provider="dashscope_realtime",
            dashscope_asr_api_key=None,
            dashscope_asr_base_url="wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
            dashscope_asr_model="qwen3-asr-flash-realtime",
            input_language="en",
            vad_end_silence_ms=900,
        )

        with self.assertRaisesRegex(ValueError, "DASHSCOPE_ASR_API_KEY"):
            create_transcriber_from_config(config)  # type: ignore[arg-type]

    def test_dashscope_transcriber_builds_model_uri(self) -> None:
        transcriber = DashScopeRealtimeTranscriber(
            api_key="dashscope-key",
            base_url="wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
            model="qwen3-asr-flash-realtime",
            max_reconnect_attempts=5,
        )

        self.assertEqual(
            transcriber._build_uri(),
            "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime",
        )
        self.assertEqual(transcriber.max_reconnect_attempts, 5)

    def test_dashscope_transcriber_uses_empty_language_for_auto_detect(self) -> None:
        transcriber = DashScopeRealtimeTranscriber(
            api_key="dashscope-key",
            base_url="wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
            model="qwen3-asr-flash-realtime",
            language="auto",
        )

        self.assertEqual(transcriber.language, "")

    def test_dashscope_emits_canonical_asr_events_with_provider_metadata(self) -> None:
        transcriber = DashScopeRealtimeTranscriber(
            api_key="dashscope-key",
            base_url="wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
            model="qwen3-asr-flash-realtime",
            language="en",
        )
        partial_events: list[ASRStreamEvent] = []
        final_events: list[ASRStreamEvent] = []
        transcriber._callbacks = StreamingCallbacks(
            on_partial=partial_events.append,
            on_final=final_events.append,
            on_error=lambda _error: None,
        )

        transcriber._emit_transcript(
            text="hello wor",
            status=STATUS_PARTIAL,
            segment_id="provider_seg_1",
            received_at=1.0,
        )
        transcriber._emit_transcript(
            text="hello world",
            status=STATUS_FINAL,
            segment_id="provider_seg_1",
            received_at=1.0,
        )

        self.assertEqual(partial_events[0].provider, "dashscope_realtime")
        self.assertEqual(partial_events[0].language, "en")
        self.assertEqual(partial_events[0].stability, STABILITY_UNSTABLE)
        self.assertEqual(final_events[0].status, STATUS_FINAL)
        self.assertEqual(final_events[0].stability, STABILITY_STABILIZING)

    def test_missing_cloud_provider_can_fallback_to_local_when_enabled(self) -> None:
        fallback = SimpleNamespace()
        config = SimpleNamespace(
            asr_provider="cloud_openai",
            cloud_asr_api_key=None,
            cloud_asr_base_url=None,
            cloud_asr_model="whisper-1",
            whisper_initial_prompt="",
            asr_fallback_enabled=True,
            audio_capture_mode="vad",
            vad_enabled=True,
            streaming_asr_enabled=True,
        )

        with patch(
            "src.siminterp.transcription.providers._create_local_transcriber",
            return_value=fallback,
        ):
            transcriber = create_transcriber_from_config(config)  # type: ignore[arg-type]

        self.assertIs(transcriber, fallback)
        self.assertEqual(config.asr_provider, "local_faster_whisper")


if __name__ == "__main__":
    unittest.main()
