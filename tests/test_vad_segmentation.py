from __future__ import annotations

import unittest

from src.siminterp.audio.vad import VADSegmenter, VoiceActivityDetector


def pcm_frame(amplitude: int, samples: int = 480) -> bytes:
    sample = int(amplitude).to_bytes(2, "little", signed=True)
    return sample * samples


class VADSegmentationTests(unittest.TestCase):
    def test_segmenter_keeps_pre_roll_and_ends_after_silence(self) -> None:
        detector = VoiceActivityDetector(engine="energy", aggressiveness=1)
        segmenter = VADSegmenter(
            detector=detector,
            frame_duration_ms=30,
            pre_roll_ms=60,
            end_silence_ms=60,
            min_segment_ms=30,
            max_segment_ms=1000,
        )

        frames = [
            pcm_frame(0),
            pcm_frame(0),
            pcm_frame(1200),
            pcm_frame(1200),
            pcm_frame(0),
            pcm_frame(0),
        ]

        emitted = []
        for frame in frames:
            emitted.extend(segmenter.process_frame(frame))

        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0].duration_ms, 180)
        self.assertFalse(emitted[0].forced)

    def test_segmenter_discards_short_noise(self) -> None:
        detector = VoiceActivityDetector(engine="energy", aggressiveness=1)
        segmenter = VADSegmenter(
            detector=detector,
            frame_duration_ms=30,
            pre_roll_ms=0,
            end_silence_ms=60,
            min_segment_ms=150,
            max_segment_ms=1000,
        )

        emitted = []
        for frame in [pcm_frame(1200), pcm_frame(0), pcm_frame(0)]:
            emitted.extend(segmenter.process_frame(frame))

        self.assertEqual(emitted, [])

    def test_segmenter_forces_long_segments_out(self) -> None:
        detector = VoiceActivityDetector(engine="energy", aggressiveness=1)
        segmenter = VADSegmenter(
            detector=detector,
            frame_duration_ms=30,
            pre_roll_ms=0,
            end_silence_ms=300,
            min_segment_ms=30,
            max_segment_ms=90,
        )

        emitted = []
        for frame in [pcm_frame(1200), pcm_frame(1200), pcm_frame(1200)]:
            emitted.extend(segmenter.process_frame(frame))

        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0].duration_ms, 90)
        self.assertTrue(emitted[0].forced)


if __name__ == "__main__":
    unittest.main()
