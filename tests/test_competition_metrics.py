from __future__ import annotations

import unittest

from src.siminterp.audio.metrics import PipelineMetrics
from src.siminterp.metrics import CompetitionMetricsState


class CompetitionMetricsTests(unittest.TestCase):
    def test_metrics_state_tracks_latency_counts_and_health(self) -> None:
        state = CompetitionMetricsState()

        state.observe_pipeline(PipelineMetrics(stage="translation_partial", total_ms=420.0))
        state.observe_pipeline(
            PipelineMetrics(
                stage="translation",
                translation_ms=180.0,
                total_ms=1200.0,
                tts_ms=640.0,
                asr_status="ASR 正常",
                translation_status="翻译正常",
                mic_status="麦克风正常",
                tts_status="语音待命",
                tts_queue=1,
                tts_spoken_count=1,
                tts_dropped_count=2,
                tts_failed_count=0,
                tts_current_text="正在播报的译文",
                realtime_strategy="degraded",
                partial_dropped_count=3,
                partial_translation_interval_ms=1250,
                partial_asr_interval_ms=1000,
            )
        )
        state.observe_pipeline(PipelineMetrics(stage="tts_spoken", tts_spoken_count=2))
        state.observe_pipeline(PipelineMetrics(stage="translation", translation_ms=200.0, total_ms=800.0))
        state.record_revision()
        state.record_terminology_hits(3)
        state.set_exported_segment_count(2)

        snapshot = state.snapshot()

        self.assertEqual(snapshot.first_partial_ms, 420.0)
        self.assertEqual(snapshot.latest_final_ms, 800.0)
        self.assertEqual(snapshot.latest_translation_ms, 200.0)
        self.assertEqual(snapshot.latest_tts_ms, 640.0)
        self.assertEqual(snapshot.average_total_ms, 1000.0)
        self.assertEqual(snapshot.stable_segment_count, 2)
        self.assertEqual(snapshot.correction_count, 1)
        self.assertEqual(snapshot.terminology_hit_count, 3)
        self.assertEqual(snapshot.exported_segment_count, 2)
        self.assertEqual(snapshot.asr_status, "ASR 正常")
        self.assertEqual(snapshot.tts_status, "语音待命")
        self.assertEqual(snapshot.tts_queue, 1)
        self.assertEqual(snapshot.tts_spoken_count, 2)
        self.assertEqual(snapshot.tts_dropped_count, 2)
        self.assertEqual(snapshot.tts_failed_count, 0)
        self.assertEqual(snapshot.tts_current_text, "")
        self.assertEqual(snapshot.realtime_strategy, "degraded")
        self.assertEqual(snapshot.partial_dropped_count, 3)
        self.assertEqual(snapshot.partial_translation_interval_ms, 1250)
        self.assertEqual(snapshot.partial_asr_interval_ms, 1000)


if __name__ == "__main__":
    unittest.main()
