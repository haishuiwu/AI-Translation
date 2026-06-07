from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from src.siminterp.exporters import export_session, render_bilingual_txt, render_srt
from src.siminterp.segments import SegmentStore


class ExporterTests(unittest.TestCase):
    def test_export_session_writes_txt_srt_and_json_files(self) -> None:
        store = SegmentStore()
        first = store.add(
            "hello world",
            "你好，世界",
            start_ms=100,
            end_ms=1200,
            provider="dashscope_realtime",
            confidence=0.88,
        )
        second = store.add("Docker Compose works", "Docker Compose 可以工作")
        first.created_at = datetime(2026, 6, 6, 10, 0, 0)
        first.updated_at = first.created_at + timedelta(seconds=1)
        second.created_at = first.created_at + timedelta(seconds=4)
        second.updated_at = second.created_at + timedelta(seconds=2)
        snapshot = store.snapshot()

        with tempfile.TemporaryDirectory() as temp_dir:
            result = export_session(snapshot, Path(temp_dir), basename="demo")

            self.assertEqual(set(result.files), {"translation_txt", "source_txt", "bilingual_txt", "srt", "json"})
            self.assertEqual(result.files["translation_txt"].read_text(encoding="utf-8"), "你好，世界\nDocker Compose 可以工作")
            self.assertEqual(result.files["source_txt"].read_text(encoding="utf-8"), "hello world\nDocker Compose works")
            self.assertIn("hello world\n你好，世界", result.files["bilingual_txt"].read_text(encoding="utf-8"))
            self.assertIn("00:00:00,000 --> 00:00:04,000", result.files["srt"].read_text(encoding="utf-8"))

            payload = json.loads(result.files["json"].read_text(encoding="utf-8"))
            self.assertEqual(payload["segment_count"], 2)
            self.assertEqual(payload["segments"][0]["version"], 1)
            self.assertEqual(payload["segments"][0]["source_version"], 1)
            self.assertEqual(payload["segments"][0]["translation_version"], 1)
            self.assertEqual(payload["segments"][0]["start_ms"], 100)
            self.assertEqual(payload["segments"][0]["end_ms"], 1200)
            self.assertEqual(payload["segments"][0]["provider"], "dashscope_realtime")
            self.assertEqual(payload["segments"][0]["confidence"], 0.88)
            self.assertEqual(payload["segments"][1]["translated_text"], "Docker Compose 可以工作")

    def test_render_helpers_skip_empty_snapshot_cleanly(self) -> None:
        snapshot = SegmentStore().snapshot()

        self.assertEqual(render_bilingual_txt(snapshot), "")
        self.assertEqual(render_srt(snapshot), "")


if __name__ == "__main__":
    unittest.main()
