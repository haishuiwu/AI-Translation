from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Sequence

from openai import OpenAI

from ..dictionary import TranslationTerminology, format_terminology_for_prompt
from ..events import STATUS_FINAL, STATUS_PARTIAL
from ..languages import language_prompt_name
from ..openai_models import RESPONSES_ONLY_MODELS
from ..scenario_presets import scenario_values
from ..session_memory import NO_SESSION_EVIDENCE_ANSWER, build_session_qa_context


@dataclass(slots=True)
class OpenAITranslator:
    client: OpenAI
    model: str
    partial_model: str = ""
    temperature: float = 0.0
    scenario_preset: str = "general"
    terminology: TranslationTerminology = field(default_factory=TranslationTerminology)
    source_language: str = "en"

    def translate(
        self,
        sentence: str,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates: Sequence[str] = (),
    ) -> str:
        user_prompt = self._build_prompt(
            sentence,
            target_language,
            previous_chunks,
            topic,
            source_language,
            translation_status=translation_status,
            merge_candidates=merge_candidates,
        )
        model = self._translation_model_for_status(translation_status)
        system_prompt = self._translation_system_prompt_for_status(translation_status)
        if model in RESPONSES_ONLY_MODELS:
            return self._translate_with_responses(user_prompt, model=model, system_prompt=system_prompt)
        return self._translate_with_chat_completions(user_prompt, model=model, system_prompt=system_prompt)

    def translate_stream(
        self,
        sentence: str,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates: Sequence[str] = (),
    ) -> Iterator[str]:
        user_prompt = self._build_prompt(
            sentence,
            target_language,
            previous_chunks,
            topic,
            source_language,
            translation_status=translation_status,
            merge_candidates=merge_candidates,
        )
        model = self._translation_model_for_status(translation_status)
        system_prompt = self._translation_system_prompt_for_status(translation_status)
        if model in RESPONSES_ONLY_MODELS:
            yield from self._translate_stream_with_responses(user_prompt, model=model, system_prompt=system_prompt)
        else:
            yield from self._translate_stream_with_chat_completions(user_prompt, model=model, system_prompt=system_prompt)

    def request_segment_revisions(
        self,
        segments: Sequence[Any],
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
    ) -> str:
        user_prompt = self._build_revision_prompt(segments, target_language, previous_chunks, topic, source_language)
        if self.model in RESPONSES_ONLY_MODELS:
            return self._request_revisions_with_responses(user_prompt)
        return self._request_revisions_with_chat_completions(user_prompt)

    def request_source_revisions(
        self,
        segments: Sequence[Any],
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
    ) -> str:
        user_prompt = self._build_source_revision_prompt(segments, previous_chunks, topic, source_language)
        if self.model in RESPONSES_ONLY_MODELS:
            return self._request_revisions_with_responses(user_prompt)
        return self._request_revisions_with_chat_completions(user_prompt)

    def generate_session_recap(
        self,
        snapshot: Any,
        target_language: str,
        topic: str,
    ) -> str:
        user_prompt = self._build_session_recap_prompt(snapshot, target_language, topic)
        if self.model in RESPONSES_ONLY_MODELS:
            return self._generate_recap_with_responses(user_prompt)
        return self._generate_recap_with_chat_completions(user_prompt)

    def answer_session_question(
        self,
        snapshot: Any,
        question: str,
        target_language: str,
        topic: str,
    ) -> str:
        user_prompt = self._build_session_qa_prompt(snapshot, question, target_language, topic)
        if self.model in RESPONSES_ONLY_MODELS:
            return self._answer_session_question_with_responses(user_prompt)
        return self._answer_session_question_with_chat_completions(user_prompt)

    def _build_prompt(
        self,
        sentence: str,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates: Sequence[str] = (),
    ) -> str:
        if translation_status == STATUS_PARTIAL:
            return self._build_partial_prompt(sentence, target_language, topic, source_language)
        previous_context = "\n".join(chunk for chunk in previous_chunks if chunk).strip()
        if not previous_context:
            previous_context = "None"
        merge_context = "\n".join(chunk for chunk in merge_candidates if chunk).strip() or "None"
        topic_line = topic or "General conversation"
        terminology_rules = format_terminology_for_prompt(self.terminology)
        source_name = language_prompt_name(source_language or self.source_language)
        target_name = language_prompt_name(target_language)
        mode = _translation_mode_label(translation_status)
        return (
            "Translate the following sentence from {source_language} into {target_language}. "
            "If the source language is automatic detection, infer it from the sentence. "
            "Translation Mode tells you whether this is a temporary partial translation or a final stable translation. "
            "For final stable translation, use Previous Stable Context for continuity. "
            "If Merge Candidates are provided, use them only to understand whether this short source fragment continues the previous idea. "
            "You must output ONLY the translation. Do not include any notes, explanations, or the original text.\n\n"
            "Translation Mode: {mode}\n"
            "Source Language: {source_language}\n"
            "Target Language: {target_language}\n"
            "Sentence: {sentence}\n"
            "Previous Stable Context: {previous}\n"
            "Merge Candidates: {merge_candidates}\n"
            "Topic: {topic}\n"
            "Terminology Rules:\n{terminology}"
        ).format(
            mode=mode,
            source_language=source_name,
            target_language=target_name,
            sentence=sentence,
            previous=previous_context,
            merge_candidates=merge_context,
            topic=topic_line,
            terminology=terminology_rules,
        )

    def _build_partial_prompt(
        self,
        sentence: str,
        target_language: str,
        topic: str,
        source_language: str = "",
    ) -> str:
        source_name = language_prompt_name(source_language or self.source_language)
        target_name = language_prompt_name(target_language)
        topic_line = topic or "live speech"
        return (
            "Translate this partial live transcript from {source_language} into {target_language}. "
            "It may be incomplete or revised soon. Output ONLY the current best translation. "
            "Do not add explanations. Preserve product names, API names, and code terms.\n\n"
            "Source Language: {source_language}\n"
            "Target Language: {target_language}\n"
            "Partial Transcript: {sentence}\n"
            "Topic: {topic}"
        ).format(
            source_language=source_name,
            target_language=target_name,
            sentence=sentence,
            topic=topic_line,
        )

    def _build_revision_prompt(
        self,
        segments: Sequence[Any],
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
    ) -> str:
        previous_context = "\n".join(chunk for chunk in previous_chunks if chunk).strip() or "None"
        topic_line = topic or "General conversation"
        terminology_rules = format_terminology_for_prompt(self.terminology)
        source_name = language_prompt_name(source_language or self.source_language)
        target_name = language_prompt_name(target_language)
        rows = []
        for segment in segments:
            rows.append(
                {
                    "segment_id": getattr(segment, "segment_id", ""),
                    "source_text": getattr(segment, "source_text", ""),
                    "translated_text": getattr(segment, "translated_text", ""),
                    "status": getattr(segment, "status", ""),
                }
            )
        return (
            "Review the recent live interpretation segments below and correct only clear recognition "
            "or translation errors using the available context. Keep accurate segments unchanged. "
            "The source language is {source_language}; translate into {target_language}. "
            "Return ONLY a JSON array. Each item must have exactly these keys: "
            "segment_id, source_text, translated_text, changed, reason. "
            "Use changed=false and reason=\"\" for unchanged segments. "
            "For changed segments, reason must briefly explain the correction. "
            "Do not include markdown, comments, explanations, or extra keys.\n\n"
            "Source Language: {source_language}\n"
            "Target Language: {target_language}\n"
            "Recent Segments: {segments}\n"
            "Previous Stable Context: {previous}\n"
            "Topic: {topic}\n"
            "Terminology Rules:\n{terminology}"
        ).format(
            source_language=source_name,
            target_language=target_name,
            segments=json.dumps(rows, ensure_ascii=False),
            previous=previous_context,
            topic=topic_line,
            terminology=terminology_rules,
        )

    def _build_source_revision_prompt(
        self,
        segments: Sequence[Any],
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
    ) -> str:
        previous_context = "\n".join(chunk for chunk in previous_chunks if chunk).strip() or "None"
        topic_line = topic or "General conversation"
        terminology_rules = format_terminology_for_prompt(self.terminology)
        source_name = language_prompt_name(source_language or self.source_language)
        rows = []
        for segment in segments:
            rows.append(
                {
                    "segment_id": getattr(segment, "segment_id", ""),
                    "source_text": getattr(segment, "source_text", ""),
                    "translated_text": getattr(segment, "translated_text", ""),
                    "status": getattr(segment, "status", ""),
                }
            )
        return (
            "Review the recent ASR transcript segments below and correct only clear speech recognition "
            "errors in source_text. Do not translate. Preserve the original language and speaker intent. "
            "The expected source language is {source_language}. "
            "Keep accurate source_text unchanged. Return ONLY a JSON array. Each item must have exactly "
            "these keys: segment_id, source_text, changed, reason. "
            "Use changed=false and reason=\"\" for unchanged segments. "
            "For changed segments, reason must briefly explain the recognition correction. "
            "Do not include markdown, comments, explanations, or extra keys.\n\n"
            "Source Language: {source_language}\n"
            "Recent Segments: {segments}\n"
            "Previous Translation Context: {previous}\n"
            "Topic: {topic}\n"
            "Expected Terminology:\n{terminology}"
        ).format(
            source_language=source_name,
            segments=json.dumps(rows, ensure_ascii=False),
            previous=previous_context,
            topic=topic_line,
            terminology=terminology_rules,
        )

    def _build_session_recap_prompt(self, snapshot: Any, target_language: str, topic: str) -> str:
        topic_line = topic or "General live interpretation session"
        rows = []
        for segment in getattr(snapshot, "segments", ()):
            if getattr(segment, "status", "") == "partial":
                continue
            rows.append(
                {
                    "segment_id": getattr(segment, "segment_id", ""),
                    "source_text": getattr(segment, "source_text", ""),
                    "translated_text": getattr(segment, "translated_text", ""),
                    "status": getattr(segment, "status", ""),
                }
            )
        return (
            "Create a concise post-session recap in {language} from the live interpretation records below. "
            "Use the current session only. Include these sections with clear headings: "
            "会议/课程摘要, 关键知识点, 专有名词列表, 待办事项, 重要时间点. "
            "If a section has no clear evidence, write 无. Do not invent details.\n\n"
            "Topic: {topic}\n"
            "Session Segments: {segments}"
        ).format(
            language=target_language,
            topic=topic_line,
            segments=json.dumps(rows, ensure_ascii=False),
        )

    def _build_session_qa_prompt(self, snapshot: Any, question: str, target_language: str, topic: str) -> str:
        context = build_session_qa_context(snapshot, question)
        if not context.question:
            raise ValueError("问题不能为空。")
        if context.is_empty:
            raise ValueError("当前会话中没有可问答的记录。")
        target_name = language_prompt_name(target_language)
        topic_line = topic or "General live interpretation session"
        return (
            "Answer the user's question in {language} using ONLY the current live interpretation "
            "session records below. Do not use outside knowledge, assumptions, or general background "
            "that is not supported by these records. If the records do not contain clear evidence, "
            "answer exactly: {no_evidence_answer}\n"
            "When evidence is available, cite the relevant segment_id or time in the answer. "
            "Keep the answer concise and faithful to the session.\n\n"
            "Topic: {topic}\n"
            "Question: {question}\n"
            "Current Session Records: {segments}"
        ).format(
            language=target_name,
            no_evidence_answer=NO_SESSION_EVIDENCE_ANSWER,
            topic=topic_line,
            question=context.question,
            segments=json.dumps(context.rows, ensure_ascii=False),
        )

    def _translation_system_prompt(self) -> str:
        scenario = scenario_values(self.scenario_preset)
        return (
            "You are a professional simultaneous interpreter. "
            "Support multilingual source speech and follow the requested source and target languages. "
            "Focus on faithful, natural-sounding translations and maintain tone. "
            f"Scenario: {scenario.label}. {scenario.translation_style} "
            "Follow terminology rules exactly. Output ONLY the translation."
        )

    def _partial_translation_system_prompt(self) -> str:
        return (
            "You are a low-latency live subtitle translator. "
            "Translate incomplete speech quickly and output only the translation."
        )

    def _translation_system_prompt_for_status(self, status: str) -> str:
        if status == STATUS_PARTIAL:
            return self._partial_translation_system_prompt()
        return self._translation_system_prompt()

    def _translation_model_for_status(self, status: str) -> str:
        if status == STATUS_PARTIAL and self.partial_model.strip():
            return self.partial_model.strip()
        return self.model

    def _revision_system_prompt(self) -> str:
        scenario = scenario_values(self.scenario_preset)
        return (
            "You revise live interpretation subtitles. "
            f"Scenario: {scenario.label}. {scenario.translation_style} "
            "Follow terminology rules exactly. "
            "You must return only valid JSON arrays matching the requested schema."
        )

    def _recap_system_prompt(self) -> str:
        scenario = scenario_values(self.scenario_preset)
        return (
            "You summarize completed live interpretation sessions for study, meeting, and course review. "
            f"Scenario: {scenario.label}. "
            "Be faithful to the provided session records and do not add unsupported facts."
        )

    def _qa_system_prompt(self) -> str:
        scenario = scenario_values(self.scenario_preset)
        return (
            "You answer questions about a live interpretation session. "
            f"Scenario: {scenario.label}. "
            "Ground every answer in the provided session records. "
            f"If the records lack clear evidence, answer exactly: {NO_SESSION_EVIDENCE_ANSWER}"
        )

    def _translate_with_chat_completions(
        self,
        user_prompt: str,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
    ) -> str:
        response = self.client.chat.completions.create(
            model=model or self.model,
            temperature=self.temperature,
            messages=[
                {
                    "role": "system",
                    "content": system_prompt or self._translation_system_prompt(),
                },
                {"role": "user", "content": user_prompt},
            ],
        )
        return response.choices[0].message.content.strip()

    def _request_revisions_with_chat_completions(self, user_prompt: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0.0,
            messages=[
                {
                    "role": "system",
                    "content": self._revision_system_prompt(),
                },
                {"role": "user", "content": user_prompt},
            ],
        )
        return response.choices[0].message.content.strip()

    def _generate_recap_with_chat_completions(self, user_prompt: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0.0,
            messages=[
                {
                    "role": "system",
                    "content": self._recap_system_prompt(),
                },
                {"role": "user", "content": user_prompt},
            ],
        )
        return response.choices[0].message.content.strip()

    def _translate_stream_with_chat_completions(
        self,
        user_prompt: str,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
    ) -> Iterator[str]:
        stream = self.client.chat.completions.create(
            model=model or self.model,
            temperature=self.temperature,
            stream=True,
            messages=[
                {
                    "role": "system",
                    "content": system_prompt or self._translation_system_prompt(),
                },
                {"role": "user", "content": user_prompt},
            ],
        )
        for chunk in stream:
            text = self._extract_chat_stream_delta(chunk)
            if text:
                yield text

    def _answer_session_question_with_chat_completions(self, user_prompt: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0.0,
            messages=[
                {
                    "role": "system",
                    "content": self._qa_system_prompt(),
                },
                {"role": "user", "content": user_prompt},
            ],
        )
        return response.choices[0].message.content.strip()

    def _translate_with_responses(
        self,
        user_prompt: str,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
    ) -> str:
        response = self.client.responses.create(
            model=model or self.model,
            input=[
                {
                    "role": "system",
                    "content": [
                        {
                            "type": "input_text",
                            "text": system_prompt or self._translation_system_prompt(),
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": user_prompt,
                        }
                    ],
                },
            ],
        )
        return self._extract_response_text(response)

    def _request_revisions_with_responses(self, user_prompt: str) -> str:
        response = self.client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "system",
                    "content": [
                        {
                            "type": "input_text",
                            "text": self._revision_system_prompt(),
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": user_prompt,
                        }
                    ],
                },
            ],
        )
        return self._extract_response_text(response)

    def _generate_recap_with_responses(self, user_prompt: str) -> str:
        response = self.client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "system",
                    "content": [
                        {
                            "type": "input_text",
                            "text": self._recap_system_prompt(),
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": user_prompt,
                        }
                    ],
                },
            ],
        )
        return self._extract_response_text(response)

    def _translate_stream_with_responses(
        self,
        user_prompt: str,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
    ) -> Iterator[str]:
        stream = self.client.responses.create(
            model=model or self.model,
            stream=True,
            input=[
                {
                    "role": "system",
                    "content": [
                        {
                            "type": "input_text",
                            "text": system_prompt or self._translation_system_prompt(),
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": user_prompt,
                        }
                    ],
                },
            ],
        )
        for event in stream:
            text = self._extract_response_stream_delta(event)
            if text:
                yield text

    def _answer_session_question_with_responses(self, user_prompt: str) -> str:
        response = self.client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "system",
                    "content": [
                        {
                            "type": "input_text",
                            "text": self._qa_system_prompt(),
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": user_prompt,
                        }
                    ],
                },
            ],
        )
        return self._extract_response_text(response)

    def _extract_response_text(self, response: Any) -> str:
        output_text = getattr(response, "output_text", None)
        if isinstance(output_text, str) and output_text.strip():
            return output_text.strip()

        data: Any
        if hasattr(response, "model_dump"):
            data = response.model_dump()
        elif hasattr(response, "to_dict"):
            data = response.to_dict()
        else:
            data = response

        if isinstance(data, dict):
            collected: list[str] = []
            output_items = data.get("output")
            if isinstance(output_items, list):
                for item in output_items:
                    collected.extend(self._collect_text_blocks(item.get("content")))

            if not collected and "choices" in data:
                for choice in data.get("choices", []):
                    if isinstance(choice, dict):
                        message = choice.get("message")
                        if isinstance(message, dict):
                            text = message.get("content")
                            if isinstance(text, str) and text.strip():
                                collected.append(text.strip())

            if collected:
                return "\n".join(part.strip() for part in collected if part).strip()

        raise ValueError("No text content returned from OpenAI response.")

    @classmethod
    def _extract_chat_stream_delta(cls, chunk: Any) -> str:
        choices = cls._get_value(chunk, "choices", [])
        if not choices:
            return ""
        choice = choices[0]
        delta = cls._get_value(choice, "delta", {})
        return cls._text_from_content(cls._get_value(delta, "content", ""))

    @classmethod
    def _extract_response_stream_delta(cls, event: Any) -> str:
        event_type = str(cls._get_value(event, "type", "") or "")
        if event_type and event_type not in {
            "response.output_text.delta",
            "response.text.delta",
            "output_text.delta",
        }:
            return ""
        return cls._text_from_content(cls._get_value(event, "delta", ""))

    @staticmethod
    def _get_value(value: Any, key: str, default: Any = None) -> Any:
        if isinstance(value, dict):
            return value.get(key, default)
        return getattr(value, key, default)

    @classmethod
    def _text_from_content(cls, content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, dict):
            if isinstance(content.get("text"), str):
                return content["text"]
            return "".join(cls._text_from_content(item) for item in content.values())
        if isinstance(content, Iterable):
            return "".join(cls._text_from_content(item) for item in content)
        return ""

    @staticmethod
    def _collect_text_blocks(content: Any) -> list[str]:
        if content is None:
            return []
        if isinstance(content, str):
            return [content]
        if isinstance(content, dict):
            texts: list[str] = []
            if "text" in content and isinstance(content["text"], str):
                texts.append(content["text"])
            if "content" in content:
                texts.extend(OpenAITranslator._collect_text_blocks(content["content"]))
            return texts
        if isinstance(content, list):
            texts: list[str] = []
            for item in content:
                texts.extend(OpenAITranslator._collect_text_blocks(item))
            return texts
        return []


def _translation_mode_label(status: str) -> str:
    normalized = str(status or STATUS_FINAL).strip()
    if normalized == STATUS_FINAL:
        return "final stable translation"
    if normalized in {STATUS_PARTIAL, "translation_partial"}:
        return "temporary partial translation"
    return normalized
