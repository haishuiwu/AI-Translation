from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, List


@dataclass(slots=True)
class Segment:
    segment_id: str
    source_text: str
    translated_text: str
    status: str = "translated"
    revision_count: int = 0
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)


class SegmentStore:
    """Store transcript/translation segments and support bounded revisions."""

    def __init__(self) -> None:
        self._segments: list[Segment] = []
        self._next_id = 1

    def add(self, source_text: str, translated_text: str) -> Segment:
        segment = Segment(
            segment_id=f"seg_{self._next_id:06d}",
            source_text=source_text.strip(),
            translated_text=translated_text.strip(),
        )
        self._next_id += 1
        self._segments.append(segment)
        return segment

    def add_partial(self, source_text: str = "", translated_text: str = "") -> Segment:
        segment = self.add(source_text, translated_text)
        segment.status = "partial"
        return segment

    def upsert_partial(self, segment_id: str, source_text: str, translated_text: str) -> Segment:
        segment = self._find(segment_id)
        if segment is None:
            segment = self.add_partial(source_text, translated_text)
        else:
            segment.source_text = source_text.strip()
            segment.translated_text = translated_text.strip()
            segment.status = "partial"
            segment.updated_at = datetime.now()
        return segment

    def finalize(self, segment_id: str, source_text: str, translated_text: str) -> Segment:
        segment = self._find(segment_id)
        if segment is None:
            segment = self.add(source_text, translated_text)
        else:
            segment.source_text = source_text.strip()
            segment.translated_text = translated_text.strip()
            segment.updated_at = datetime.now()
        segment.status = "translated"
        return segment

    def clear(self) -> None:
        self._segments.clear()
        self._next_id = 1

    def entries(self) -> List[Segment]:
        return list(self._segments)

    def mutable_recent(self, window: int) -> List[Segment]:
        window = max(1, int(window))
        return [
            segment
            for segment in self._segments[-window:]
            if segment.status not in {"final", "partial"}
        ]

    def finalize_older_than_recent(self, window: int) -> None:
        window = max(1, int(window))
        if len(self._segments) <= window:
            return
        for segment in self._segments[:-window]:
            if segment.status != "final":
                segment.status = "final"
                segment.updated_at = datetime.now()

    def apply_revisions(self, revisions: Iterable[dict[str, str | bool]]) -> List[Segment]:
        changed: list[Segment] = []
        by_id = {segment.segment_id: segment for segment in self._segments}
        for revision in revisions:
            segment_id = str(revision.get("segment_id", "")).strip()
            segment = by_id.get(segment_id)
            if segment is None or segment.status == "final":
                continue

            source_text = str(revision.get("source_text", segment.source_text)).strip()
            translated_text = str(revision.get("translated_text", segment.translated_text)).strip()
            if not translated_text:
                continue

            has_changed = (
                source_text != segment.source_text
                or translated_text != segment.translated_text
                or bool(revision.get("changed", False))
            )
            if not has_changed:
                continue

            segment.source_text = source_text or segment.source_text
            segment.translated_text = translated_text
            segment.status = "revised"
            segment.revision_count += 1
            segment.updated_at = datetime.now()
            changed.append(segment)
        return changed

    def apply_source_revisions(
        self,
        revisions: Iterable[dict[str, str | bool]],
        *,
        max_revisions: int = 2,
    ) -> List[Segment]:
        changed: list[Segment] = []
        by_id = {segment.segment_id: segment for segment in self._segments}
        max_revisions = max(1, int(max_revisions))
        for revision in revisions:
            segment_id = str(revision.get("segment_id", "")).strip()
            segment = by_id.get(segment_id)
            if segment is None or segment.status == "final":
                continue
            if segment.revision_count >= max_revisions:
                continue

            source_text = str(revision.get("source_text", segment.source_text)).strip()
            if not source_text or source_text == segment.source_text:
                continue

            segment.source_text = source_text
            segment.status = "revised"
            segment.revision_count += 1
            segment.updated_at = datetime.now()
            changed.append(segment)
        return changed

    def _find(self, segment_id: str) -> Segment | None:
        segment_id = segment_id.strip()
        for segment in self._segments:
            if segment.segment_id == segment_id:
                return segment
        return None
