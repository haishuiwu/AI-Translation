from __future__ import annotations

import unittest

from src.siminterp.revision_diff import (
    REVISION_MAJOR,
    REVISION_MINOR,
    build_inline_diff,
    changed_text,
    classify_revision_change,
    strongest_revision_impact,
)


class RevisionDiffTests(unittest.TestCase):
    def test_inline_diff_marks_changed_before_and_after_chunks(self) -> None:
        diff = build_inline_diff("doctor compose is ready", "Docker Compose is ready")

        self.assertEqual(changed_text(diff.before), "doctor compose")
        self.assertEqual(changed_text(diff.after), "Docker Compose")
        self.assertIn(" is ready", "".join(chunk.text for chunk in diff.after if not chunk.changed))

    def test_classify_revision_change_marks_small_insert_as_minor(self) -> None:
        impact = classify_revision_change("hello world", "hello, world")

        self.assertEqual(impact.level, REVISION_MINOR)
        self.assertFalse(impact.is_major)

    def test_classify_revision_change_marks_rewrite_as_major(self) -> None:
        impact = classify_revision_change(
            "service is ready",
            "deployment rolled back after the readiness probe failed",
        )

        self.assertEqual(impact.level, REVISION_MAJOR)
        self.assertTrue(impact.is_major)

    def test_classify_revision_change_accepts_configured_ratio_threshold(self) -> None:
        impact = classify_revision_change(
            "hello world",
            "hello there",
            major_ratio_threshold=0.2,
        )

        self.assertEqual(impact.level, REVISION_MAJOR)

    def test_strongest_revision_impact_uses_largest_changed_pair(self) -> None:
        impact = strongest_revision_impact(
            ("hello world", "hello, world"),
            ("service is ready", "deployment rolled back after the readiness probe failed"),
        )

        self.assertEqual(impact.level, REVISION_MAJOR)


if __name__ == "__main__":
    unittest.main()
