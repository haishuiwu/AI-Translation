from __future__ import annotations

import queue
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.siminterp.audio.metrics import PipelineMetrics
from src.siminterp.dictionary import TranslationTerminology
from src.siminterp.events import STATUS_FINAL, STATUS_PARTIAL
from src.siminterp.pipeline import AudioWorkItem, InterpretationPipeline, TranscriptItem, TTSWorkItem
from src.siminterp.transcription.providers import ASREvent


class DummyTranscriber:
    pass


class SourceTextTranscriber:
    def __init__(self, text: str) -> None:
        self.text = text

    def transcribe_file(self, path, language: str) -> str:
        return self.text


class QueueLogger:
    def __init__(self) -> None:
        self.queue_messages: list[str] = []
        self.panels: list[tuple[str, str, str]] = []
        self.revisions: list[dict[str, str]] = []
        self.translations: list[dict[str, str]] = []
        self.terminology_hits: list[dict[str, object]] = []
        self.pipeline_metrics: list[PipelineMetrics] = []

    def log_queue_status(self, message: str) -> None:
        self.queue_messages.append(message)

    def log_text(self, message: str) -> None:
        pass

    def save_transcript(self) -> None:
        pass

    def log_panel(self, message: str, title: str, style: str) -> None:
        self.panels.append((message, title, style))

    def log_revision(
        self,
        *,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str,
        **metadata: str,
    ) -> None:
        self.revisions.append(
            {
                "segment_id": segment_id,
                "source_text": source_text,
                "translated_text": translated_text,
                "status": status,
                **metadata,
            }
        )

    def log_translation(
        self,
        *,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str,
        version: int = 1,
    ) -> None:
        self.translations.append(
            {
                "segment_id": segment_id,
                "source_text": source_text,
                "translated_text": translated_text,
                "status": status,
                "version": version,
            }
        )

    def log_pipeline_metrics(self, metrics: PipelineMetrics) -> None:
        self.pipeline_metrics.append(metrics)

    def log_terminology_hits(
        self,
        *,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str,
        hits: list[dict[str, str]],
    ) -> None:
        self.terminology_hits.append(
            {
                "segment_id": segment_id,
                "source_text": source_text,
                "translated_text": translated_text,
                "status": status,
                "hits": hits,
            }
        )


class SourceDisplayLogger(QueueLogger):
    def __init__(self) -> None:
        super().__init__()
        self.sources: list[dict[str, object]] = []

    def log_source(
        self,
        *,
        segment_id: str,
        source_text: str,
        status: str = "partial",
        version: int = 1,
        stability: str = "",
    ) -> None:
        self.sources.append(
            {
                "segment_id": segment_id,
                "source_text": source_text,
                "status": status,
                "version": version,
                "stability": stability,
            }
        )


class ASRRevisionTranslator:
    def __init__(self) -> None:
        self.translation_calls: list[str] = []

    def request_source_revisions(self, *, segments, **kwargs) -> str:
        first = segments[0]
        return (
            '[{"segment_id":"%s","source_text":"Docker Compose","changed":true,'
            '"reason":"recognized product name"}]'
        ) % first.segment_id

    def translate(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks,
        topic: str,
        source_language: str = "",
    ) -> str:
        self.translation_calls.append(sentence)
        return f"译文:{sentence}"


class EchoTranslator:
    def translate(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks,
        topic: str,
        source_language: str = "",
    ) -> str:
        return f"译文:{sentence}"


class ContextRecordingTranslator(EchoTranslator):
    def __init__(self) -> None:
        self.context_calls: list[tuple[str, ...]] = []

    def translate(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks,
        topic: str,
        source_language: str = "",
    ) -> str:
        self.context_calls.append(tuple(previous_chunks))
        return super().translate(
            sentence=sentence,
            target_language=target_language,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
        )


class FinalPlanRecordingTranslator(EchoTranslator):
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def translate(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks,
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates=(),
    ) -> str:
        self.calls.append(
            {
                "sentence": sentence,
                "previous_chunks": tuple(previous_chunks),
                "translation_status": translation_status,
                "merge_candidates": tuple(merge_candidates),
            }
        )
        return super().translate(
            sentence=sentence,
            target_language=target_language,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
        )


class StreamingTranslator(EchoTranslator):
    def __init__(self, chunks: list[str]) -> None:
        self.chunks = chunks
        self.stream_calls: list[dict[str, object]] = []
        self.fallback_calls = 0

    def translate_stream(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks,
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates=(),
    ):
        self.stream_calls.append(
            {
                "sentence": sentence,
                "translation_status": translation_status,
                "merge_candidates": tuple(merge_candidates),
            }
        )
        yield from self.chunks

    def translate(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks,
        topic: str,
        source_language: str = "",
    ) -> str:
        self.fallback_calls += 1
        return super().translate(
            sentence=sentence,
            target_language=target_language,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
        )


