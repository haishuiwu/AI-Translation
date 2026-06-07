from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from src.siminterp.exporters import export_session, render_bilingual_txt, render_html, render_markdown, render_srt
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
        store.set_bookmark(first.segment_id, "重点复看")
        store.apply_revisions(
            [
                {
                    "segment_id": second.segment_id,
                    "source_text": "Docker Compose works",
                    "translated_text": "Docker Compose 可以工作",
                    "changed": True,
                    "reason": "confirmed terminology translation",
                }
            ]
        )
        snapshot = store.snapshot()

        with tempfile.TemporaryDirectory() as temp_dir:
            result = export_session(snapshot, Path(temp_dir), basename="demo")

            self.assertEqual(
                set(result.files),
                {"translation_txt", "source_txt", "bilingual_txt", "srt", "json", "markdown", "html"},
            )
            self.assertEqual(result.files["translation_txt"].read_text(encoding="utf-8"), "你好，世界\nDocker Compose 可以工作")
            self.assertEqual(result.files["source_txt"].read_text(encoding="utf-8"), "hello world\nDocker Compose works")
            self.assertIn("hello world\n你好，世界", result.files["bilingual_txt"].read_text(encoding="utf-8"))
            self.assertIn("00:00:00,000 --> 00:00:04,000", result.files["srt"].read_text(encoding="utf-8"))

            payload = json.loads(result.files["json"].read_text(encoding="utf-8"))
            self.assertEqual(payload["segment_count"], 2)
            self.assertEqual(payload["segments"][0]["version"], 2)
            self.assertEqual(payload["segments"][0]["source_version"], 1)
            self.assertEqual(payload["segments"][0]["translation_version"], 1)
            self.assertEqual(payload["segments"][0]["start_ms"], 100)
            self.assertEqual(payload["segments"][0]["end_ms"], 1200)
            self.assertEqual(payload["segments"][0]["provider"], "dashscope_realtime")
            self.assertEqual(payload["segments"][0]["confidence"], 0.88)
            self.assertTrue(payload["segments"][0]["bookmark"])
            self.assertEqual(payload["segments"][0]["bookmark_note"], "重点复看")
            self.assertEqual(payload["bookmarks"][0]["segment_id"], first.segment_id)
            self.assertEqual(payload["bookmarks"][0]["note"], "重点复看")
            self.assertEqual(payload["segments"][1]["translated_text"], "Docker Compose 可以工作")
            self.assertEqual(
                payload["segments"][1]["revision_history"][0]["reason"],
                "confirmed terminology translation",
            )

            markdown = result.files["markdown"].read_text(encoding="utf-8")
            self.assertIn("# 会话报告", markdown)
            self.assertIn("## 时间轴", markdown)
            self.assertIn("`" + first.segment_id + "`", markdown)
            self.assertIn("重点复看", markdown)
            self.assertIn("confirmed terminology translation", markdown)
            self.assertIn("- Docker Compose", markdown)

            html = result.files["html"].read_text(encoding="utf-8")
            self.assertIn("<!doctype html>", html)
            self.assertIn('id="timeline"', html)
            self.assertIn('id="bookmarks"', html)
            self.assertIn('id="revisions"', html)
            self.assertIn('id="terms"', html)
            self.assertIn("Docker Compose 可以工作", html)
            self.assertIn("重点复看", html)
            self.assertIn("confirmed terminology translation", html)
            self.assertNotIn("https://", html)
            self.assertNotIn("http://", html)

    def test_render_helpers_skip_empty_snapshot_cleanly(self) -> None:
        snapshot = SegmentStore().snapshot()

        self.assertEqual(render_bilingual_txt(snapshot), "")
        self.assertEqual(render_srt(snapshot), "")
        self.assertIn("当前会话没有可导出的片段", render_markdown(snapshot))
        self.assertIn("当前会话没有可导出的片段", render_html(snapshot))

    def test_export_session_can_skip_markdown_and_html(self) -> None:
        store = SegmentStore()
        store.add("hello", "你好")
        snapshot = store.snapshot()

        with tempfile.TemporaryDirectory() as temp_dir:
            result = export_session(
                snapshot,
                Path(temp_dir),
                basename="minimal",
                include_markdown=False,
                include_html=False,
            )

            self.assertEqual(set(result.files), {"translation_txt", "source_txt", "bilingual_txt", "srt", "json"})
            self.assertFalse((Path(temp_dir) / "minimal.md").exists())
            self.assertFalse((Path(temp_dir) / "minimal.html").exists())

    def test_markdown_and_html_escape_user_content(self) -> None:
        store = SegmentStore()
        store.add("React | Vue <script>", "React 和 Vue")
        snapshot = store.snapshot()

        markdown = render_markdown(snapshot)
        html = render_html(snapshot)

        self.assertIn("React \\| Vue <script>", markdown)
        self.assertIn("React | Vue &lt;script&gt;", html)
        self.assertNotIn("<script>", html)


if __name__ == "__main__":
    unittest.main()
