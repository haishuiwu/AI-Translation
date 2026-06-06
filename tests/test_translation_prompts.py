from __future__ import annotations

import unittest

from src.siminterp.dictionary import TranslationTerminology
from src.siminterp.translation.openai_translator import OpenAITranslator


class TranslationPromptTests(unittest.TestCase):
    def test_translation_prompt_includes_terminology_rules(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
            scenario_preset="technical",
            terminology=TranslationTerminology(
                mappings={"API": "应用程序接口"},
                preserve_terms=["React"],
            ),
        )

        prompt = translator._build_prompt(
            "React exposes an API.",
            "zh",
            ["上一句"],
            "frontend technical talk",
        )

        self.assertIn("Terminology Rules", prompt)
        self.assertIn("API => 应用程序接口", prompt)
        self.assertIn("Preserve: React", prompt)
        self.assertIn("frontend technical talk", prompt)

    def test_system_prompt_reflects_scenario_style(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
            scenario_preset="fast",
        )

        system_prompt = translator._translation_system_prompt()

        self.assertIn("极速模式", system_prompt)
        self.assertIn("short and fast", system_prompt)

    def test_source_revision_prompt_includes_expected_terminology(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
            terminology=TranslationTerminology(preserve_terms=["Docker Compose"]),
        )
        segment = type(
            "Segment",
            (),
            {
                "segment_id": "seg_000001",
                "source_text": "doctor compose",
                "translated_text": "医生组成",
                "status": "translated",
            },
        )()

        prompt = translator._build_source_revision_prompt([segment], [], "technical talk")

        self.assertIn("Expected Terminology", prompt)
        self.assertIn("Preserve: Docker Compose", prompt)


if __name__ == "__main__":
    unittest.main()