class DummyTTSEngine:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.speeds: list[float] = []
        self.speed = 1.0
        self.stopped = False

    def speak(self, text: str, output_device_index) -> None:
        self.spoken.append(text)
        self.speeds.append(self.speed)

    def stop(self) -> None:
        self.stopped = True


class FailingTTSEngine(DummyTTSEngine):
    def speak(self, text: str, output_device_index) -> None:
        raise RuntimeError("tts failed")


class PipelineQueueTests(unittest.TestCase):
    def test_translation_queue_drops_stale_partial_but_keeps_final(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=2,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._enqueue_translation(
            TranscriptItem(text="final one", received_at=1.0, segment_id="seg_1", status="final")
        )
        pipeline._enqueue_translation(
            TranscriptItem(
                text="partial old is long enough to translate safely",
                received_at=2.0,
                segment_id="seg_2",
                status="partial",
            )
        )
        pipeline._enqueue_translation(
            TranscriptItem(text="final two", received_at=3.0, segment_id="seg_3", status="final")
        )

        assert pipeline.translation_queue is not None
        remaining = []
        while True:
            try:
                remaining.append(pipeline.translation_queue.get_nowait())
            except queue.Empty:
                break

        self.assertEqual([item.text for item in remaining], ["final one", "final two"])
        self.assertEqual(len(logger.queue_messages), 1)
        self.assertEqual(logger.pipeline_metrics[-1].translation_queue, 2)
        self.assertTrue(any(metrics.stage == "translation_partial_dropped" for metrics in logger.pipeline_metrics))

    def test_translation_queue_drops_new_partial_when_only_finals_are_pending(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=2,
            stop_join_timeout=0.2,
            incremental_translation_policy="balanced",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._enqueue_translation(
            TranscriptItem(text="final one", received_at=1.0, segment_id="seg_1", status="final")
        )
        pipeline._enqueue_translation(
            TranscriptItem(text="final two", received_at=2.0, segment_id="seg_2", status="final")
        )
        pipeline._enqueue_translation(
            TranscriptItem(
                text="partial late is long enough but should not chase old final work",
                received_at=3.0,
                segment_id="seg_3",
                status="partial",
            )
        )

        assert pipeline.translation_queue is not None
        remaining = []
        while True:
            try:
                remaining.append(pipeline.translation_queue.get_nowait())
            except queue.Empty:
                break

        self.assertEqual([item.text for item in remaining], ["final one", "final two"])
        self.assertIn("translation_queue_backlog", logger.queue_messages[-1])
        self.assertTrue(any(metrics.stage == "translation_partial_skipped" for metrics in logger.pipeline_metrics))

    def test_partial_translation_queue_keeps_latest_only(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._enqueue_translation(
            TranscriptItem(
                text="first partial is long enough to schedule",
                received_at=1.0,
                segment_id="seg_1",
                status=STATUS_PARTIAL,
            )
        )
        pipeline._last_partial_translation_at = 0.0
        pipeline._enqueue_translation(
            TranscriptItem(
                text="second partial is the latest one to keep",
                received_at=2.0,
                segment_id="seg_2",
                status=STATUS_PARTIAL,
            )
        )

        assert pipeline.translation_queue is not None
        queued = pipeline.translation_queue.get_nowait()
        self.assertEqual(queued.segment_id, "seg_2")
        self.assertEqual(queued.text, "second partial is the latest one to keep")
        self.assertTrue(pipeline.translation_queue.empty())
        self.assertTrue(any(metrics.stage == "translation_partial_dropped" for metrics in logger.pipeline_metrics))

    def test_partial_translation_can_be_disabled_before_queueing(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=False,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._enqueue_translation(
            TranscriptItem(
                text="partial disabled should never reach translation queue",
                received_at=1.0,
                segment_id="seg_1",
                status=STATUS_PARTIAL,
            )
        )

        assert pipeline.translation_queue is not None
        self.assertTrue(pipeline.translation_queue.empty())
        self.assertIn("partial_translation_disabled", logger.queue_messages[-1])
        self.assertTrue(any(metrics.stage == "translation_partial_skipped" for metrics in logger.pipeline_metrics))

    def test_slow_translation_degrades_and_throttles_partial_translation(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
            partial_update_interval_ms=400,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._log_pipeline_metrics(PipelineMetrics(stage="translation", translation_ms=2500.0))
        pipeline._last_partial_translation_at = time.monotonic() - 0.7
        pipeline._enqueue_translation(
            TranscriptItem(
                text="partial text long enough to be allowed when the strategy is normal",
                received_at=1.0,
                segment_id="seg_1",
                status=STATUS_PARTIAL,
            )
        )

        assert pipeline.translation_queue is not None
        self.assertEqual(logger.pipeline_metrics[-1].realtime_strategy, "degraded")
        self.assertEqual(logger.pipeline_metrics[-1].partial_translation_interval_ms, 1250)
        self.assertTrue(pipeline.translation_queue.empty())
        self.assertIn("partial_too_frequent", logger.queue_messages[-1])

    def test_adaptive_realtime_can_be_disabled(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
            adaptive_realtime_enabled=False,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._log_pipeline_metrics(PipelineMetrics(stage="translation", translation_ms=2500.0))

        self.assertEqual(logger.pipeline_metrics[-1].realtime_strategy, "normal")
        self.assertEqual(logger.pipeline_metrics[-1].partial_translation_interval_ms, 500)

    def test_degraded_strategy_keeps_final_translation_priority(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._log_pipeline_metrics(PipelineMetrics(stage="translation", translation_ms=2500.0))
        pipeline._enqueue_translation(
            TranscriptItem(
                text="partial text long enough to queue before final",
                received_at=1.0,
                segment_id="seg_1",
                status=STATUS_PARTIAL,
            )
        )
        pipeline._enqueue_translation(
            TranscriptItem(
                text="final text wins",
                received_at=2.0,
                segment_id="seg_1",
                status=STATUS_FINAL,
                version=2,
            )
        )

        assert pipeline.translation_queue is not None
        remaining = []
        while True:
            try:
                remaining.append(pipeline.translation_queue.get_nowait())
            except queue.Empty:
                break

        self.assertEqual([item.text for item in remaining], ["final text wins"])
        self.assertTrue(any(metrics.stage == "translation_partial_dropped" for metrics in logger.pipeline_metrics))

    def test_long_running_queue_pressure_bounds_partials_and_preserves_finals(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )
        final_indices = {10, 25, 40, 55, 70}

        for index in range(80):
            pipeline._enqueue_translation(
                TranscriptItem(
                    text=f"partial text {index} is long enough to enter the pressure queue",
                    received_at=float(index),
                    segment_id=f"partial_{index}",
                    status=STATUS_PARTIAL,
                )
            )
            if index in final_indices:
                pipeline._enqueue_translation(
                    TranscriptItem(
                        text=f"final text {index}",
                        received_at=float(index) + 0.5,
                        segment_id=f"final_{index}",
                        status=STATUS_FINAL,
                    )
                )

        assert pipeline.translation_queue is not None
        remaining = []
        while True:
            try:
                remaining.append(pipeline.translation_queue.get_nowait())
            except queue.Empty:
                break

        final_items = [item for item in remaining if isinstance(item, TranscriptItem) and item.status == STATUS_FINAL]
        max_observed_queue = max(
            (metrics.translation_queue for metrics in logger.pipeline_metrics if metrics.stage == "queue"),
            default=0,
        )

        self.assertEqual([item.text for item in final_items], [f"final text {index}" for index in sorted(final_indices)])
        self.assertLessEqual(max_observed_queue, config.max_translation_queue)
        self.assertLessEqual(len(remaining), config.max_translation_queue)
        self.assertTrue(any(metrics.stage == "translation_partial_dropped" for metrics in logger.pipeline_metrics))

    def test_stop_signal_exits_idle_pipeline_workers(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            vad_enabled=False,
            audio_capture_mode="legacy",
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            incremental_translation_policy="balanced",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=EchoTranslator(),  # type: ignore[arg-type]
        )

        pipeline._start_workers()
        self.assertGreaterEqual(len(pipeline.threads), 2)

        pipeline.stop()

        self.assertTrue(all(not thread.is_alive() for thread in pipeline.threads))
        self.assertTrue(any(metrics.stage == "health" for metrics in logger.pipeline_metrics))

    def test_stop_cleans_pending_temporary_audio_files(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=False,
            vad_enabled=False,
            audio_capture_mode="legacy",
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            stop_join_timeout=0.2,
            presentation_mode="subtitle_only",
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            audio_path = Path(temp_dir) / "audio.wav"
            partial_path = Path(temp_dir) / "partial.wav"
            transcript_path = Path(temp_dir) / "transcript.wav"
            for path in (audio_path, partial_path, transcript_path):
                path.write_bytes(b"RIFF")

            pipeline.audio_queue.put(AudioWorkItem(path=audio_path, received_at=time.monotonic()))
            pipeline.partial_audio_queue.put(AudioWorkItem(path=partial_path, received_at=time.monotonic()))
            pipeline.transcription_queue.put(transcript_path)

            pipeline.stop()

            self.assertFalse(audio_path.exists())
            self.assertFalse(partial_path.exists())
            self.assertFalse(transcript_path.exists())

    def test_adaptive_strategy_recovers_after_healthy_translation_samples(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="accurate",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._log_pipeline_metrics(PipelineMetrics(stage="translation", translation_ms=2500.0))
        self.assertEqual(logger.pipeline_metrics[-1].realtime_strategy, "degraded")
        for _ in range(5):
            pipeline._log_pipeline_metrics(PipelineMetrics(stage="translation", translation_ms=100.0))

        self.assertEqual(logger.pipeline_metrics[-1].realtime_strategy, "normal")
        self.assertEqual(logger.pipeline_metrics[-1].partial_translation_interval_ms, 500)

    def test_slow_asr_degrades_partial_asr_frequency(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=5,
            stop_join_timeout=0.2,
            incremental_translation_policy="balanced",
            partial_translation_enabled=True,
            partial_translation_min_interval_ms=0,
            partial_update_interval_ms=400,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )

        pipeline._log_pipeline_metrics(PipelineMetrics(stage="partial_asr", asr_ms=2000.0))

        self.assertEqual(logger.pipeline_metrics[-1].realtime_strategy, "degraded")
        self.assertEqual(logger.pipeline_metrics[-1].partial_asr_interval_ms, 1000)
        self.assertTrue(pipeline._accept_adaptive_partial_asr_event(10.0))
        self.assertFalse(pipeline._accept_adaptive_partial_asr_event(10.1))
        self.assertTrue(any(metrics.stage == "partial_asr_skipped" for metrics in logger.pipeline_metrics))

    def test_pause_clears_pending_work_and_resume_unsets_pause(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            max_translation_queue=2,
            stop_join_timeout=0.2,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=object(),  # type: ignore[arg-type]
        )
        assert pipeline.translation_queue is not None

        pipeline.transcription_queue.put("spoken")
        pipeline.translation_queue.put("translated")

        pipeline.pause()

        self.assertTrue(pipeline.is_paused)
        self.assertTrue(pipeline.transcription_queue.empty())
        self.assertTrue(pipeline.translation_queue.empty())
        self.assertIn("Paused.", logger.panels[-1][0])

        pipeline.resume()

        self.assertFalse(pipeline.is_paused)
        self.assertIn("Resumed", logger.panels[-1][0])

    def test_partial_asr_logs_source_display_before_translation(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=False,
            presentation_mode="subtitle_only",
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            stop_join_timeout=0.2,
        )
        logger = SourceDisplayLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
        )
        segment_id = pipeline._ensure_active_partial_id()

        pipeline.transcription_queue.put(
            TranscriptItem(
                text="hello wor",
                received_at=time.monotonic(),
                segment_id=segment_id,
                status=STATUS_PARTIAL,
                version=pipeline._current_segment_version(segment_id),
                stability="unstable",
            )
        )
        pipeline.transcription_queue.put(None)

        pipeline._transcription_worker()

        self.assertEqual(len(logger.sources), 1)
        self.assertEqual(logger.sources[0]["segment_id"], segment_id)
        self.assertEqual(logger.sources[0]["source_text"], "hello wor")
        self.assertEqual(logger.sources[0]["status"], STATUS_PARTIAL)

    def test_asr_correction_retranslates_and_logs_revision(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=True,
            asr_correction_window=2,
            asr_correction_max_revisions=2,
            max_translation_queue=2,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="technical talk",
        )
        logger = QueueLogger()
        translator = ASRRevisionTranslator()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=translator,  # type: ignore[arg-type]
        )
        first = pipeline.segment_store.add("doctor compose", "医生组成")
        pipeline.segment_store.add("services", "服务")

        pipeline._correct_recent_sources()

        self.assertEqual(first.source_text, "Docker Compose")
        self.assertEqual(first.translated_text, "译文:Docker Compose")
        self.assertEqual(first.version, 3)
        self.assertEqual(first.source_version, 2)
        self.assertEqual(first.translation_version, 2)
        self.assertEqual(translator.translation_calls, ["Docker Compose"])
        self.assertEqual(logger.revisions[-1]["segment_id"], first.segment_id)
        self.assertEqual(logger.revisions[-1]["source_text"], "Docker Compose")
        self.assertEqual(logger.revisions[-1]["revision_type"], "source")
        self.assertEqual(logger.revisions[-1]["previous_source_text"], "doctor compose")
        self.assertEqual(logger.revisions[-1]["previous_translated_text"], "医生组成")
        self.assertEqual(logger.revisions[-1]["reason"], "recognized product name")
        self.assertEqual(first.latest_revision().revised_translated_text, "译文:Docker Compose")

    def test_partial_translation_updates_active_segment_and_final_overwrites_it(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="",
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=EchoTranslator(),  # type: ignore[arg-type]
        )
        segment_id = pipeline._ensure_active_partial_id()
        assert pipeline.translation_queue is not None

        pipeline.translation_queue.put(
            TranscriptItem(
                text="hello wor",
                received_at=1.0,
                asr_ms=10.0,
                segment_id=segment_id,
                status="partial",
            )
        )
        pipeline.translation_queue.put(
            TranscriptItem(
                text="hello world",
                received_at=2.0,
                asr_ms=20.0,
                segment_id=segment_id,
                status="final",
                version=2,
            )
        )
        pipeline.translation_queue.put(None)

        pipeline._translation_worker()

        segment = pipeline.segment_store.entries()[0]
        self.assertEqual(segment.segment_id, segment_id)
        self.assertEqual(segment.source_text, "hello world")
        self.assertEqual(segment.translated_text, "译文:hello world")
        self.assertEqual(segment.status, "translated")
        self.assertEqual(logger.translations[0]["status"], "partial")
        self.assertEqual(logger.translations[1]["status"], "final")
        self.assertTrue(any(metrics.stage == "translation_partial" for metrics in logger.pipeline_metrics))

    def test_streaming_translation_previews_update_subtitles_before_final(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="",
            input_language="en",
            streaming_translation_enabled=True,
            translation_stream_update_interval_ms=0,
        )
        logger = QueueLogger()
        translator = StreamingTranslator(["你", "好", "，世界"])
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=translator,  # type: ignore[arg-type]
        )
        assert pipeline.translation_queue is not None
        pipeline.translation_queue.put(
            TranscriptItem(
                text="hello world",
                received_at=1.0,
                asr_ms=10.0,
                status=STATUS_FINAL,
            )
        )
        pipeline.translation_queue.put(None)

        pipeline._translation_worker()

        self.assertEqual(translator.fallback_calls, 0)
        self.assertEqual(translator.stream_calls[0]["translation_status"], STATUS_FINAL)
        self.assertEqual(
            [(entry["status"], entry["translated_text"]) for entry in logger.translations],
            [
                (STATUS_PARTIAL, "你"),
                (STATUS_PARTIAL, "你好"),
                (STATUS_PARTIAL, "你好，世界"),
                ("final", "你好，世界"),
            ],
        )
        segment = pipeline.segment_store.entries()[0]
        self.assertEqual(segment.translated_text, "你好，世界")
        self.assertEqual(segment.status, "translated")
        self.assertEqual(list(pipeline.previous_chunks), ["你好，世界"])

    def test_partial_translation_does_not_enter_previous_chunks(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="",
        )
        logger = QueueLogger()
        translator = ContextRecordingTranslator()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=translator,  # type: ignore[arg-type]
        )
        pipeline.previous_chunks.append("stable context")
        segment_id = pipeline._ensure_active_partial_id()
        assert pipeline.translation_queue is not None
        pipeline.translation_queue.put(
            TranscriptItem(
                text="partial text long enough for translation",
                received_at=1.0,
                asr_ms=10.0,
                segment_id=segment_id,
                status=STATUS_PARTIAL,
                translation_context_chunks=("stable context",),
            )
        )
        pipeline.translation_queue.put(None)

        pipeline._translation_worker()

        self.assertEqual(translator.context_calls, [("stable context",)])
        self.assertEqual(list(pipeline.previous_chunks), ["stable context"])

    def test_final_translation_uses_stable_context_and_merge_candidates(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="",
            input_language="en",
            incremental_translation_policy="fast",
            scenario_preset="fast",
            final_merge_window=3,
        )
        logger = QueueLogger()
        translator = FinalPlanRecordingTranslator()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=translator,  # type: ignore[arg-type]
        )
        pipeline.segment_store.add("First stable source", "第一条稳定译文")
        pipeline.segment_store.add_partial("Partial source", "临时译文")
        pipeline.segment_store.add("Second stable source", "第二条稳定译文")
        pipeline._sync_previous_chunks()
        assert pipeline.translation_queue is not None
        pipeline.translation_queue.put(
            TranscriptItem(
                text="API",
                received_at=1.0,
                asr_ms=10.0,
                segment_id="seg_final",
                status=STATUS_FINAL,
            )
        )
        pipeline.translation_queue.put(None)

        pipeline._translation_worker()

        call = translator.calls[0]
        self.assertEqual(call["sentence"], "API")
        self.assertEqual(call["translation_status"], STATUS_FINAL)
        self.assertEqual(
            call["previous_chunks"],
            ("第一条稳定译文", "第二条稳定译文"),
        )
        self.assertEqual(
            call["merge_candidates"],
            ("First stable source", "Second stable source"),
        )

    def test_incomplete_final_translation_wait_is_scenario_controlled(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="",
            input_language="en",
            incremental_translation_policy="balanced",
            scenario_preset="general",
            final_merge_window=3,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=FinalPlanRecordingTranslator(),  # type: ignore[arg-type]
        )
        assert pipeline.translation_queue is not None
        pipeline.translation_queue.put(
            TranscriptItem(
                text="because",
                received_at=1.0,
                asr_ms=10.0,
                segment_id="seg_final",
                status=STATUS_FINAL,
            )
        )
        pipeline.translation_queue.put(None)

        pipeline._translation_worker()

        wait_metrics = [
            metrics for metrics in logger.pipeline_metrics if metrics.stage == "translation_final_wait"
        ]
        self.assertEqual(len(wait_metrics), 1)
        self.assertIn("120ms", wait_metrics[0].message)

    def test_streaming_asr_metadata_reaches_final_segment_snapshot(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="",
            asr_provider="dashscope_realtime",
            input_language="en",
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=EchoTranslator(),  # type: ignore[arg-type]
        )
        event = ASREvent(
            segment_id="provider_seg_1",
            text="hello world",
            status=STATUS_FINAL,
            start_ms=120,
            end_ms=980,
            confidence=0.87,
            provider="dashscope_realtime",
            language="en",
            received_at=1.0,
            asr_ms=42.0,
        )
        assert pipeline.translation_queue is not None

        pipeline._on_streaming_asr_event(event, STATUS_FINAL)
        pipeline.transcription_queue.put(None)
        pipeline._transcription_worker()
        pipeline.translation_queue.put(None)
        pipeline._translation_worker()

        segment = pipeline.segment_store.entries()[0]
        snapshot = pipeline.segment_store.snapshot()
        self.assertEqual(segment.source_text, "hello world")
        self.assertEqual(segment.translated_text, "译文:hello world")
        self.assertEqual(segment.start_ms, 120)
        self.assertEqual(segment.end_ms, 980)
        self.assertEqual(segment.provider, "dashscope_realtime")
        self.assertEqual(segment.confidence, 0.87)
        self.assertEqual(snapshot.segments[0].provider, "dashscope_realtime")
        self.assertEqual(snapshot.segments[0].start_ms, 120)

    def test_stale_partial_translation_does_not_override_final(self) -> None:
        config = SimpleNamespace(
            enable_translation=True,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            max_translation_queue=3,
            stop_join_timeout=0.2,
            translation_language="zh",
            topic="",
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            translator=EchoTranslator(),  # type: ignore[arg-type]
        )
        segment_id = pipeline._ensure_active_partial_id()
        assert pipeline.translation_queue is not None

        pipeline.translation_queue.put(
            TranscriptItem(
                text="hello world",
                received_at=2.0,
                asr_ms=20.0,
                segment_id=segment_id,
                status="final",
                version=2,
            )
        )
        pipeline.translation_queue.put(
            TranscriptItem(
                text="hello wor",
                received_at=1.0,
                asr_ms=10.0,
                segment_id=segment_id,
                status="partial",
                version=1,
            )
        )
        pipeline.translation_queue.put(None)

        pipeline._translation_worker()

        segment = pipeline.segment_store.entries()[0]
        self.assertEqual(segment.source_text, "hello world")
        self.assertEqual(segment.translated_text, "译文:hello world")
        self.assertEqual(segment.version, 2)
        self.assertEqual([entry["status"] for entry in logger.translations], ["final"])
        self.assertTrue(any("Dropped stale partial" in message for message in logger.queue_messages))
        self.assertTrue(any(metrics.stage == "stale_event_dropped" for metrics in logger.pipeline_metrics))

    def test_terminology_hits_are_counted_once_for_stable_segments_only(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            stop_join_timeout=0.2,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            terminology=TranslationTerminology(preserve_terms=["Docker Compose", "API"]),
        )

        stable = pipeline.segment_store.add("Docker Compose exposes an API", "Docker Compose 暴露 API")
        partial = pipeline.segment_store.add_partial("React", "React")

        pipeline._log_translation(partial, status="partial")
        pipeline._log_translation(stable, status="final")
        pipeline._log_translation(stable, status="revised")

        self.assertEqual(len(logger.terminology_hits), 1)
        self.assertEqual(logger.terminology_hits[0]["segment_id"], stable.segment_id)
        hits = logger.terminology_hits[0]["hits"]
        self.assertEqual([hit["term"] for hit in hits], ["Docker Compose", "API"])

    def test_dictionary_mapping_does_not_mutate_asr_source_text(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=False,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            stop_join_timeout=0.2,
            input_language="en",
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=SourceTextTranscriber("API gateway"),  # type: ignore[arg-type]
            dictionary={"API": "应用程序接口"},
        )

        pipeline._transcribe_audio_file("ignored.wav")  # type: ignore[arg-type]
        item = pipeline.transcription_queue.get_nowait()

        self.assertEqual(item.text, "API gateway")

    def test_stable_tts_queue_skips_partial_and_drops_oldest_when_full(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=1,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
        )
        partial = pipeline.segment_store.add_partial("hello", "临时译文")
        first = pipeline.segment_store.add("first", "第一条稳定译文")
        second = pipeline.segment_store.add("second", "第二条稳定译文")

        pipeline._enqueue_stable_tts(partial, "partial")
        pipeline._enqueue_stable_tts(first, "final")
        pipeline._enqueue_stable_tts(second, "revised")

        assert pipeline.tts_queue is not None
        item = pipeline.tts_queue.get_nowait()
        self.assertEqual(item.text, "第二条稳定译文")
        self.assertEqual(item.status, "revised")
        self.assertEqual(item.segment_id, second.segment_id)
        self.assertEqual(item.revision_count, second.revision_count)
        self.assertGreater(item.created_at, 0)
        self.assertIn("语音播报队列积压", logger.queue_messages[-1])
        self.assertEqual(logger.pipeline_metrics[-1].tts_dropped_count, 1)

    def test_tts_queue_can_drop_new_item_when_compaction_disabled(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=1,
            tts_compaction_enabled=False,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
        )
        first = pipeline.segment_store.add("first", "第一条稳定译文")
        second = pipeline.segment_store.add("second", "第二条稳定译文")

        pipeline._enqueue_stable_tts(first, "final")
        pipeline._enqueue_stable_tts(second, "final")

        assert pipeline.tts_queue is not None
        item = pipeline.tts_queue.get_nowait()
        self.assertEqual(item.text, "第一条稳定译文")
        self.assertTrue(any(metrics.stage == "tts_dropped" for metrics in logger.pipeline_metrics))
        self.assertEqual(logger.pipeline_metrics[-1].tts_dropped_count, 1)

    def test_subtitle_only_presentation_mode_does_not_create_tts_queue(self) -> None:
        config = SimpleNamespace(
            presentation_mode="subtitle_only",
            enable_translation=False,
            enable_subtitle=True,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=QueueLogger(),  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
        )

        self.assertIsNone(pipeline.tts_queue)

    def test_voice_presentation_modes_create_tts_queue(self) -> None:
        for mode in ("voice_only", "subtitle_voice"):
            with self.subTest(mode=mode):
                config = SimpleNamespace(
                    presentation_mode=mode,
                    enable_translation=False,
                    enable_subtitle=False,
                    enable_tts=False,
                    chunk_history=5,
                    correction_window=3,
                    correction_enabled=False,
                    asr_correction_enabled=False,
                    tts_queue_max=3,
                    stop_join_timeout=0.2,
                    output_device_index=None,
                )
                pipeline = InterpretationPipeline(
                    config=config,  # type: ignore[arg-type]
                    logger=QueueLogger(),  # type: ignore[arg-type]
                    transcriber=DummyTranscriber(),  # type: ignore[arg-type]
                    tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
                )

                self.assertIsNotNone(pipeline.tts_queue)

    def test_tts_queue_deduplicates_same_segment_and_text(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
        )
        stable = pipeline.segment_store.add("hello", "稳定译文")

        pipeline._enqueue_stable_tts(stable, "final")
        pipeline._enqueue_stable_tts(stable, "final")

        assert pipeline.tts_queue is not None
        self.assertEqual(pipeline.tts_queue.qsize(), 1)
        self.assertTrue(any(metrics.stage == "tts_deduped" for metrics in logger.pipeline_metrics))

    def test_revised_tts_replaces_pending_final_but_skips_after_started_by_default(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
            tts_speak_revisions=False,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
        )
        segment = pipeline.segment_store.add("hello", "旧译文")

        pipeline._enqueue_stable_tts(segment, "final")
        segment.translated_text = "新译文"
        segment.revision_count = 1
        pipeline._enqueue_stable_tts(segment, "revised")

        assert pipeline.tts_queue is not None
        item = pipeline.tts_queue.get_nowait()
        self.assertEqual(item.text, "新译文")
        self.assertEqual(item.status, "revised")
        self.assertEqual(logger.pipeline_metrics[-1].tts_dropped_count, 1)

        pipeline._tts_started_segments.add(segment.segment_id)
        segment.translated_text = "再次修正"
        segment.revision_count = 2
        pipeline._enqueue_stable_tts(segment, "revised")

        self.assertTrue(pipeline.tts_queue.empty())
        self.assertTrue(any(metrics.stage == "tts_revision_skipped" for metrics in logger.pipeline_metrics))

    def test_revised_tts_can_play_after_started_when_enabled(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
            tts_speak_revisions=True,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
        )
        segment = pipeline.segment_store.add("hello", "修正版")
        segment.revision_count = 1
        pipeline._tts_started_segments.add(segment.segment_id)

        pipeline._enqueue_stable_tts(segment, "revised")

        assert pipeline.tts_queue is not None
        item = pipeline.tts_queue.get_nowait()
        self.assertEqual(item.text, "修正版")
        self.assertEqual(item.status, "revised")

    def test_clear_tts_queue_drops_pending_items_without_touching_subtitles(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=DummyTTSEngine(),  # type: ignore[arg-type]
        )
        first = pipeline.segment_store.add("first", "第一条")
        second = pipeline.segment_store.add("second", "第二条")
        pipeline._enqueue_stable_tts(first, "final")
        pipeline._enqueue_stable_tts(second, "final")

        dropped = pipeline.clear_tts_queue()

        assert pipeline.tts_queue is not None
        self.assertEqual(dropped, 2)
        self.assertTrue(pipeline.tts_queue.empty())
        self.assertEqual(len(pipeline.segment_store.entries()), 2)
        self.assertEqual(logger.pipeline_metrics[-1].tts_dropped_count, 2)

    def test_stop_current_tts_requests_engine_stop(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        tts_engine = DummyTTSEngine()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=tts_engine,  # type: ignore[arg-type]
        )
        pipeline._tts_current_item = TTSWorkItem(segment_id="seg_1", text="正在播报")

        stopped = pipeline.stop_current_tts()

        self.assertTrue(stopped)
        self.assertTrue(tts_engine.stopped)
        self.assertTrue(any(metrics.stage == "tts_stop_requested" for metrics in logger.pipeline_metrics))

    def test_tts_worker_speaks_only_queued_stable_items(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        tts_engine = DummyTTSEngine()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=tts_engine,  # type: ignore[arg-type]
        )
        stable = pipeline.segment_store.add("hello", "稳定译文")
        pipeline._enqueue_stable_tts(stable, "final")
        assert pipeline.tts_queue is not None
        pipeline.tts_queue.put(None)

        pipeline._tts_worker()

        self.assertEqual(tts_engine.spoken, ["稳定译文"])
        self.assertTrue(any(metrics.stage == "tts_spoken" for metrics in logger.pipeline_metrics))
        self.assertEqual(logger.pipeline_metrics[-1].tts_spoken_count, 1)
        self.assertIsNotNone(logger.pipeline_metrics[-1].tts_ms)
        self.assertEqual(logger.pipeline_metrics[-1].tts_current_text, "")
        self.assertTrue(
            any(
                metrics.stage == "tts_running" and metrics.tts_current_text == "稳定译文"
                for metrics in logger.pipeline_metrics
            )
        )

    def test_tts_delay_buffer_skips_superseded_pending_item(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            tts_delay_buffer_ms=500,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        tts_engine = DummyTTSEngine()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=tts_engine,  # type: ignore[arg-type]
        )
        old_item = TTSWorkItem(
            segment_id="seg_1",
            text="旧译文",
            status="final",
            created_at=time.monotonic() - 1.0,
        )
        new_item = TTSWorkItem(
            segment_id="seg_1",
            text="新译文",
            status="revised",
            created_at=time.monotonic() - 1.0,
        )
        pipeline._reserve_tts_work_item(old_item)
        pipeline._reserve_tts_work_item(new_item)
        assert pipeline.tts_queue is not None
        pipeline.tts_queue.put(old_item)
        pipeline.tts_queue.put(new_item)
        pipeline.tts_queue.put(None)

        pipeline._tts_worker()

        self.assertEqual(tts_engine.spoken, ["新译文"])
        self.assertTrue(any(metrics.stage == "tts_superseded" for metrics in logger.pipeline_metrics))

    def test_tts_worker_adapts_speed_while_backlog_is_present(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            tts_adaptive_speed_enabled=True,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        tts_engine = DummyTTSEngine()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=tts_engine,  # type: ignore[arg-type]
        )
        first = pipeline.segment_store.add("first", "第一条")
        second = pipeline.segment_store.add("second", "第二条")
        pipeline._enqueue_stable_tts(first, "final")
        pipeline._enqueue_stable_tts(second, "final")
        assert pipeline.tts_queue is not None
        pipeline.tts_queue.put(None)

        pipeline._tts_worker()

        self.assertEqual(tts_engine.spoken, ["第一条", "第二条"])
        self.assertGreater(tts_engine.speeds[0], 1.0)
        self.assertEqual(tts_engine.speed, 1.0)
        self.assertTrue(any(metrics.stage == "tts_speed_adapted" for metrics in logger.pipeline_metrics))

    def test_tts_worker_counts_failures_without_raising(self) -> None:
        config = SimpleNamespace(
            enable_translation=False,
            enable_tts=True,
            chunk_history=5,
            correction_window=3,
            correction_enabled=False,
            asr_correction_enabled=False,
            tts_queue_max=3,
            stop_join_timeout=0.2,
            output_device_index=None,
        )
        logger = QueueLogger()
        pipeline = InterpretationPipeline(
            config=config,  # type: ignore[arg-type]
            logger=logger,  # type: ignore[arg-type]
            transcriber=DummyTranscriber(),  # type: ignore[arg-type]
            tts_engine=FailingTTSEngine(),  # type: ignore[arg-type]
        )
        stable = pipeline.segment_store.add("hello", "稳定译文")
        pipeline._enqueue_stable_tts(stable, "final")
        assert pipeline.tts_queue is not None
        pipeline.tts_queue.put(None)

        pipeline._tts_worker()

        self.assertTrue(any(metrics.stage == "tts_failed" for metrics in logger.pipeline_metrics))
        self.assertEqual(logger.pipeline_metrics[-1].tts_failed_count, 1)
        self.assertIsNotNone(logger.pipeline_metrics[-1].tts_ms)


if __name__ == "__main__":
    unittest.main()
