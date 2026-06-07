from __future__ import annotations

import unittest

from src.siminterp.correction import CorrectionEngine, CorrectionParseError, parse_revision_payload
from src.siminterp.segments import SegmentStore


class FakeTranslator:
    def __init__(self, payload: str) -> None:
        self.payload = payload

    def request_segment_revisions(self, **kwargs) -> str:
        return self.payload


class CorrectionTests(unittest.TestCase):
    def test_parse_revision_payload_filters_unknown_ids(self) -> None:
        revisions = parse_revision_payload(
            """
            Here is the JSON:
            [
              {"segment_id":"seg_000001","source_text":"Kubernetes","translated_text":"Kubernetes","changed":true},
              {"segment_id":"seg_999999","source_text":"ignored","translated_text":"ignored","changed":true}
            ]
            """,
            {"seg_000001"},
        )

        self.assertEqual(len(revisions), 1)
        self.assertEqual(revisions[0]["segment_id"], "seg_000001")
        self.assertTrue(revisions[0]["changed"])
        self.assertEqual(revisions[0]["reason"], "")

    def test_parse_revision_payload_rejects_non_json(self) -> None:
        with self.assertRaises(CorrectionParseError):
            parse_revision_payload("not json", {"seg_000001"})

    def test_correction_engine_uses_translator_payload(self) -> None:
        store = SegmentStore()
        first = store.add("cubernetes", "库伯内特斯")
        store.add("platform", "平台")
        payload = (
            '[{"segment_id":"%s","source_text":"kubernetes",'
            '"translated_text":"Kubernetes","changed":true,'
            '"reason":"technical term correction"}]'
        ) % first.segment_id
        engine = CorrectionEngine(FakeTranslator(payload), window=2)  # type: ignore[arg-type]

        changed = engine.correct_recent(
            store,
            target_language="zh",
            previous_chunks=[],
            topic="technical talk",
        )

        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0].translated_text, "Kubernetes")
        record = changed[0].latest_revision()
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record.revision_type, "translation")
        self.assertEqual(record.previous_source_text, "cubernetes")
        self.assertEqual(record.revised_source_text, "kubernetes")
        self.assertEqual(record.previous_translated_text, "库伯内特斯")
        self.assertEqual(record.revised_translated_text, "Kubernetes")
        self.assertEqual(record.reason, "technical term correction")


if __name__ == "__main__":
    unittest.main()
