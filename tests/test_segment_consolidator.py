from __future__ import annotations

import unittest

from src.siminterp.events import STATUS_FINAL, STATUS_PARTIAL
from src.siminterp.segment_consolidator import SegmentConsolidator
from src.siminterp.segments import SegmentStore


class SegmentConsolidatorTests(unittest.TestCase):
    def test_consolidates_partial_and_final_into_existing_segment(self) -> None:
        store = SegmentStore()
        consolidator = SegmentConsolidator(store)
        partial = consolidator.begin_partial()

        partial_result = consolidator.consolidate_translation(
            segment_id=partial.segment_id,
            source_text="hello wor",
            translated_text="你好 wor",
            status=STATUS_PARTIAL,
        )
        version_after_partial = partial_result.segment.version if partial_result.segment is not None else 0
        final_result = consolidator.consolidate_translation(
            segment_id=partial.segment_id,
            source_text="hello world",
            translated_text="你好，世界",
            status=STATUS_FINAL,
        )

        self.assertTrue(partial_result.accepted)
        self.assertTrue(final_result.accepted)
        self.assertIs(final_result.segment, store.entries()[0])
        self.assertEqual(final_result.segment.source_text, "hello world")
        self.assertEqual(final_result.segment.translated_text, "你好，世界")
        self.assertGreater(final_result.segment.version, version_after_partial)

    def test_versioning_can_disable_stale_checks_for_legacy_compatibility(self) -> None:
        store = SegmentStore()
        segment = store.add_partial("old", "旧")
        store.finalize(segment.segment_id, "final", "最终")
        consolidator = SegmentConsolidator(store, versioning_enabled=False)

        self.assertEqual(consolidator.current_version(segment.segment_id), 1)
        self.assertFalse(consolidator.is_stale(segment.segment_id, 1))

    def test_locked_segment_is_reported_as_rejected(self) -> None:
        store = SegmentStore()
        segment = store.add("source", "译文")
        store.lock(segment.segment_id)
        consolidator = SegmentConsolidator(store, respect_locked_segments=True)

        result = consolidator.consolidate_translation(
            segment_id=segment.segment_id,
            source_text="new source",
            translated_text="新译文",
            status=STATUS_FINAL,
        )

        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "locked")
        self.assertEqual(segment.translated_text, "译文")


if __name__ == "__main__":
    unittest.main()
