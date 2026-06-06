from __future__ import annotations

import unittest

from src.siminterp.revision_diff import build_inline_diff, changed_text


class RevisionDiffTests(unittest.TestCase):
    def test_inline_diff_marks_changed_before_and_after_chunks(self) -> None:
        diff = build_inline_diff("doctor compose is ready", "Docker Compose is ready")

        self.assertEqual(changed_text(diff.before), "doctor compose")
        self.assertEqual(changed_text(diff.after), "Docker Compose")
        self.assertIn(" is ready", "".join(chunk.text for chunk in diff.after if not chunk.changed))


if __name__ == "__main__":
    unittest.main()
