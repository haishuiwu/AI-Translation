from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.siminterp.dictionary import (
    append_terminology_entry,
    detect_terminology_hits,
    format_terminology_for_prompt,
    load_dictionary,
    load_terminology,
    terminology_source_terms,
)


class TerminologyTests(unittest.TestCase):
    def test_load_terminology_supports_mappings_and_preserve_terms(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "terms.txt"
            path.write_text(
                "\n".join(
                    [
                        "# comment",
                        "Kubernetes=Kubernetes",
                        "React",
                        "Docker Compose=",
                    ]
                ),
                encoding="utf-8",
            )

            terminology = load_terminology(path)
            dictionary = load_dictionary(path)

        self.assertEqual(terminology.mappings, {"Kubernetes": "Kubernetes"})
        self.assertEqual(terminology.preserve_terms, ["React", "Docker Compose"])
        self.assertEqual(dictionary, {"Kubernetes": "Kubernetes"})

    def test_terminology_prompt_and_source_terms_include_preserve_terms(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "terms.txt"
            path.write_text("API=应用程序接口\nReact\n", encoding="utf-8")

            terminology = load_terminology(path)

        prompt = format_terminology_for_prompt(terminology)
        self.assertIn("API => 应用程序接口", prompt)
        self.assertIn("Preserve: React", prompt)
        self.assertEqual(terminology_source_terms(terminology), ["API", "React"])

    def test_detect_terminology_hits_is_read_only_and_uses_source_or_translation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "terms.txt"
            path.write_text("API=应用程序接口\nDocker Compose\n", encoding="utf-8")
            terminology = load_terminology(path)

        source = "Docker Compose exposes an API."
        translated = "Docker Compose 暴露应用程序接口。"
        hits = detect_terminology_hits(source, translated, terminology)

        self.assertEqual([hit.term for hit in hits], ["API", "Docker Compose"])
        self.assertEqual(source, "Docker Compose exposes an API.")
        self.assertEqual(translated, "Docker Compose 暴露应用程序接口。")

    def test_append_terminology_entry_creates_file_and_skips_duplicate_terms(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "terms.txt"

            self.assertTrue(append_terminology_entry(path, "React"))
            self.assertFalse(append_terminology_entry(path, "react", "React"))

            terminology = load_terminology(path)

        self.assertEqual(terminology.preserve_terms, ["React"])
        self.assertEqual(terminology.mappings, {})


if __name__ == "__main__":
    unittest.main()
