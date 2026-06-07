from __future__ import annotations

import unittest

from src.siminterp.audio.devices import (
    assess_crosstalk_risk,
    classify_input_source,
    classify_output_target,
    output_target_label,
    should_prompt_for_crosstalk,
    source_type_label,
)
from src.siminterp.audio.frontend import AudioFrontendState
from src.siminterp.audio.metrics import (
    audio_level_percent,
    build_audio_metrics,
    classify_audio,
    pcm16_clipping_ratio,
    pcm16_peak,
    pcm16_rms,
    recommendation_for_quality,
    rms_to_dbfs,
)


def pcm_frame(amplitude: int, samples: int = 480) -> bytes:
    sample = int(amplitude).to_bytes(2, "little", signed=True)
    return sample * samples


class AudioMetricsTests(unittest.TestCase):
    def test_pcm16_rms_and_dbfs_for_silence(self) -> None:
        rms = pcm16_rms(pcm_frame(0))

        self.assertEqual(rms, 0.0)
        self.assertEqual(rms_to_dbfs(rms), -90.0)
        self.assertEqual(classify_audio(rms, -90.0, False), "volume too low")

    def test_build_audio_metrics_classifies_speech(self) -> None:
        metrics = build_audio_metrics(
            pcm_frame(4000),
            is_speech=True,
            segment_ms=900,
            frame_ms=30,
        )

        self.assertGreater(metrics.rms, 0)
        self.assertTrue(metrics.is_speech)
        self.assertEqual(metrics.segment_ms, 900)
        self.assertIn(metrics.hint, {"ok", "volume high"})
        self.assertGreater(metrics.level_percent, 0)
        self.assertEqual(metrics.vad_state, "speech")

    def test_audio_metrics_detects_clipping_and_recommends_lower_volume(self) -> None:
        frame = pcm_frame(32767)
        metrics = build_audio_metrics(
            frame,
            is_speech=True,
            segment_ms=30,
            frame_ms=30,
            source_type="microphone",
        )

        self.assertEqual(pcm16_peak(frame), 32767)
        self.assertGreater(pcm16_clipping_ratio(frame), 0.9)
        self.assertEqual(metrics.quality, "clipping")
        self.assertIn("降低音量", metrics.recommendation)

    def test_audio_metrics_reports_noise_and_device_context(self) -> None:
        metrics = build_audio_metrics(
            pcm_frame(800),
            is_speech=False,
            segment_ms=0,
            frame_ms=30,
            noise_dbfs=-34.0,
            sample_rate=16000,
            channels=1,
            device_name="VB-Audio Cable",
            source_type="virtual",
        )

        self.assertEqual(metrics.quality, "noisy")
        self.assertEqual(metrics.noise_dbfs, -34.0)
        self.assertEqual(metrics.sample_rate, 16000)
        self.assertEqual(metrics.channels, 1)
        self.assertEqual(metrics.device_name, "VB-Audio Cable")
        self.assertEqual(metrics.source_type, "virtual")

    def test_audio_level_percent_maps_recommended_range(self) -> None:
        self.assertEqual(audio_level_percent(-80), 0.0)
        self.assertEqual(audio_level_percent(-6), 100.0)
        self.assertGreater(audio_level_percent(-30), 0.0)
        self.assertLess(audio_level_percent(-30), 100.0)

    def test_input_source_classification(self) -> None:
        self.assertEqual(classify_input_source("Microsoft Microphone Array"), "microphone")
        self.assertEqual(classify_input_source("麦克风阵列 (Realtek Audio)"), "microphone")
        self.assertEqual(classify_input_source("Stereo Mix"), "system")
        self.assertEqual(classify_input_source("立体声混音 (Realtek Audio)"), "system")
        self.assertEqual(classify_input_source("电脑扬声器 (Realtek HD Audio output)"), "system")
        self.assertEqual(classify_input_source("WASAPI Loopback Speakers"), "loopback")
        self.assertEqual(classify_input_source("VB-Audio Virtual Cable"), "virtual")
        self.assertEqual(classify_input_source("虚拟声卡输入"), "virtual")
        self.assertEqual(classify_output_target(None, is_default=True), "speaker")
        self.assertEqual(classify_output_target("Speakers (Realtek Audio)"), "speaker")
        self.assertEqual(classify_output_target("USB Headphones"), "headphones")
        self.assertEqual(classify_output_target("Bluetooth Headset"), "headphones")
        self.assertEqual(classify_output_target("VB-Audio Virtual Cable"), "virtual")
        self.assertEqual(source_type_label("loopback"), "系统回放")
        self.assertEqual(source_type_label("virtual"), "虚拟声卡")
        self.assertEqual(output_target_label("headphones"), "耳机")
        self.assertIn("等待稳定输入", recommendation_for_quality("waiting"))

    def test_recommendation_mentions_better_source_for_computer_audio(self) -> None:
        recommendation = recommendation_for_quality("waiting", "microphone")

        self.assertIn("系统混音", recommendation)
        self.assertIn("虚拟声卡", recommendation)

    def test_crosstalk_risk_requires_confirmation_for_microphone_and_speaker(self) -> None:
        risk = assess_crosstalk_risk(
            input_source_type="microphone",
            output_target_type="speaker",
            presentation_mode="subtitle_voice",
        )

        self.assertEqual(risk.level, "high")
        self.assertTrue(risk.requires_confirmation)
        self.assertIn("再次收入", risk.message)

    def test_crosstalk_risk_does_not_prompt_for_subtitle_only_or_virtual_input(self) -> None:
        subtitle_only = assess_crosstalk_risk(
            input_source_type="microphone",
            output_target_type="speaker",
            presentation_mode="subtitle_only",
        )
        virtual_input = assess_crosstalk_risk(
            input_source_type="virtual",
            output_target_type="speaker",
            presentation_mode="subtitle_voice",
        )
        loopback_input = assess_crosstalk_risk(
            input_source_type="loopback",
            output_target_type="speaker",
            presentation_mode="subtitle_voice",
        )

        self.assertEqual(subtitle_only.level, "none")
        self.assertFalse(subtitle_only.requires_confirmation)
        self.assertEqual(virtual_input.level, "low")
        self.assertFalse(virtual_input.requires_confirmation)
        self.assertEqual(loopback_input.level, "low")
        self.assertFalse(loopback_input.requires_confirmation)

    def test_crosstalk_prompt_policy_only_prompts_high_risk_when_required(self) -> None:
        high_risk = assess_crosstalk_risk(
            input_source_type="microphone",
            output_target_type="speaker",
            presentation_mode="subtitle_voice",
        )
        low_risk = assess_crosstalk_risk(
            input_source_type="system",
            output_target_type="speaker",
            presentation_mode="subtitle_voice",
        )
        unknown_risk = assess_crosstalk_risk(
            input_source_type="unknown",
            output_target_type="speaker",
            presentation_mode="voice_only",
        )

        self.assertTrue(should_prompt_for_crosstalk(high_risk))
        self.assertFalse(should_prompt_for_crosstalk(high_risk, confirmation_required=False))
        self.assertFalse(should_prompt_for_crosstalk(low_risk))
        self.assertEqual(unknown_risk.level, "medium")
        self.assertFalse(should_prompt_for_crosstalk(unknown_risk))

    def test_frontend_state_classifies_continuous_low_volume(self) -> None:
        state = AudioFrontendState(window_seconds=3)
        metrics = None
        for index in range(12):
            metrics = state.update(
                build_audio_metrics(pcm_frame(120), is_speech=True, segment_ms=30, frame_ms=30),
                now=float(index) * 0.03,
            )

        assert metrics is not None
        self.assertEqual(metrics.quality, "low")
        self.assertIn("提高", metrics.recommendation)

    def test_frontend_state_classifies_continuous_clipping(self) -> None:
        state = AudioFrontendState(window_seconds=3)
        metrics = None
        for index in range(12):
            metrics = state.update(
                build_audio_metrics(pcm_frame(32767), is_speech=True, segment_ms=30, frame_ms=30),
                now=float(index) * 0.03,
            )

        assert metrics is not None
        self.assertEqual(metrics.quality, "clipping")
        self.assertGreater(metrics.clipping_ratio, 0.9)

    def test_frontend_state_classifies_silent_input(self) -> None:
        state = AudioFrontendState(window_seconds=3)
        metrics = None
        for index in range(12):
            metrics = state.update(
                build_audio_metrics(pcm_frame(0), is_speech=False, segment_ms=0, frame_ms=30),
                now=float(index) * 0.03,
            )

        assert metrics is not None
        self.assertEqual(metrics.quality, "silent")

    def test_frontend_state_classifies_noisy_input(self) -> None:
        state = AudioFrontendState(window_seconds=3)
        metrics = None
        for index in range(12):
            metrics = state.update(
                build_audio_metrics(
                    pcm_frame(900),
                    is_speech=False,
                    segment_ms=0,
                    frame_ms=30,
                    noise_dbfs=-32.0,
                ),
                now=float(index) * 0.03,
            )

        assert metrics is not None
        self.assertEqual(metrics.quality, "noisy")

    def test_frontend_state_classifies_unstable_speech_level(self) -> None:
        state = AudioFrontendState(window_seconds=3)
        metrics = None
        amplitudes = [120, 12000] * 6
        for index, amplitude in enumerate(amplitudes):
            metrics = state.update(
                build_audio_metrics(pcm_frame(amplitude), is_speech=True, segment_ms=30, frame_ms=30),
                now=float(index) * 0.03,
            )

        assert metrics is not None
        self.assertEqual(metrics.quality, "unstable")
        self.assertIn("波动", metrics.recommendation)


if __name__ == "__main__":
    unittest.main()
