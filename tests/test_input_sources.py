from __future__ import annotations

import unittest
from types import SimpleNamespace

from src.siminterp.audio.loopback import (
    LOOPBACK_DEVICE_INDEX,
    LOOPBACK_SOURCE_NAME,
    detect_loopback_availability,
    float_frames_to_pcm16,
    loopback_input_source,
)
from src.siminterp.audio.stream_capture import VADStreamCapture
from src.siminterp.input_sources import (
    build_input_source,
    classify_input_source,
    input_sources_from_devices,
)


class InputSourceTests(unittest.TestCase):
    def test_classifies_common_input_source_names(self) -> None:
        self.assertEqual(classify_input_source("Microsoft Microphone Array"), "microphone")
        self.assertEqual(classify_input_source("VB-Audio Virtual Cable"), "virtual")
        self.assertEqual(classify_input_source("Stereo Mix (Realtek Audio)"), "system")
        self.assertEqual(classify_input_source("WASAPI Loopback Speakers"), "loopback")
        self.assertEqual(classify_input_source("系统播放音频"), "loopback")
        self.assertEqual(classify_input_source("Mystery Device"), "unknown")

    def test_build_input_source_adds_recommendation_and_risk(self) -> None:
        source = build_input_source(index=3, name="VB-Audio Virtual Cable", channels=2, default_sample_rate=48000)

        self.assertEqual(source.index, 3)
        self.assertEqual(source.source_type, "virtual")
        self.assertTrue(source.recommended)
        self.assertEqual(source.risk_level, "low")
        self.assertIn("电脑音频", source.recommendation)
        self.assertEqual(source.channels, 2)
        self.assertEqual(source.default_sample_rate, 48000)

    def test_unknown_source_is_not_recommended(self) -> None:
        source = build_input_source(index=9, name="Mystery Device")

        self.assertEqual(source.source_type, "unknown")
        self.assertFalse(source.recommended)
        self.assertEqual(source.risk_level, "unknown")

    def test_input_sources_from_existing_devices(self) -> None:
        devices = [
            SimpleNamespace(index=1, name="麦克风阵列", channels=1, default_sample_rate=16000),
            SimpleNamespace(index=2, name="系统播放音频", channels=2, default_sample_rate=48000),
        ]

        sources = input_sources_from_devices(devices)

        self.assertEqual([source.source_type for source in sources], ["microphone", "loopback"])
        self.assertTrue(sources[1].recommended)

    def test_empty_device_list_returns_empty_sources(self) -> None:
        self.assertEqual(input_sources_from_devices([]), [])

    def test_loopback_detection_is_unavailable_off_windows(self) -> None:
        availability = detect_loopback_availability(platform="linux", soundcard_available=True)

        self.assertFalse(availability.available)
        self.assertIn("Windows", availability.reason)

    def test_loopback_detection_uses_optional_backend_on_windows(self) -> None:
        availability = detect_loopback_availability(platform="win32", soundcard_available=True)

        self.assertTrue(availability.available)
        self.assertEqual(availability.backend, "soundcard")
        self.assertEqual(availability.pcm_format.sample_rate, 16000)
        self.assertEqual(availability.pcm_format.channels, 1)

    def test_loopback_source_reflects_availability(self) -> None:
        availability = detect_loopback_availability(platform="win32", soundcard_available=True)

        source = loopback_input_source(availability)

        self.assertEqual(source.index, LOOPBACK_DEVICE_INDEX)
        self.assertEqual(source.name, LOOPBACK_SOURCE_NAME)
        self.assertEqual(source.source_type, "loopback")
        self.assertTrue(source.recommended)
        self.assertEqual(source.default_sample_rate, 16000)

    def test_float_frames_to_pcm16_mixes_to_mono(self) -> None:
        pcm = float_frames_to_pcm16([[1.0, 1.0], [-1.0, -1.0], [0.5, -0.5]])

        samples = [
            int.from_bytes(pcm[index : index + 2], "little", signed=True)
            for index in range(0, len(pcm), 2)
        ]
        self.assertEqual(len(samples), 3)
        self.assertGreater(samples[0], 32000)
        self.assertLess(samples[1], -32000)
        self.assertEqual(samples[2], 0)

    def test_vad_stream_capture_uses_loopback_mode(self) -> None:
        config = SimpleNamespace(input_source_mode="loopback", input_device_index=None)
        capture = VADStreamCapture(config=config, logger=SimpleNamespace(), on_segment=lambda _path: None)

        self.assertTrue(capture._use_loopback_input())

    def test_loopback_frame_reuses_vad_metrics_path(self) -> None:
        class FakeLogger:
            def __init__(self) -> None:
                self.metrics = []

            def log_audio_metrics(self, metrics) -> None:
                self.metrics.append(metrics)

            def log_exception(self, error) -> None:
                raise error

        class FakeDetector:
            def is_speech(self, _frame: bytes) -> bool:
                return False

        class FakeSegmenter:
            current_segment_ms = 0

            def process_frame(self, _frame: bytes, *, speech: bool):
                return []

            def reset(self) -> None:
                pass

        logger = FakeLogger()
        config = SimpleNamespace(input_source_mode="loopback", input_device_index=LOOPBACK_DEVICE_INDEX)
        capture = VADStreamCapture(config=config, logger=logger, on_segment=lambda _path: None)
        capture._source_type = "loopback"
        capture._device_name = LOOPBACK_SOURCE_NAME
        capture._segmenter = FakeSegmenter()
        capture._last_metrics_at = -999.0

        capture._process_capture_frame(b"\x00\x00" * 480, FakeDetector())

        self.assertEqual(logger.metrics[-1].source_type, "loopback")
        self.assertEqual(logger.metrics[-1].device_name, LOOPBACK_SOURCE_NAME)


if __name__ == "__main__":
    unittest.main()
