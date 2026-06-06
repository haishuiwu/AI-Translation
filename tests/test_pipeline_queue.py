from __future__ import annotations

import queue
import unittest
from types import SimpleNamespace

from src.siminterp.audio.metrics import PipelineMetrics
from src.siminterp.pipeline import InterpretationPipeline, TranscriptItem


class DummyTranscriber:
    pass


class QueueLogger:
    def __init__(self) -> None:
        self.queue_messages: list[str] = []
        self.panels: list[tuple[str, str, str]] = []
        self.revisions: list[dict[str, str]] = []
        self.translations: list[dict[str, str]] = []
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


class ASRRevisionTranslator:
    def __init__(self) -> None:
        self.translation_calls: list[str] = []

    def request_source_revisions(self, *, segments, **kwargs) -> str:
        first = segments[0]
        return (
            '[{"segment_id":"%s","source_text":"Docker Compose","changed":true}]'
        ) % first.segment_id

    def translate(self, *, sentence: str, target_language: str, previous_chunks, topic: str) -> str:
        self.translation_calls.append(sentence)
        return f"译文:{sentence}"


class EchoTranslator:
    def translate(self, *, sentence: str, target_language: str, previous_chunks, topic: str) -> str:
        return f"译文:{sentence}"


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


if __name__ == "__main__":
    unittest.main()
