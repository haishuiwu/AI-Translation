from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from src.siminterp.session_memory import SessionMemory, build_session_memory
from src.siminterp.segments import SegmentStore


class SessionMemoryTests(unittest.TestCase):
    def _snapshot(self):
        store = SegmentStore()
        first = store.add("hello world", "你好，世界", start_ms=0, end_ms=1200)
        second = store.add("Docker Compose works", "Docker Compose 可以工作", start_ms=1500, end_ms=3200)
        third = store.add("Kubernetes cluster", "Kubernetes 集群", start_ms=3600, end_ms=5200)
        base = datetime(2026, 6, 6, 10, 0, 0)
        for index, segment in enumerate((first, second, third)):
            segment.created_at = base + timedelta(seconds=index * 3)
            segment.updated_at = segment.created_at + timedelta(seconds=1)
        store.apply_revisions(
            [
                {
                    "segment_id": second.segment_id,
                    "source_text": "Docker Compose works",
                    "translated_text": "Docker Compose 可以工作",
                    "changed": True,
                    "reason": "confirmed terminology",
                }
            ]
        )
        store.set_bookmark(second.segment_id, "review Docker deployment")
        store.lock(third.segment_id)
        store.finalize_older_than_recent(2)
        return store.snapshot(), first.segment_id, second.segment_id, third.segment_id

    def test_builds_read_only_index_from_current_snapshot(self) -> None:
        snapshot, first_id, _second_id, _third_id = self._snapshot()
        memory = build_session_memory(snapshot)

        self.assertIs(memory.get(first_id), snapshot.segments[0])
        self.assertIsNone(memory.get("seg_999999"))
        self.assertEqual([segment.segment_id for segment in memory.segments], [segment.segment_id for segment in snapshot.segments])

    def test_finds_by_time_range_and_nearest_time(self) -> None:
        snapshot, first_id, second_id, third_id = self._snapshot()
        memory = SessionMemory.from_snapshot(snapshot)

        self.assertEqual(memory.at_time_ms(1800).segment_id, second_id)
        self.assertEqual(memory.at_time_ms(9000).segment_id, third_id)
        self.assertEqual([segment.segment_id for segment in memory.between_ms(1000, 3700)], [first_id, second_id, third_id])

    def test_searches_source_translation_revision_and_supports_limit(self) -> None:
        snapshot, _first_id, second_id, _third_id = self._snapshot()
        memory = SessionMemory(snapshot)

        results = memory.search("docker", limit=1)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].segment.segment_id, second_id)
        self.assertIn("source_text", results[0].matched_fields)
        self.assertGreater(results[0].score, 0)

        note_results = memory.search("deployment")
        self.assertEqual(note_results[0].segment.segment_id, second_id)
        self.assertIn("bookmark", note_results[0].matched_fields)

    def test_filters_by_final_revised_locked_and_bookmarked(self) -> None:
        snapshot, first_id, second_id, third_id = self._snapshot()
        memory = SessionMemory(snapshot)

        self.assertEqual([segment.segment_id for segment in memory.filter(statuses=("final",))], [first_id])
        self.assertEqual([segment.segment_id for segment in memory.filter(statuses=("revised",))], [second_id])
        self.assertEqual([segment.segment_id for segment in memory.filter(statuses=("locked",))], [third_id])
        self.assertEqual([segment.segment_id for segment in memory.filter(locked=True)], [third_id])
        self.assertEqual([segment.segment_id for segment in memory.filter(bookmarked=True)], [second_id])
        self.assertEqual([segment.segment_id for segment in memory.filter(statuses=("bookmarked",))], [second_id])
        self.assertEqual([segment.segment_id for segment in memory.bookmarks()], [second_id])

    def test_empty_query_returns_no_results(self) -> None:
        snapshot, _first_id, _second_id, _third_id = self._snapshot()
        memory = SessionMemory(snapshot)

        self.assertEqual(memory.search("  "), ())


if __name__ == "__main__":
    unittest.main()
