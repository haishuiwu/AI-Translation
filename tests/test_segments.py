from __future__ import annotations

import unittest
from datetime import datetime

from src.siminterp.events import STABILITY_STABILIZING, STABILITY_STABLE, STABILITY_UNSTABLE
from src.siminterp.segments import SegmentStore


class SegmentStoreTests(unittest.TestCase):
    def test_add_and_apply_revision(self) -> None:
        store = SegmentStore()
        first = store.add("cubernetes", "库伯内特斯")
        store.add("container orchestration", "容器编排")

        changed = store.apply_revisions(
            [
                {
                    "segment_id": first.segment_id,
                    "source_text": "kubernetes",
                    "translated_text": "Kubernetes",
                    "changed": True,
                }
            ]
        )

        self.assertEqual(len(changed), 1)
        self.assertEqual(first.source_text, "kubernetes")
        self.assertEqual(first.translated_text, "Kubernetes")
        self.assertEqual(first.status, "revised")
        self.assertEqual(first.revision_count, 1)
        self.assertEqual(first.version, 2)
        self.assertEqual(first.source_version, 2)
        self.assertEqual(first.translation_version, 2)
        self.assertEqual(first.stability, STABILITY_STABILIZING)

    def test_final_segments_are_not_revised(self) -> None:
        store = SegmentStore()
        first = store.add("old", "旧")
        store.add("current", "当前")
        store.finalize_older_than_recent(1)

        changed = store.apply_revisions(
            [
                {
                    "segment_id": first.segment_id,
                    "source_text": "new",
                    "translated_text": "新",
                    "changed": True,
                }
            ]
        )

        self.assertEqual(changed, [])
        self.assertEqual(first.status, "final")
        self.assertEqual(first.translated_text, "旧")

    def test_apply_source_revisions_respects_final_and_revision_limit(self) -> None:
        store = SegmentStore()
        first = store.add("doctor compose", "医生组成")
        second = store.add("cubernetes", "库伯内特斯")
        second.revision_count = 2

        changed = store.apply_source_revisions(
            [
                {
                    "segment_id": first.segment_id,
                    "source_text": "Docker Compose",
                    "changed": True,
                },
                {
                    "segment_id": second.segment_id,
                    "source_text": "Kubernetes",
                    "changed": True,
                },
            ],
            max_revisions=2,
        )

        self.assertEqual(changed, [first])
        self.assertEqual(first.source_text, "Docker Compose")
        self.assertEqual(first.translated_text, "医生组成")
        self.assertEqual(first.status, "revised")
        self.assertEqual(first.revision_count, 1)
        self.assertEqual(first.version, 2)
        self.assertEqual(first.source_version, 2)
        self.assertEqual(first.translation_version, 1)
        self.assertEqual(second.source_text, "cubernetes")

    def test_partial_can_be_finalized_without_losing_mutability_window(self) -> None:
        store = SegmentStore()
        partial = store.add_partial("hello wor", "你好 wor")

        final = store.finalize(partial.segment_id, "hello world", "你好，世界")

        self.assertIs(final, partial)
        self.assertEqual(final.source_text, "hello world")
        self.assertEqual(final.translated_text, "你好，世界")
        self.assertEqual(final.status, "translated")
        self.assertEqual(final.version, 2)
        self.assertEqual(final.source_version, 2)
        self.assertEqual(final.translation_version, 2)
        self.assertEqual(final.stability, STABILITY_STABILIZING)

    def test_snapshot_excludes_partial_and_copies_revision_history(self) -> None:
        store = SegmentStore()
        first = store.add("doctor compose", "医生组成")
        partial = store.add_partial("pending", "待定")
        first.created_at = datetime(2026, 6, 6, 10, 0, 0)

        store.apply_revisions(
            [
                {
                    "segment_id": first.segment_id,
                    "source_text": "Docker Compose",
                    "translated_text": "Docker Compose",
                    "changed": True,
                    "reason": "technical term correction",
                }
            ]
        )

        snapshot = store.snapshot()

        self.assertEqual([segment.segment_id for segment in snapshot.segments], [first.segment_id])
        self.assertEqual(snapshot.created_at, first.created_at)
        self.assertEqual(snapshot.segments[0].source_text, "Docker Compose")
        self.assertEqual(snapshot.segments[0].version, first.version)
        self.assertEqual(snapshot.segments[0].source_version, first.source_version)
        self.assertEqual(snapshot.segments[0].translation_version, first.translation_version)
        self.assertEqual(snapshot.segments[0].stability, first.stability)
        self.assertFalse(snapshot.segments[0].locked)
        self.assertIsNone(snapshot.segments[0].start_ms)
        self.assertEqual(snapshot.segments[0].provider, "")
        self.assertEqual(snapshot.segments[0].revision_count, 1)
        self.assertEqual(snapshot.segments[0].revision_history[0].segment_id, first.segment_id)
        self.assertEqual(snapshot.segments[0].revision_history[0].reason, "technical term correction")
        self.assertNotEqual(snapshot.segments[0].segment_id, partial.segment_id)

    def test_partial_updates_increment_version_and_keep_unstable_stability(self) -> None:
        store = SegmentStore()
        partial = store.add_partial("hello", "你好")

        updated = store.upsert_partial(partial.segment_id, "hello wor", "你好 wor")

        self.assertIs(updated, partial)
        self.assertEqual(updated.version, 2)
        self.assertEqual(updated.source_version, 2)
        self.assertEqual(updated.translation_version, 2)
        self.assertEqual(updated.stability, STABILITY_UNSTABLE)
        self.assertEqual(updated.status, "partial")

    def test_asr_metadata_is_stored_and_updated_with_segments(self) -> None:
        store = SegmentStore()
        partial = store.add_partial(
            "hello",
            "你好",
            start_ms=100,
            end_ms=400,
            provider="dashscope_realtime",
            confidence=0.7,
        )

        updated = store.upsert_partial(
            partial.segment_id,
            "hello wor",
            "你好 wor",
            start_ms=120,
            end_ms=700,
            confidence=0.8,
        )
        final = store.finalize(
            partial.segment_id,
            "hello world",
            "你好，世界",
            end_ms=950,
            provider="dashscope_realtime",
            confidence=0.95,
        )

        self.assertIs(updated, partial)
        self.assertIs(final, partial)
        self.assertEqual(final.version, 3)
        self.assertEqual(final.source_version, 3)
        self.assertEqual(final.translation_version, 3)
        self.assertEqual(final.start_ms, 120)
        self.assertEqual(final.end_ms, 950)
        self.assertEqual(final.provider, "dashscope_realtime")
        self.assertEqual(final.confidence, 0.95)

    def test_retranslated_source_revision_updates_translation_version(self) -> None:
        store = SegmentStore()
        segment = store.add("doctor compose", "医生组成")

        changed = store.apply_source_revisions(
            [
                {
                    "segment_id": segment.segment_id,
                    "source_text": "Docker Compose",
                    "changed": True,
                }
            ]
        )
        version_after_source_revision = segment.version
        updated = store.update_latest_revision_translation(segment.segment_id, "Docker Compose")

        self.assertEqual(changed, [segment])
        self.assertIs(updated, segment)
        self.assertEqual(segment.version, version_after_source_revision + 1)
        self.assertEqual(segment.source_version, 2)
        self.assertEqual(segment.translation_version, 2)
        self.assertEqual(segment.translated_text, "Docker Compose")
        self.assertEqual(segment.latest_revision().revised_translated_text, "Docker Compose")

    def test_undo_latest_revision_restores_previous_text_and_increments_version(self) -> None:
        store = SegmentStore()
        segment = store.add("doctor compose", "医生组成")
        store.apply_revisions(
            [
                {
                    "segment_id": segment.segment_id,
                    "source_text": "Docker Compose",
                    "translated_text": "Docker Compose",
                    "changed": True,
                    "reason": "technical term correction",
                }
            ]
        )
        version_after_revision = segment.version

        undone = store.undo_latest_revision(segment.segment_id)

        self.assertIs(undone, segment)
        self.assertEqual(segment.source_text, "doctor compose")
        self.assertEqual(segment.translated_text, "医生组成")
        self.assertEqual(segment.version, version_after_revision + 1)
        self.assertEqual(segment.source_version, 3)
        self.assertEqual(segment.translation_version, 3)
        self.assertEqual(segment.revision_count, 0)
        self.assertEqual(segment.revision_history, [])
        self.assertEqual(segment.status, "translated")

    def test_finalize_older_segments_marks_them_stable(self) -> None:
        store = SegmentStore()
        first = store.add("first", "第一")
        store.add("second", "第二")

        store.finalize_older_than_recent(1)

        self.assertEqual(first.status, "final")
        self.assertEqual(first.stability, STABILITY_STABLE)
        self.assertEqual(first.version, 2)

    def test_locked_segments_are_not_revised_and_are_not_mutable_recent(self) -> None:
        store = SegmentStore()
        first = store.add("doctor compose", "医生组成")
        store.add("next", "下一句")

        locked = store.lock(first.segment_id)
        changed = store.apply_revisions(
            [
                {
                    "segment_id": first.segment_id,
                    "source_text": "Docker Compose",
                    "translated_text": "Docker Compose",
                    "changed": True,
                    "reason": "technical term correction",
                }
            ]
        )

        self.assertTrue(locked)
        self.assertEqual(changed, [])
        self.assertTrue(first.locked)
        self.assertEqual(first.source_text, "doctor compose")
        self.assertNotIn(first, store.mutable_recent(2))

    def test_unlock_restores_mutability_and_increments_version(self) -> None:
        store = SegmentStore()
        segment = store.add("doctor compose", "医生组成")

        store.lock(segment.segment_id)
        version_after_lock = segment.version
        unlocked = store.unlock(segment.segment_id)

        self.assertTrue(unlocked)
        self.assertFalse(segment.locked)
        self.assertEqual(segment.version, version_after_lock + 1)
        self.assertEqual(segment.stability, STABILITY_STABILIZING)

    def test_bookmark_note_is_snapshotted_and_can_be_cleared(self) -> None:
        store = SegmentStore()
        segment = store.add("important source", "重要译文")
        initial_version = segment.version

        bookmarked = store.set_bookmark(segment.segment_id, "review later")
        snapshot = store.snapshot()

        self.assertIs(bookmarked, segment)
        self.assertTrue(segment.bookmark)
        self.assertEqual(segment.bookmark_note, "review later")
        self.assertEqual(segment.version, initial_version + 1)
        self.assertTrue(snapshot.segments[0].bookmark)
        self.assertEqual(snapshot.segments[0].bookmark_note, "review later")

        cleared = store.clear_bookmark(segment.segment_id)

        self.assertIs(cleared, segment)
        self.assertFalse(segment.bookmark)
        self.assertEqual(segment.bookmark_note, "")
        self.assertEqual(segment.version, initial_version + 2)

    def test_locked_segment_rejects_partial_and_final_updates(self) -> None:
        store = SegmentStore()
        segment = store.add("stable source", "稳定译文")
        store.lock(segment.segment_id)
        locked_version = segment.version

        partial = store.upsert_partial(segment.segment_id, "new partial", "新临时译文")
        final = store.finalize(segment.segment_id, "new final", "新最终译文")

        self.assertIs(partial, segment)
        self.assertIs(final, segment)
        self.assertEqual(segment.source_text, "stable source")
        self.assertEqual(segment.translated_text, "稳定译文")
        self.assertEqual(segment.version, locked_version)
        self.assertTrue(segment.locked)

    def test_source_revisions_respect_locked_segments(self) -> None:
        store = SegmentStore()
        segment = store.add("doctor compose", "医生组成")
        store.lock(segment.segment_id)

        changed = store.apply_source_revisions(
            [
                {
                    "segment_id": segment.segment_id,
                    "source_text": "Docker Compose",
                    "changed": True,
                }
            ]
        )

        self.assertEqual(changed, [])
        self.assertEqual(segment.source_text, "doctor compose")


if __name__ == "__main__":
    unittest.main()
