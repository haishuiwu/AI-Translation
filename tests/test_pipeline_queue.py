from __future__ import annotations

import queue
import unittest
from types import SimpleNamespace

from src.siminterp.audio.metrics import PipelineMetrics
from src.siminterp.dictionary import TranslationTerminology
from src.siminterp.pipeline import InterpretationPipeline, TranscriptItem, TTSWorkItem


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

    def log_translation(self, *, segment_id: str, source_text: str, translated_text: str, status: str) -> None:
        self.translations.append(
            {
                "segment_id": segment_id,
                "source_text": source_text,
                "translated_text": translated_text,
                "status": status,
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


class ASRRevisionTranslator:
    def __init__(self) -> None:
        self.translation_calls: list[str] = []

    def request_source_revisions(self, *, segments, **kwargs) -> str:
        first = segments[0]
        return (
            '[{"segment_id":"%s","source_text":"Docker Compose","changed":true}]'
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


class DummyTTSEngine:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.stopped = False

    def speak(self, text: str, output_device_index) -> None:
        self.spoken.append(text)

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
            TranscriptItem(text="partial old", received_at=2.0, segment_id="seg_2", status="partial")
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

    def test_translation_queue_drops_new_partial_when_only_finals_are_pending(self) -> None:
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

        pipeline._enqueue_translation(
            TranscriptItem(text="final one", received_at=1.0, segment_id="seg_1", status="final")
        )
        pipeline._enqueue_translation(
            TranscriptItem(text="final two", received_at=2.0, segment_id="seg_2", status="final")
        )
        pipeline._enqueue_translation(
            TranscriptItem(text="partial late", received_at=3.0, segment_id="seg_3", status="partial")
        )

        assert pipeline.translation_queue is not None
        remaining = []
        while True:
            try:
                remaining.append(pipeline.translation_queue.get_nowait())
            except queue.Empty:
                break

        self.assertEqual([item.text for item in remaining], ["final one", "final two"])
        self.assertIn("Dropped a stale partial", logger.queue_messages[-1])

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
        self.assertEqual(translator.translation_calls, ["Docker Compose"])
        self.assertEqual(logger.revisions[-1]["segment_id"], first.segment_id)
        self.assertEqual(logger.revisions[-1]["source_text"], "Docker Compose")
        self.assertEqual(logger.revisions[-1]["revision_type"], "source")
        self.assertEqual(logger.revisions[-1]["previous_source_text"], "doctor compose")
        self.assertEqual(logger.revisions[-1]["previous_translated_text"], "医生组成")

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
