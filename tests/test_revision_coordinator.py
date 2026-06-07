from __future__ import annotations

import unittest

from src.siminterp.asr_correction import ASRCorrectionEngine
from src.siminterp.correction import CorrectionEngine
from src.siminterp.revision_coordinator import (
    REVISION_MERGE_SPLIT,
    REVISION_PUNCTUATION,
    REVISION_SOURCE,
    REVISION_TERMINOLOGY,
    REVISION_TRANSLATION,
    REVISION_TYPES,
    RevisionCoordinator,
    revision_candidates,
)
from src.siminterp.segments import SegmentStore


class DualRevisionTranslator:
    def __init__(self, *, source_payload: str = "[]", translation_payload: str = "[]") -> None:
        self.source_payload = source_payload
        self.translation_payload = translation_payload
        self.source_calls = 0
        self.translation_calls = 0

    def request_source_revisions(self, **kwargs) -> str:
        self.source_calls += 1
        return self.source_payload

    def request_segment_revisions(self, **kwargs) -> str:
        self.translation_calls += 1
        return self.translation_payload


class FailingSourceEngine:
    window = 2

    def correct_recent_sources(self, *args, **kwargs):
        raise RuntimeError("source correction failed")


class FakeTranslationEngine:
    window = 2

    def __init__(self, changed):
        self.changed = changed
        self.called = False

    def correct_recent(self, *args, **kwargs):
        self.called = True
        return self.changed


class RevisionCoordinatorTests(unittest.TestCase):
    def test_revision_types_include_planned_trusted_revision_kinds(self) -> None:
        self.assertEqual(
            REVISION_TYPES,
            (
                REVISION_SOURCE,
                REVISION_TRANSLATION,
                REVISION_TERMINOLOGY,
                REVISION_PUNCTUATION,
                REVISION_MERGE_SPLIT,
            ),
        )

    def test_candidates_skip_locked_segments(self) -> None:
        store = SegmentStore()
        locked = store.add("locked source", "locked translation")
        available = store.add("available source", "available translation")
        store.lock(locked.segment_id)

        candidates = revision_candidates(store, REVISION_TRANSLATION, 2)

        self.assertEqual([candidate.segment_id for candidate in candidates], [available.segment_id])

    def test_coordinator_runs_source_then_translation_corrections(self) -> None:
        store = SegmentStore()
        first = store.add("doctor compose", "医生组成")
        second = store.add("service mesh", "服务网格")
        translator = DualRevisionTranslator(
            source_payload=(
                '[{"segment_id":"%s","source_text":"Docker Compose","changed":true}]'
            )
            % first.segment_id,
            translation_payload=(
                '[{"segment_id":"%s","source_text":"service mesh",'
                '"translated_text":"服务网格架构","changed":true}]'
            )
            % second.segment_id,
        )
        coordinator = RevisionCoordinator(
            source_engine=ASRCorrectionEngine(translator, window=2),  # type: ignore[arg-type]
            translation_engine=CorrectionEngine(translator, window=2),  # type: ignore[arg-type]
        )
        retranslated: list[str] = []

        result = coordinator.correct_recent(
            store,
            target_language="zh",
            previous_chunks=[],
            topic="technical talk",
            on_source_revision=lambda segment: retranslated.append(segment.segment_id),
        )

        self.assertEqual(translator.source_calls, 1)
        self.assertEqual(translator.translation_calls, 1)
        self.assertEqual(first.source_text, "Docker Compose")
        self.assertEqual(second.translated_text, "服务网格架构")
        self.assertEqual(retranslated, [first.segment_id])
        self.assertEqual([decision.revision_type for decision in result.decisions], ["source", "translation"])
        self.assertEqual(len(result.changed_segments), 2)

    def test_coordinator_does_not_raise_when_one_engine_fails(self) -> None:
        store = SegmentStore()
        first = store.add("source", "translation")
        translation_engine = FakeTranslationEngine([first])
        coordinator = RevisionCoordinator(
            source_engine=FailingSourceEngine(),  # type: ignore[arg-type]
            translation_engine=translation_engine,  # type: ignore[arg-type]
        )

        result = coordinator.correct_recent(
            store,
            target_language="zh",
            previous_chunks=[],
            topic="",
        )

        self.assertTrue(result.errors)
        self.assertEqual(result.errors[0].revision_type, REVISION_SOURCE)
        self.assertIn("source correction failed", result.errors[0].error_message)
        self.assertTrue(translation_engine.called)
        self.assertEqual(result.decisions[-1].changed_segments, (first,))


if __name__ == "__main__":
    unittest.main()
