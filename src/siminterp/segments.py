from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, List


@dataclass(slots=True)
class RevisionRecord:
    segment_id: str
    revision_type: str
    previous_source_text: str
    revised_source_text: str
    previous_translated_text: str
    revised_translated_text: str
    created_at: datetime = field(default_factory=datetime.now)


@dataclass(slots=True)
class Segment:
    segment_id: str
    source_text: str
    translated_text: str
    status: str = "translated"
    revision_count: int = 0
    revision_history: list[RevisionRecord] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)

    def latest_revision(self) -> RevisionRecord | None:
        if not self.revision_history:
            return None
        return self.revision_history[-1]


@dataclass(frozen=True, slots=True)
class RevisionSnapshot:
    segment_id: str
    revision_type: str
    previous_source_text: str
    revised_source_text: str
    previous_translated_text: str
    revised_translated_text: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SegmentSnapshot:
    segment_id: str
    source_text: str
    translated_text: str
    status: str
    revision_count: int
    created_at: datetime
    updated_at: datetime
    revision_history: tuple[RevisionSnapshot, ...] = ()


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    segments: tuple[SegmentSnapshot, ...]
    created_at: datetime
    exported_at: datetime = field(default_factory=datetime.now)

    @property
    def is_empty(self) -> bool:
        return not self.segments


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

    def snapshot(self, *, include_partial: bool = False) -> SessionSnapshot:
        segments: list[SegmentSnapshot] = []
        for segment in self._segments:
            if not include_partial and segment.status == "partial":
                continue
            if not segment.source_text and not segment.translated_text:
                continue
            revisions = tuple(
                RevisionSnapshot(
                    segment_id=revision.segment_id,
                    revision_type=revision.revision_type,
                    previous_source_text=revision.previous_source_text,
                    revised_source_text=revision.revised_source_text,
                    previous_translated_text=revision.previous_translated_text,
                    revised_translated_text=revision.revised_translated_text,
                    created_at=revision.created_at,
                )
                for revision in segment.revision_history
            )
            segments.append(
                SegmentSnapshot(
                    segment_id=segment.segment_id,
                    source_text=segment.source_text,
                    translated_text=segment.translated_text,
                    status=segment.status,
                    revision_count=segment.revision_count,
                    created_at=segment.created_at,
                    updated_at=segment.updated_at,
                    revision_history=revisions,
                )
            )
        created_at = segments[0].created_at if segments else datetime.now()
        return SessionSnapshot(segments=tuple(segments), created_at=created_at)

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

            previous_source_text = segment.source_text
            previous_translated_text = segment.translated_text
            source_text = str(revision.get("source_text", segment.source_text)).strip()
            translated_text = str(revision.get("translated_text", segment.translated_text)).strip()
            if not translated_text:
                continue
            revised_source_text = source_text or previous_source_text

            has_changed = (
                revised_source_text != previous_source_text
                or translated_text != previous_translated_text
                or bool(revision.get("changed", False))
            )
            if not has_changed:
                continue

            segment.source_text = revised_source_text
            segment.translated_text = translated_text
            segment.status = "revised"
            segment.revision_count += 1
            segment.revision_history.append(
                RevisionRecord(
                    segment_id=segment.segment_id,
                    revision_type="translation",
                    previous_source_text=previous_source_text,
                    revised_source_text=segment.source_text,
                    previous_translated_text=previous_translated_text,
                    revised_translated_text=segment.translated_text,
                )
            )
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

            previous_source_text = segment.source_text
            previous_translated_text = segment.translated_text
            source_text = str(revision.get("source_text", segment.source_text)).strip()
            if not source_text or source_text == previous_source_text:
                continue

            segment.source_text = source_text
            segment.status = "revised"
            segment.revision_count += 1
            segment.revision_history.append(
                RevisionRecord(
                    segment_id=segment.segment_id,
                    revision_type="source",
                    previous_source_text=previous_source_text,
                    revised_source_text=segment.source_text,
                    previous_translated_text=previous_translated_text,
                    revised_translated_text=segment.translated_text,
                )
            )
            segment.updated_at = datetime.now()
            changed.append(segment)
        return changed

    def update_latest_revision_translation(self, segment_id: str, translated_text: str) -> None:
        segment = self._find(segment_id)
        if segment is None or not segment.revision_history:
            return
        latest = segment.revision_history[-1]
        latest.revised_translated_text = translated_text.strip()

    def _find(self, segment_id: str) -> Segment | None:
        segment_id = segment_id.strip()
        for segment in self._segments:
            if segment.segment_id == segment_id:
                return segment
        return None
