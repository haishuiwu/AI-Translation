from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Sequence

from .segments import Segment, SegmentStore

if TYPE_CHECKING:
    from .translation.openai_translator import OpenAITranslator


class CorrectionParseError(ValueError):
    pass


@dataclass(slots=True)
class CorrectionEngine:
    translator: "OpenAITranslator"
    window: int = 3

    def correct_recent(
        self,
        store: SegmentStore,
        *,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
    ) -> list[Segment]:
        recent = store.mutable_recent(self.window)
        if len(recent) < 2:
            store.finalize_older_than_recent(self.window)
            return []

        raw_response = self.translator.request_segment_revisions(
            segments=recent,
            target_language=target_language,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
        )
        revisions = parse_revision_payload(raw_response, allowed_ids={segment.segment_id for segment in recent})
        changed = store.apply_revisions(revisions)
        store.finalize_older_than_recent(self.window)
        return changed


def parse_revision_payload(raw_response: str, allowed_ids: set[str]) -> list[dict[str, str | bool]]:
    data = _load_json_payload(raw_response)
    if isinstance(data, dict):
        data = data.get("segments", data.get("revisions", []))
    if not isinstance(data, list):
        raise CorrectionParseError("Correction response must be a JSON array.")

    revisions: list[dict[str, str | bool]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        segment_id = str(item.get("segment_id", "")).strip()
        if segment_id not in allowed_ids:
            continue
        revisions.append(
            {
                "segment_id": segment_id,
                "source_text": str(item.get("source_text", "")).strip(),
                "translated_text": str(item.get("translated_text", "")).strip(),
                "changed": bool(item.get("changed", False)),
                "reason": str(item.get("reason", "")).strip(),
            }
        )
    return revisions


def _load_json_payload(raw_response: str) -> Any:
    text = (raw_response or "").strip()
    if not text:
        raise CorrectionParseError("Correction response is empty.")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    start = min((idx for idx in (text.find("["), text.find("{")) if idx >= 0), default=-1)
    end = max(text.rfind("]"), text.rfind("}"))
    if start < 0 or end < start:
        raise CorrectionParseError("Correction response does not contain JSON.")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise CorrectionParseError(f"Correction JSON parse failed: {exc}") from exc
