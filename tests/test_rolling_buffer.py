from __future__ import annotations

import wave
import unittest

from src.siminterp.audio.rolling_buffer import RollingAudioBuffer


class RollingAudioBufferTests(unittest.TestCase):
    def test_snapshot_keeps_recent_audio_only(self) -> None:
        buffer = RollingAudioBuffer(sample_rate=10, sample_width=2, channels=1, max_seconds=1)
        for sample in range(20):
            buffer.append(sample.to_bytes(2, "little", signed=True))

        snapshot = buffer.snapshot(0.5)

        self.assertEqual(len(snapshot), 10)
        values = [
            int.from_bytes(snapshot[index : index + 2], "little", signed=True)
            for index in range(0, len(snapshot), 2)
        ]
        self.assertEqual(values, [15, 16, 17, 18, 19])

    def test_write_snapshot_wav_outputs_readable_file(self) -> None:
        buffer = RollingAudioBuffer(sample_rate=10, sample_width=2, channels=1, max_seconds=1)
        for sample in range(10):
            buffer.append(sample.to_bytes(2, "little", signed=True))

        path = buffer.write_snapshot_wav(1.0, min_seconds=0.1)
        assert path is not None
        try:
            with wave.open(str(path), "rb") as handle:
                self.assertEqual(handle.getframerate(), 10)
                self.assertEqual(handle.getnchannels(), 1)
                self.assertEqual(handle.getsampwidth(), 2)
                self.assertGreater(handle.getnframes(), 0)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
