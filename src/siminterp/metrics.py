from __future__ import annotations

from dataclasses import dataclass

from .audio.metrics import PipelineMetrics


@dataclass(frozen=True, slots=True)
class CompetitionMetricsSnapshot:
    first_partial_ms: float | None = None
    latest_final_ms: float | None = None
    latest_translation_ms: float | None = None
    average_total_ms: float | None = None
    stable_segment_count: int = 0
    correction_count: int = 0
    terminology_hit_count: int = 0
    exported_segment_count: int = 0
    asr_status: str = ""
    translation_status: str = ""
    mic_status: str = ""
    tts_status: str = ""
    tts_queue: int = 0


class CompetitionMetricsState:
    """Aggregate session-level metrics for the competition showcase panel."""

    def __init__(self) -> None:
        self._first_partial_ms: float | None = None
        self._latest_final_ms: float | None = None
        self._latest_translation_ms: float | None = None
        self._total_ms_sum = 0.0
        self._total_ms_count = 0
        self._stable_segment_count = 0
        self._correction_count = 0
        self._terminology_hit_count = 0
        self._exported_segment_count = 0
        self._asr_status = ""
        self._translation_status = ""
        self._mic_status = ""
        self._tts_status = ""
        self._tts_queue = 0

    def observe_pipeline(self, metrics: PipelineMetrics) -> CompetitionMetricsSnapshot:
        if metrics.stage == "partial_translation" and metrics.total_ms is not None:
            if self._first_partial_ms is None:
                self._first_partial_ms = metrics.total_ms

        if metrics.stage == "translation":
            self._stable_segment_count += 1
            if metrics.total_ms is not None:
                self._latest_final_ms = metrics.total_ms
                self._total_ms_sum += metrics.total_ms
                self._total_ms_count += 1

        if metrics.translation_ms is not None:
            self._latest_translation_ms = metrics.translation_ms

        if metrics.asr_status:
            self._asr_status = metrics.asr_status
        if metrics.translation_status:
            self._translation_status = metrics.translation_status
        if metrics.mic_status:
            self._mic_status = metrics.mic_status
        if metrics.tts_status:
            self._tts_status = metrics.tts_status
            self._tts_queue = metrics.tts_queue
        elif metrics.tts_queue:
            self._tts_queue = metrics.tts_queue

        return self.snapshot()

    def record_revision(self, count: int = 1) -> CompetitionMetricsSnapshot:
        self._correction_count += max(0, int(count))
        return self.snapshot()

    def record_terminology_hits(self, count: int) -> CompetitionMetricsSnapshot:
        self._terminology_hit_count += max(0, int(count))
        return self.snapshot()

    def set_exported_segment_count(self, count: int) -> CompetitionMetricsSnapshot:
        self._exported_segment_count = max(0, int(count))
        return self.snapshot()

    def reset(self) -> CompetitionMetricsSnapshot:
        self.__init__()
        return self.snapshot()

    def snapshot(self) -> CompetitionMetricsSnapshot:
        average_total = None
        if self._total_ms_count:
            average_total = self._total_ms_sum / self._total_ms_count
        return CompetitionMetricsSnapshot(
            first_partial_ms=self._first_partial_ms,
            latest_final_ms=self._latest_final_ms,
            latest_translation_ms=self._latest_translation_ms,
            average_total_ms=average_total,
            stable_segment_count=self._stable_segment_count,
            correction_count=self._correction_count,
            terminology_hit_count=self._terminology_hit_count,
            exported_segment_count=self._exported_segment_count,
            asr_status=self._asr_status,
            translation_status=self._translation_status,
            mic_status=self._mic_status,
            tts_status=self._tts_status,
            tts_queue=self._tts_queue,
        )
