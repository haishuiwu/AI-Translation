from __future__ import annotations

import unittest

from src.siminterp.audio.metrics import build_audio_metrics, classify_audio, pcm16_rms, rms_to_dbfs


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


if __name__ == "__main__":
    unittest.main()
