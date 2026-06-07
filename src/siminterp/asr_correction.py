from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

from .correction import CorrectionParseError, _load_json_payload
from .segments import Segment, SegmentStore

if TYPE_CHECKING:
    from .translation.openai_translator import OpenAITranslator


@dataclass(slots=True)
class ASRCorrectionEngine:
    translator: "OpenAITranslator"
    window: int = 3
    max_revisions: int = 2

    def correct_recent_sources(
        self,
        store: SegmentStore,
        *,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
    ) -> list[Segment]:
        recent = store.mutable_recent(self.window)
        if len(recent) < 2:
            return []

        raw_response = self.translator.request_source_revisions(
            segments=recent,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
        )
        revisions = parse_source_revision_payload(
            raw_response,
            allowed_ids={segment.segment_id for segment in recent},
        )
        return store.apply_source_revisions(revisions, max_revisions=self.max_revisions)


def parse_source_revision_payload(raw_response: str, allowed_ids: set[str]) -> list[dict[str, str | bool]]:
    data = _load_json_payload(raw_response)
    if isinstance(data, dict):
        data = data.get("segments", data.get("revisions", []))
    if not isinstance(data, list):
        raise CorrectionParseError("ASR correction response must be a JSON array.")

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
                "changed": bool(item.get("changed", False)),
                "reason": str(item.get("reason", "")).strip(),
            }
        )
    return revisions
