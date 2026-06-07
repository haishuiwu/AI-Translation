from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.siminterp.gui import SimInterpGUI
from src.siminterp.session_memory import NO_SESSION_EVIDENCE_ANSWER, build_session_qa_context
from src.siminterp.segments import SegmentStore
from src.siminterp.translation.openai_translator import OpenAITranslator


class FakeCompletions:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeClient:
    def __init__(self, content: str = "Kubernetes 调度容器。引用：seg_000001") -> None:
        self.completions = FakeCompletions(content)
        self.chat = SimpleNamespace(completions=self.completions)


class FakeQuestionVar:
    def __init__(self, value: str) -> None:
        self.value = value

    def get(self) -> str:
        return self.value


class SessionQATests(unittest.TestCase):
    def _snapshot(self):
        store = SegmentStore()
        first = store.add(
            "Kubernetes schedules containers.",
            "Kubernetes 会调度容器。",
            start_ms=100,
            end_ms=1200,
        )
        second = store.add("Docker Compose works locally.", "Docker Compose 可以在本地工作。")
        store.set_bookmark(second.segment_id, "review local deployment")
        store.apply_revisions(
            [
                {
                    "segment_id": first.segment_id,
                    "source_text": "Kubernetes schedules containers.",
                    "translated_text": "Kubernetes 会调度容器。",
                    "changed": True,
                    "reason": "confirmed terminology",
                }
            ]
        )
        return store.snapshot(), first.segment_id, second.segment_id

    def test_session_qa_context_contains_grounding_rows(self) -> None:
        snapshot, first_id, second_id = self._snapshot()

        context = build_session_qa_context(snapshot, "What schedules containers?")

        self.assertEqual(context.question, "What schedules containers?")
        self.assertEqual([segment.segment_id for segment in context.segments], [first_id, second_id])
        self.assertEqual(context.rows[0]["segment_id"], first_id)
        self.assertEqual(context.rows[0]["time"], "00:00.100-00:01.200")
        self.assertIn("revision_history", context.rows[0])
        self.assertTrue(context.rows[1]["bookmark"])
        self.assertEqual(context.rows[1]["bookmark_note"], "review local deployment")

    def test_session_qa_context_uses_matching_excerpt_when_limited(self) -> None:
        snapshot, _first_id, second_id = self._snapshot()

        context = build_session_qa_context(snapshot, "local deployment", max_segments=1)

        self.assertEqual([segment.segment_id for segment in context.segments], [second_id])
        self.assertEqual(len(context.rows), 1)

    def test_session_qa_prompt_requires_grounded_answer_and_citations(self) -> None:
        snapshot, first_id, _second_id = self._snapshot()
        translator = OpenAITranslator(client=object(), model="qwen-plus")  # type: ignore[arg-type]

        prompt = translator._build_session_qa_prompt(
            snapshot,
            "What does Kubernetes do?",
            "zh",
            "cloud native course",
        )

        self.assertIn("using ONLY the current live interpretation session records", prompt)
        self.assertIn(NO_SESSION_EVIDENCE_ANSWER, prompt)
        self.assertIn("cite the relevant segment_id or time", prompt)
        self.assertIn(first_id, prompt)
        self.assertIn("Kubernetes 会调度容器。", prompt)
        self.assertIn("cloud native course", prompt)

    def test_session_qa_rejects_empty_or_blank_questions_before_api_call(self) -> None:
        translator = OpenAITranslator(client=FakeClient(), model="qwen-plus")

        with self.assertRaisesRegex(ValueError, "没有可问答"):
            translator.answer_session_question(SegmentStore().snapshot(), "anything", "zh", "")
        with self.assertRaisesRegex(ValueError, "问题不能为空"):
            translator.answer_session_question(self._snapshot()[0], "   ", "zh", "")

        self.assertEqual(translator.client.completions.calls, [])

    def test_answer_session_question_uses_dedicated_qa_prompt(self) -> None:
        snapshot, first_id, _second_id = self._snapshot()
        client = FakeClient()
        translator = OpenAITranslator(client=client, model="qwen-plus")

        answer = translator.answer_session_question(snapshot, "What schedules containers?", "zh", "course")

        self.assertEqual(answer, "Kubernetes 调度容器。引用：seg_000001")
        self.assertEqual(len(client.completions.calls), 1)
        call = client.completions.calls[0]
        self.assertEqual(call["temperature"], 0.0)
        self.assertIn("Ground every answer", call["messages"][0]["content"])
        self.assertIn("Current Session Records", call["messages"][1]["content"])
        self.assertIn(first_id, call["messages"][1]["content"])

    def test_gui_empty_session_question_is_blocked_before_worker(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui._is_answering_session_question = False
        gui.session_question_var = FakeQuestionVar("What happened?")
        gui._current_session_snapshot = lambda: SegmentStore().snapshot()

        with patch("src.siminterp.gui.messagebox.showinfo") as showinfo:
            gui.ask_session_question()

        showinfo.assert_called_once_with("提示", "当前没有可问答的会话记录。")

    def test_gui_session_qa_can_be_disabled_by_config(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(session_qa_enabled=False)
        gui._is_answering_session_question = False

        with patch("src.siminterp.gui.messagebox.showinfo") as showinfo:
            gui.ask_session_question()

        showinfo.assert_called_once_with("提示", "会话问答已在配置中关闭。")


if __name__ == "__main__":
    unittest.main()
