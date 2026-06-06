from __future__ import annotations

import unittest

from src.siminterp.subtitles import SubtitleBuffer


class SubtitleBufferTests(unittest.TestCase):
    def test_update_replaces_existing_entry(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        buffer.append("seg_000001", "source one", "译文一")
        buffer.append("seg_000002", "source two", "译文二")

        buffer.update("seg_000001", "source corrected", "译文一修正", "revised")
        rendered = buffer.render(show_source=True)

        self.assertIn("source corrected", rendered)
        self.assertIn("[已修正] 译文一修正", rendered)
        self.assertNotIn("source one", rendered)

    def test_keeps_recent_lines_only(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        for index in range(5):
            buffer.append(f"seg_{index}", f"source {index}", f"译文{index}")

        entries = buffer.entries()

        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0].segment_id, "seg_2")
        self.assertEqual(entries[-1].segment_id, "seg_4")

    def test_partial_update_is_replaced_by_final_update(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update("seg_000001", "hello wor", "你好 wor", "partial")
        buffer.update("seg_000001", "hello world", "你好，世界", "final")

        entries = buffer.entries()
        rendered = buffer.render(show_source=True)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].status, "final")
        self.assertIn("你好，世界", rendered)
        self.assertNotIn("[临时]", rendered)

    def test_render_lines_preserve_status_roles(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update("seg_000001", "hello wor", "你好 wor", "partial")
        buffer.update("seg_000001", "hello world", "你好，世界", "final")
        buffer.update("seg_000001", "hello world", "你好，世界。", "revised")

        lines = buffer.render_lines(show_source=True)

        self.assertEqual(len(buffer.entries()), 1)
        self.assertEqual(lines[0].role, "source")
        self.assertEqual(lines[1].role, "revised")
        self.assertIn("[已修正]", lines[1].text)


if __name__ == "__main__":
    unittest.main()
