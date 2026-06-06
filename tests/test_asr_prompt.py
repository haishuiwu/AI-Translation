from __future__ import annotations

import unittest

from src.siminterp.dictionary import build_asr_initial_prompt, source_terms


class ASRPromptTests(unittest.TestCase):
    def test_source_terms_deduplicates_and_limits_terms(self) -> None:
        terms = source_terms(
            {
                " Docker ": "Docker",
                "docker": "Docker",
                "Kubernetes": "Kubernetes",
                "React": "React",
            },
            limit=2,
        )

        self.assertEqual(terms, ["Docker", "Kubernetes"])

    def test_build_asr_initial_prompt_combines_user_topic_and_terms(self) -> None:
        prompt = build_asr_initial_prompt(
            user_prompt="Recognise product and cloud-native terms.",
            topic="English technical conference",
            terms=["Docker", "Kubernetes", "React"],
            max_chars=500,
        )

        self.assertIn("Recognise product and cloud-native terms.", prompt)
        self.assertIn("Context: English technical conference.", prompt)
        self.assertIn("Expected terminology: Docker, Kubernetes, React.", prompt)

    def test_build_asr_initial_prompt_respects_max_chars(self) -> None:
        prompt = build_asr_initial_prompt(
            user_prompt="A" * 100,
            terms=["Docker", "Kubernetes"],
            max_chars=20,
        )

        self.assertLessEqual(len(prompt), 20)


if __name__ == "__main__":
    unittest.main()
