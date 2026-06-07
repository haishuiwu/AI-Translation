from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, List

from .events import STABILITY_STABILIZING, STABILITY_STABLE, STABILITY_UNSTABLE


@dataclass(slots=True)
class RevisionRecord:
    segment_id: str
    revision_type: str
    previous_source_text: str
    revised_source_text: str
    previous_translated_text: str
    revised_translated_text: str
    reason: str = ""
    created_at: datetime = field(default_factory=datetime.now)


@dataclass(slots=True)
class Segment:
    segment_id: str
    source_text: str
    translated_text: str
    status: str = "translated"
    version: int = 1
    source_version: int = 1
    translation_version: int = 1
    stability: str = STABILITY_UNSTABLE
    locked: bool = False
    start_ms: int | None = None
    end_ms: int | None = None
    provider: str = ""
    confidence: float | None = None
    revision_count: int = 0
    bookmark: bool = False
    bookmark_note: str = ""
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
    reason: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SegmentSnapshot:
    segment_id: str
    source_text: str
    translated_text: str
    status: str
    version: int
    source_version: int
    translation_version: int
    stability: str
    locked: bool
    start_ms: int | None
    end_ms: int | None
    provider: str
    confidence: float | None
    revision_count: int
    bookmark: bool
    bookmark_note: str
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

    def add(
        self,
        source_text: str,
        translated_text: str,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        provider: str = "",
        confidence: float | None = None,
    ) -> Segment:
        segment = Segment(
            segment_id=f"seg_{self._next_id:06d}",
            source_text=source_text.strip(),
            translated_text=translated_text.strip(),
            start_ms=_normalize_optional_int(start_ms),
            end_ms=_normalize_optional_int(end_ms),
            provider=str(provider or "").strip(),
            confidence=_normalize_confidence(confidence),
        )
        self._next_id += 1
        self._segments.append(segment)
        return segment

    def add_partial(
        self,
        source_text: str = "",
        translated_text: str = "",
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        provider: str = "",
        confidence: float | None = None,
    ) -> Segment:
        segment = self.add(
            source_text,
            translated_text,
            start_ms=start_ms,
            end_ms=end_ms,
            provider=provider,
            confidence=confidence,
        )
        segment.status = "partial"
        return segment

    def upsert_partial(
        self,
        segment_id: str,
        source_text: str,
        translated_text: str,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        provider: str = "",
        confidence: float | None = None,
    ) -> Segment:
        segment = self._find(segment_id)
        if segment is None:
            segment = self.add_partial(
                source_text,
                translated_text,
                start_ms=start_ms,
                end_ms=end_ms,
                provider=provider,
                confidence=confidence,
            )
        elif segment.locked:
            return segment
        else:
            previous_source_text = segment.source_text
            previous_translated_text = segment.translated_text
            segment.source_text = source_text.strip()
            segment.translated_text = translated_text.strip()
            segment.status = "partial"
            segment.stability = STABILITY_UNSTABLE
            segment.version += 1
            segment.source_version += 1
            if segment.translated_text != previous_translated_text:
                segment.translation_version += 1
            elif segment.source_text != previous_source_text:
                segment.translation_version += 1
            self._apply_metadata(
                segment,
                start_ms=start_ms,
                end_ms=end_ms,
                provider=provider,
                confidence=confidence,
            )
            segment.updated_at = datetime.now()
        return segment

    def finalize(
        self,
        segment_id: str,
        source_text: str,
        translated_text: str,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        provider: str = "",
        confidence: float | None = None,
    ) -> Segment:
        segment = self._find(segment_id)
        if segment is None:
            segment = self.add(
                source_text,
                translated_text,
                start_ms=start_ms,
                end_ms=end_ms,
                provider=provider,
                confidence=confidence,
            )
        elif segment.locked:
            return segment
        else:
            previous_source_text = segment.source_text
            previous_translated_text = segment.translated_text
            segment.source_text = source_text.strip()
            segment.translated_text = translated_text.strip()
            segment.version += 1
            segment.source_version += 1
            if segment.translated_text != previous_translated_text:
                segment.translation_version += 1
            elif segment.source_text != previous_source_text:
                segment.translation_version += 1
            self._apply_metadata(
                segment,
                start_ms=start_ms,
                end_ms=end_ms,
                provider=provider,
                confidence=confidence,
            )
            segment.updated_at = datetime.now()
        segment.status = "translated"
        segment.stability = STABILITY_STABILIZING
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
                    reason=revision.reason,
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
                    version=segment.version,
                    source_version=segment.source_version,
                    translation_version=segment.translation_version,
                    stability=segment.stability,
                    locked=segment.locked,
                    start_ms=segment.start_ms,
                    end_ms=segment.end_ms,
                    provider=segment.provider,
                    confidence=segment.confidence,
                    revision_count=segment.revision_count,
                    bookmark=segment.bookmark,
                    bookmark_note=segment.bookmark_note,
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
            if segment.status not in {"final", "partial"} and not segment.locked
        ]

    def finalize_older_than_recent(self, window: int) -> None:
        window = max(1, int(window))
        if len(self._segments) <= window:
            return
        for segment in self._segments[:-window]:
            if segment.status != "final":
                segment.status = "final"
                segment.stability = STABILITY_STABLE
                segment.version += 1
                segment.updated_at = datetime.now()

    def apply_revisions(self, revisions: Iterable[dict[str, str | bool]]) -> List[Segment]:
        changed: list[Segment] = []
        by_id = {segment.segment_id: segment for segment in self._segments}
        for revision in revisions:
            segment_id = str(revision.get("segment_id", "")).strip()
            segment = by_id.get(segment_id)
            if segment is None or segment.status == "final" or segment.locked:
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
            segment.stability = STABILITY_STABILIZING
            segment.version += 1
            if segment.source_text != previous_source_text:
                segment.source_version += 1
            if segment.translated_text != previous_translated_text:
                segment.translation_version += 1
            segment.revision_count += 1
            segment.revision_history.append(
                RevisionRecord(
                    segment_id=segment.segment_id,
                    revision_type="translation",
                    previous_source_text=previous_source_text,
                    revised_source_text=segment.source_text,
                    previous_translated_text=previous_translated_text,
                    revised_translated_text=segment.translated_text,
                    reason=str(revision.get("reason", "")).strip(),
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
            if segment is None or segment.status == "final" or segment.locked:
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
            segment.stability = STABILITY_STABILIZING
            segment.version += 1
            segment.source_version += 1
            segment.revision_count += 1
            segment.revision_history.append(
                RevisionRecord(
                    segment_id=segment.segment_id,
                    revision_type="source",
                    previous_source_text=previous_source_text,
                    revised_source_text=segment.source_text,
                    previous_translated_text=previous_translated_text,
                    revised_translated_text=segment.translated_text,
                    reason=str(revision.get("reason", "")).strip(),
                )
            )
            segment.updated_at = datetime.now()
            changed.append(segment)
        return changed

    def update_latest_revision_translation(self, segment_id: str, translated_text: str) -> Segment | None:
        segment = self._find(segment_id)
        if segment is None or not segment.revision_history:
            return None
        translated_text = translated_text.strip()
        if not translated_text:
            return segment
        latest = segment.revision_history[-1]
        previous_translated_text = segment.translated_text
        latest.revised_translated_text = translated_text
        if translated_text != previous_translated_text:
            segment.translated_text = translated_text
            segment.translation_version += 1
            segment.version += 1
            segment.stability = STABILITY_STABILIZING
            segment.updated_at = datetime.now()
        return segment

    def undo_latest_revision(self, segment_id: str) -> Segment | None:
        segment = self._find(segment_id)
        if segment is None or not segment.revision_history:
            return None
        latest = segment.revision_history.pop()
        previous_source_text = segment.source_text
        previous_translated_text = segment.translated_text
        segment.source_text = latest.previous_source_text
        segment.translated_text = latest.previous_translated_text
        segment.status = "revised" if segment.revision_history else "translated"
        segment.stability = STABILITY_STABILIZING
        segment.version += 1
        if segment.source_text != previous_source_text:
            segment.source_version += 1
        if segment.translated_text != previous_translated_text:
            segment.translation_version += 1
        segment.revision_count = max(0, segment.revision_count - 1)
        segment.updated_at = datetime.now()
        return segment

    def lock(self, segment_id: str) -> bool:
        segment = self._find(segment_id)
        if segment is None:
            return False
        if not segment.locked:
            segment.locked = True
            segment.stability = STABILITY_STABLE
            segment.version += 1
            segment.updated_at = datetime.now()
        return True

    def unlock(self, segment_id: str) -> bool:
        segment = self._find(segment_id)
        if segment is None:
            return False
        if segment.locked:
            segment.locked = False
            segment.stability = STABILITY_STABILIZING if segment.status != "partial" else STABILITY_UNSTABLE
            segment.version += 1
            segment.updated_at = datetime.now()
        return True

    def set_bookmark(self, segment_id: str, note: str = "") -> Segment | None:
        segment = self._find(segment_id)
        if segment is None:
            return None
        previous_bookmark = segment.bookmark
        previous_note = segment.bookmark_note
        segment.bookmark = True
        segment.bookmark_note = str(note or "").strip()
        if not previous_bookmark or segment.bookmark_note != previous_note:
            segment.version += 1
            segment.updated_at = datetime.now()
        return segment

    def clear_bookmark(self, segment_id: str) -> Segment | None:
        segment = self._find(segment_id)
        if segment is None:
            return None
        previous_bookmark = segment.bookmark
        previous_note = segment.bookmark_note
        segment.bookmark = False
        segment.bookmark_note = ""
        if previous_bookmark or previous_note:
            segment.version += 1
            segment.updated_at = datetime.now()
        return segment

    def _find(self, segment_id: str) -> Segment | None:
        segment_id = segment_id.strip()
        for segment in self._segments:
            if segment.segment_id == segment_id:
                return segment
        return None

    @staticmethod
    def _apply_metadata(
        segment: Segment,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        provider: str = "",
        confidence: float | None = None,
    ) -> None:
        normalized_start = _normalize_optional_int(start_ms)
        normalized_end = _normalize_optional_int(end_ms)
        normalized_confidence = _normalize_confidence(confidence)
        provider = str(provider or "").strip()
        if normalized_start is not None:
            segment.start_ms = normalized_start
        if normalized_end is not None:
            segment.end_ms = normalized_end
        if provider:
            segment.provider = provider
        if normalized_confidence is not None:
            segment.confidence = normalized_confidence


def _normalize_optional_int(value: int | None) -> int | None:
    if value is None:
        return None
    return max(0, int(value))


def _normalize_confidence(value: float | None) -> float | None:
    if value is None:
        return None
    return max(0.0, min(1.0, float(value)))
