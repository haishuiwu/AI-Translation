from __future__ import annotations

import unittest
from types import SimpleNamespace

from src.siminterp.dictionary import TranslationTerminology
from src.siminterp.events import STATUS_FINAL, STATUS_PARTIAL
from src.siminterp.segments import SegmentStore
from src.siminterp.translation.openai_translator import OpenAITranslator


class FakeChatCompletions:
    def __init__(self) -> None:
        self.last_kwargs = {}

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        return iter(
            [
                {"choices": [{"delta": {"content": "你"}}]},
                {"choices": [{"delta": {"content": "好"}}]},
            ]
        )


class FakeStreamingClient:
    def __init__(self) -> None:
        self.completions = FakeChatCompletions()
        self.chat = SimpleNamespace(completions=self.completions)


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
            "en",
        )

        self.assertIn("Source Language: English", prompt)
        self.assertIn("Target Language: Chinese", prompt)
        self.assertIn("Terminology Rules", prompt)
        self.assertIn("API => 应用程序接口", prompt)
        self.assertIn("Preserve: React", prompt)
        self.assertIn("frontend technical talk", prompt)

    def test_translation_prompt_marks_final_context_and_merge_candidates(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
        )

        prompt = translator._build_prompt(
            "and",
            "zh",
            ["上一条稳定译文"],
            "technical talk",
            "en",
            translation_status=STATUS_FINAL,
            merge_candidates=["Previous source"],
        )

        self.assertIn("Translation Mode: final stable translation", prompt)
        self.assertIn("Previous Stable Context: 上一条稳定译文", prompt)
        self.assertIn("Merge Candidates: Previous source", prompt)

    def test_translation_prompt_marks_partial_as_temporary(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
        )

        prompt = translator._build_prompt(
            "This is still changing",
            "zh",
            [],
            "",
            "en",
            translation_status=STATUS_PARTIAL,
        )

        self.assertIn("partial live transcript", prompt)
        self.assertIn("Partial Transcript: This is still changing", prompt)
        self.assertNotIn("Previous Stable Context", prompt)

    def test_translation_prompt_supports_auto_detected_source_language(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
            source_language="auto",
        )

        prompt = translator._build_prompt("Bonjour tout le monde.", "zh", [], "conference")

        self.assertIn("Source Language: the detected source language", prompt)
        self.assertIn("Target Language: Chinese", prompt)
        self.assertIn("infer it from the sentence", prompt)

    def test_translate_stream_uses_chat_completion_stream(self) -> None:
        client = FakeStreamingClient()
        translator = OpenAITranslator(
            client=client,  # type: ignore[arg-type]
            model="qwen-plus",
        )

        translated = "".join(
            translator.translate_stream(
                "hello",
                "zh",
                [],
                "",
                "en",
                translation_status=STATUS_PARTIAL,
            )
        )

        self.assertEqual(translated, "你好")
        self.assertTrue(client.completions.last_kwargs["stream"])
        self.assertEqual(client.completions.last_kwargs["model"], "qwen-plus")

    def test_partial_translation_uses_partial_model_and_compact_system_prompt(self) -> None:
        client = FakeStreamingClient()
        translator = OpenAITranslator(
            client=client,  # type: ignore[arg-type]
            model="qwen-plus",
            partial_model="qwen-turbo",
        )

        "".join(
            translator.translate_stream(
                "hello",
                "zh",
                [],
                "",
                "en",
                translation_status=STATUS_PARTIAL,
            )
        )

        self.assertEqual(client.completions.last_kwargs["model"], "qwen-turbo")
        system_message = client.completions.last_kwargs["messages"][0]["content"]
        self.assertIn("low-latency", system_message)

        "".join(
            translator.translate_stream(
                "hello",
                "zh",
                [],
                "",
                "en",
                translation_status=STATUS_FINAL,
            )
        )

        self.assertEqual(client.completions.last_kwargs["model"], "qwen-plus")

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

        prompt = translator._build_source_revision_prompt([segment], [], "technical talk", "en")

        self.assertIn("Source Language: English", prompt)
        self.assertIn("Expected Terminology", prompt)
        self.assertIn("Preserve: Docker Compose", prompt)
        self.assertIn("reason", prompt)
        self.assertIn("recognition correction", prompt)

    def test_translation_revision_prompt_requests_revision_reason(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
        )
        segment = type(
            "Segment",
            (),
            {
                "segment_id": "seg_000001",
                "source_text": "Kubernetes",
                "translated_text": "库伯内特斯",
                "status": "translated",
            },
        )()

        prompt = translator._build_revision_prompt([segment], "zh", [], "technical talk", "en")

        self.assertIn("segment_id, source_text, translated_text, changed, reason", prompt)
        self.assertIn("briefly explain the correction", prompt)

    def test_session_recap_prompt_requests_v14_recap_sections(self) -> None:
        translator = OpenAITranslator(
            client=object(),  # type: ignore[arg-type]
            model="qwen-plus",
            scenario_preset="course",
        )
        store = SegmentStore()
        store.add("Kubernetes schedules containers.", "Kubernetes 会调度容器。")

        prompt = translator._build_session_recap_prompt(store.snapshot(), "zh", "cloud native course")

        self.assertIn("会议/课程摘要", prompt)
        self.assertIn("关键知识点", prompt)
        self.assertIn("专有名词列表", prompt)
        self.assertIn("待办事项", prompt)
        self.assertIn("重要时间点", prompt)
        self.assertIn("Kubernetes 会调度容器。", prompt)
        self.assertIn("cloud native course", prompt)


if __name__ == "__main__":
    unittest.main()
