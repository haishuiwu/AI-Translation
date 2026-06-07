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

    def test_keeps_full_session_entries(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        for index in range(5):
            buffer.append(f"seg_{index}", f"source {index}", f"译文{index}")

        entries = buffer.entries()

        self.assertEqual(len(entries), 5)
        self.assertEqual(entries[0].segment_id, "seg_0")
        self.assertEqual(entries[-1].segment_id, "seg_4")

    def test_recent_entries_keep_floating_window_lightweight(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        for index in range(5):
            buffer.append(f"seg_{index}", f"source {index}", f"译文{index}")

        entries = buffer.recent_entries()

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

    def test_render_session_lines_are_not_limited_by_recent_line_count(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        for index in range(5):
            buffer.append(f"seg_{index}", f"source {index}", f"译文{index}")

        rendered = buffer.render(show_source=False)
        recent = buffer.render_recent(show_source=False)

        self.assertIn("译文0", rendered)
        self.assertIn("译文4", rendered)
        self.assertNotIn("译文0", recent)
        self.assertIn("译文4", recent)

    def test_set_max_lines_does_not_drop_session_entries(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        for index in range(5):
            buffer.append(f"seg_{index}", f"source {index}", f"译文{index}")

        buffer.set_max_lines(6)

        self.assertEqual(len(buffer.entries()), 5)
        self.assertEqual([entry.segment_id for entry in buffer.recent_entries()], [f"seg_{index}" for index in range(5)])

    def test_long_session_does_not_drop_stable_translations(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        for index in range(350):
            buffer.append(f"seg_{index:06d}", f"source {index}", f"译文{index}", "final")

        entries = buffer.session_entries()
        recent = buffer.recent_entries()

        self.assertEqual(len(entries), 350)
        self.assertEqual(buffer.stable_entry_count(), 350)
        self.assertEqual(entries[0].segment_id, "seg_000000")
        self.assertEqual(entries[-1].segment_id, "seg_000349")
        self.assertEqual([entry.segment_id for entry in recent], ["seg_000347", "seg_000348", "seg_000349"])

    def test_stable_entry_count_excludes_current_partial(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.append("seg_1", "source one", "译文一", "final")
        buffer.update("seg_2", "source partial", "临时译文", "partial")

        self.assertEqual(buffer.stable_entry_count(), 1)

        buffer.update("seg_2", "source two", "译文二", "final")

        self.assertEqual(buffer.stable_entry_count(), 2)


if __name__ == "__main__":
    unittest.main()
