from __future__ import annotations

import unittest

from src.siminterp.events import STABILITY_STABLE, STABILITY_STABILIZING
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

    def test_source_only_entry_renders_before_translation_arrives(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update("seg_000001", "hello wor", "", "partial")

        entries = buffer.entries()
        rendered = buffer.render(show_source=True)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].source_text, "hello wor")
        self.assertEqual(entries[0].translated_text, "")
        self.assertIn("hello wor", rendered)
        self.assertNotIn("[临时]", rendered)

        buffer.update("seg_000001", "hello world", "你好，世界", "final", version=2)

        entries = buffer.entries()
        rendered = buffer.render(show_source=True)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].source_text, "hello world")
        self.assertEqual(entries[0].translated_text, "你好，世界")
        self.assertIn("hello world", rendered)
        self.assertIn("你好，世界", rendered)

    def test_source_only_final_update_preserves_existing_translation(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update("seg_000001", "hello wor", "你好 wor", "partial")
        buffer.update("seg_000001", "hello world", "", "final", version=2)

        entries = buffer.entries()
        self.assertEqual(entries[0].source_text, "hello world")
        self.assertEqual(entries[0].translated_text, "你好 wor")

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

    def test_render_can_hide_stability_markers_without_losing_roles(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update("seg_000001", "hello wor", "你好 wor", "partial")
        buffer.update("seg_000001", "hello world", "你好，世界。", "revised")

        lines = buffer.render_lines(show_stability=False)

        self.assertEqual(lines[0].role, "revised")
        self.assertEqual(lines[0].text, "你好，世界。")
        self.assertNotIn("[已修正]", lines[0].text)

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

    def test_recent_partial_does_not_push_out_stable_translations(self) -> None:
        buffer = SubtitleBuffer(max_lines=3, line_char_limit=12)
        buffer.append("seg_1", "source one", "稳定译文一", "final")
        buffer.append("seg_2", "source two", "稳定译文二", "final")
        buffer.update(
            "seg_3",
            "partial source",
            "这是一个很长很长很长的临时译文会被截短",
            "partial",
        )

        lines = buffer.render_recent_lines(show_source=False)
        text_lines = [line for line in lines if line.text and line.role != "spacer"]

        self.assertLessEqual(len(text_lines), 3)
        self.assertIn("稳定译文一", [line.text for line in text_lines])
        self.assertIn("稳定译文二", [line.text for line in text_lines])
        self.assertEqual(text_lines[-1].role, "unstable")
        self.assertTrue(text_lines[-1].text.startswith("[临时]"))

    def test_bilingual_recent_partial_keeps_translation_when_trimmed(self) -> None:
        buffer = SubtitleBuffer(max_lines=3, line_char_limit=12)
        buffer.append("seg_1", "source one", "稳定译文一", "final")
        buffer.append("seg_2", "source two", "稳定译文二", "final")
        buffer.update(
            "seg_3",
            "partial source should be lower priority",
            "这是一个很长很长很长的临时译文",
            "partial",
        )

        lines = buffer.render_recent_lines(show_source=True)
        text_lines = [line for line in lines if line.text and line.role != "spacer"]

        self.assertLessEqual(len(text_lines), 6)
        self.assertTrue(any(line.role == "unstable" and line.text.startswith("[临时]") for line in text_lines))

    def test_recent_lines_wrap_long_text_to_configured_limit(self) -> None:
        buffer = SubtitleBuffer(max_lines=3, line_char_limit=10)
        buffer.append("seg_1", "source one", "abcdefghij klmnopqrst uvwxyz", "final")

        text_lines = [line for line in buffer.render_recent_lines() if line.text]

        self.assertTrue(text_lines)
        self.assertTrue(all(len(line.text) <= buffer.line_char_limit for line in text_lines))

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

    def test_stale_version_update_does_not_override_newer_entry(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update("seg_1", "source final", "最终译文", "final", version=3)
        buffer.update("seg_1", "source old", "旧临时译文", "partial", version=2)

        entries = buffer.entries()
        rendered = buffer.render(show_source=True)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].version, 3)
        self.assertEqual(entries[0].source_text, "source final")
        self.assertEqual(entries[0].translated_text, "最终译文")
        self.assertNotIn("旧临时译文", rendered)

    def test_locked_entry_renders_marker_and_locked_role(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update(
            "seg_1",
            "source final",
            "最终译文",
            "final",
            version=2,
            stability=STABILITY_STABLE,
            locked=True,
        )

        entries = buffer.entries()
        lines = buffer.render_lines()
        self.assertTrue(entries[0].locked)
        self.assertEqual(entries[0].stability, STABILITY_STABLE)
        self.assertEqual(lines[0].role, "locked")
        self.assertIn("[已锁定] 最终译文", lines[0].text)

    def test_bookmarked_entry_renders_marker_and_preserves_note(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update(
            "seg_1",
            "source final",
            "最终译文",
            "final",
            version=2,
            stability=STABILITY_STABLE,
            bookmark=True,
            bookmark_note="review this",
        )

        entries = buffer.entries()
        lines = buffer.render_lines()
        self.assertTrue(entries[0].bookmark)
        self.assertEqual(entries[0].bookmark_note, "review this")
        self.assertEqual(lines[0].role, "bookmark")
        self.assertIn("[书签] 最终译文", lines[0].text)

    def test_locked_entry_ignores_plain_update_until_explicit_unlock(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)

        buffer.update(
            "seg_1",
            "source final",
            "最终译文",
            "final",
            version=3,
            stability=STABILITY_STABLE,
            locked=True,
        )
        buffer.update("seg_1", "source revised", "被覆盖的译文", "revised", version=4)

        entries = buffer.entries()
        self.assertEqual(entries[0].version, 3)
        self.assertEqual(entries[0].translated_text, "最终译文")
        self.assertTrue(entries[0].locked)

        buffer.update(
            "seg_1",
            "source revised",
            "解锁后译文",
            "revised",
            version=5,
            stability=STABILITY_STABILIZING,
            locked=False,
        )

        entries = buffer.entries()
        self.assertEqual(entries[0].version, 5)
        self.assertEqual(entries[0].translated_text, "解锁后译文")
        self.assertFalse(entries[0].locked)

    def test_clear_removes_locked_entries(self) -> None:
        buffer = SubtitleBuffer(max_lines=3)
        buffer.update("seg_1", "source final", "最终译文", "final", version=2, locked=True)

        buffer.clear()

        self.assertEqual(buffer.entries(), [])


if __name__ == "__main__":
    unittest.main()
