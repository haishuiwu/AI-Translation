from __future__ import annotations

import unittest

from src.siminterp.asr_correction import ASRCorrectionEngine, parse_source_revision_payload
from src.siminterp.correction import CorrectionParseError
from src.siminterp.segments import SegmentStore


class FakeASRTranslator:
    def __init__(self, payload: str) -> None:
        self.payload = payload

    def request_source_revisions(self, **kwargs) -> str:
        self.kwargs = kwargs
        return self.payload


class ASRCorrectionTests(unittest.TestCase):
    def test_parse_source_revision_payload_filters_unknown_ids(self) -> None:
        revisions = parse_source_revision_payload(
            """
            [
              {"segment_id":"seg_000001","source_text":"Docker Compose","changed":true},
              {"segment_id":"seg_999999","source_text":"ignored","changed":true}
            ]
            """,
            {"seg_000001"},
        )

        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["segment_id"], "seg_000001")
        self.assertEqual(revisions[0]["source_text"], "Docker Compose")
        self.assertEqual(revisions[0]["reason"], "")

    def test_parse_source_revision_payload_rejects_non_json(self) -> None:
        with self.assertRaises(CorrectionParseError):
            parse_source_revision_payload("not json", {"seg_000001"})

    def test_asr_correction_engine_updates_source_only(self) -> None:
        store = SegmentStore()
        first = store.add("doctor compose", "医生组成")
        store.add("services", "服务")
        payload = (
            '[{"segment_id":"%s","source_text":"Docker Compose","changed":true,'
            '"reason":"recognized product name"}]'
        ) % first.segment_id
        engine = ASRCorrectionEngine(FakeASRTranslator(payload), window=2)  # type: ignore[arg-type]

        changed = engine.correct_recent_sources(
            store,
            previous_chunks=[],
            topic="technical talk",
        )

        self.assertEqual(changed, [first])
        self.assertEqual(first.source_text, "Docker Compose")
        self.assertEqual(first.translated_text, "医生组成")
        self.assertEqual(first.status, "revised")
        record = first.latest_revision()
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record.revision_type, "source")
        self.assertEqual(record.previous_source_text, "doctor compose")
        self.assertEqual(record.revised_source_text, "Docker Compose")
        self.assertEqual(record.previous_translated_text, "医生组成")
        self.assertEqual(record.reason, "recognized product name")

    def test_source_revision_record_can_receive_retranslation(self) -> None:
        store = SegmentStore()
        first = store.add("doctor compose", "医生组成")
        store.add("services", "服务")
        payload = (
            '[{"segment_id":"%s","source_text":"Docker Compose","changed":true}]'
        ) % first.segment_id
        engine = ASRCorrectionEngine(FakeASRTranslator(payload), window=2)  # type: ignore[arg-type]

        changed = engine.correct_recent_sources(
            store,
            previous_chunks=[],
            topic="technical talk",
        )
        store.update_latest_revision_translation(first.segment_id, "Docker Compose")

        self.assertEqual(changed, [first])
        record = first.latest_revision()
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record.revised_translated_text, "Docker Compose")


if __name__ == "__main__":
    unittest.main()
