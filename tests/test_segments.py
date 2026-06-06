from __future__ import annotations

import unittest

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
        self.assertEqual(second.source_text, "cubernetes")

    def test_partial_can_be_finalized_without_losing_mutability_window(self) -> None:
        store = SegmentStore()
        partial = store.add_partial("hello wor", "你好 wor")

        final = store.finalize(partial.segment_id, "hello world", "你好，世界")

        self.assertIs(final, partial)
        self.assertEqual(final.source_text, "hello world")
        self.assertEqual(final.translated_text, "你好，世界")
        self.assertEqual(final.status, "translated")


if __name__ == "__main__":
    unittest.main()
