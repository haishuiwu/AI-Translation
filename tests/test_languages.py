from __future__ import annotations

import unittest

from src.siminterp.languages import (
    INPUT_LANGUAGE_CODES,
    asr_language_code,
    language_label,
    language_prompt_name,
    language_selection_label,
    language_selection_labels,
    normalize_language_code,
)


class LanguageConfigTests(unittest.TestCase):
    def test_input_languages_include_auto_and_competition_showcase_languages(self) -> None:
        self.assertEqual(INPUT_LANGUAGE_CODES, ("auto", "en", "ja", "ko", "fr", "es", "de"))
        self.assertIn("自动识别 (auto)", language_selection_labels(INPUT_LANGUAGE_CODES))
        self.assertIn("英语 (en)", language_selection_labels(INPUT_LANGUAGE_CODES))
        self.assertIn("日语 (ja)", language_selection_labels(INPUT_LANGUAGE_CODES))

    def test_language_helpers_normalize_labels_and_prepare_prompt_names(self) -> None:
        self.assertEqual(normalize_language_code("英语 (en)", default="auto"), "en")
        self.assertEqual(normalize_language_code("自动识别", default="en"), "auto")
        self.assertEqual(language_label("ko"), "韩语")
        self.assertEqual(language_prompt_name("es"), "Spanish")
        self.assertEqual(language_selection_label("de"), "德语 (de)")

    def test_auto_language_is_not_sent_as_asr_language_code(self) -> None:
        self.assertEqual(asr_language_code("auto"), "")
        self.assertEqual(asr_language_code("自动识别 (auto)"), "")
        self.assertEqual(asr_language_code("fr"), "fr")


if __name__ == "__main__":
    unittest.main()
