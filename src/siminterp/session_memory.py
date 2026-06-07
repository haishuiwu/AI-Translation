from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from .segments import SegmentSnapshot, SessionSnapshot

NO_SESSION_EVIDENCE_ANSWER = "当前会话中没有明确提到。"
_TERM_PATTERN = re.compile(
    r"\b(?:[A-Z][A-Za-z0-9_+#.\-]*(?:\s+[A-Z][A-Za-z0-9_+#.\-]*){0,3}|[A-Z]{2,})\b"
)
_TERM_STOPWORDS = {
    "A",
    "An",
    "And",
    "But",
    "For",
    "If",
    "In",
    "It",
    "Of",
    "On",
    "Or",
    "The",
    "This",
    "To",
}


@dataclass(frozen=True, slots=True)
class SessionSearchResult:
    segment: SegmentSnapshot
    score: int
    matched_fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SessionQAContext:
    question: str
    segments: tuple[SegmentSnapshot, ...]
    rows: tuple[dict[str, object], ...]

    @property
    def is_empty(self) -> bool:
        return not self.rows


class SessionMemory:
    """Read-only in-memory index built from one session snapshot."""

    def __init__(self, snapshot: SessionSnapshot) -> None:
        self.snapshot = snapshot
        self._segments = tuple(snapshot.segments)
        self._by_id = {segment.segment_id: segment for segment in self._segments}

    @classmethod
    def from_snapshot(cls, snapshot: SessionSnapshot) -> "SessionMemory":
        return cls(snapshot)

    @property
    def segments(self) -> tuple[SegmentSnapshot, ...]:
        return self._segments

    @property
    def is_empty(self) -> bool:
        return not self._segments

    def get(self, segment_id: str) -> SegmentSnapshot | None:
        return self._by_id.get(str(segment_id or "").strip())

    def at_time_ms(self, time_ms: int) -> SegmentSnapshot | None:
        matches = self.between_ms(time_ms, time_ms)
        if matches:
            return matches[0]
        normalized = max(0, int(time_ms))
        candidates = [segment for segment in self._segments if segment.start_ms is not None]
        if not candidates:
            return None
        return min(candidates, key=lambda segment: abs(int(segment.start_ms or 0) - normalized))

    def between_ms(self, start_ms: int | None = None, end_ms: int | None = None) -> tuple[SegmentSnapshot, ...]:
        start = 0 if start_ms is None else max(0, int(start_ms))
        end = None if end_ms is None else max(start, int(end_ms))
        matches: list[SegmentSnapshot] = []
        for segment in self._segments:
            segment_start = 0 if segment.start_ms is None else int(segment.start_ms)
            segment_end = segment.end_ms if segment.end_ms is not None else segment_start
            segment_end = max(segment_start, int(segment_end))
            if end is None:
                if segment_end >= start:
                    matches.append(segment)
            elif segment_start <= end and segment_end >= start:
                matches.append(segment)
        return tuple(matches)

    def filter(
        self,
        *,
        statuses: Iterable[str] | None = None,
        locked: bool | None = None,
        bookmarked: bool | None = None,
    ) -> tuple[SegmentSnapshot, ...]:
        status_set = {str(status).strip().casefold() for status in statuses or () if str(status).strip()}
        matches: list[SegmentSnapshot] = []
        for segment in self._segments:
            if status_set and not _matches_status_filter(segment, status_set):
                continue
            if locked is not None and segment.locked is not locked:
                continue
            if bookmarked is not None and _segment_bookmarked(segment) is not bookmarked:
                continue
            matches.append(segment)
        return tuple(matches)

    def bookmarks(self) -> tuple[SegmentSnapshot, ...]:
        return self.filter(bookmarked=True)

    def terms(self, *, limit: int = 40) -> tuple[str, ...]:
        limit = max(0, int(limit))
        if limit == 0:
            return ()
        terms: list[str] = []
        seen: set[str] = set()
        for segment in self._segments:
            for term in _extract_terms_from_segment(segment):
                normalized = term.casefold()
                if normalized in seen:
                    continue
                seen.add(normalized)
                terms.append(term)
                if len(terms) >= limit:
                    return tuple(terms)
        return tuple(terms)

    def search(
        self,
        query: str,
        *,
        statuses: Iterable[str] | None = None,
        locked: bool | None = None,
        bookmarked: bool | None = None,
        limit: int | None = None,
    ) -> tuple[SessionSearchResult, ...]:
        terms = tuple(term for term in _normalize_query(query).split() if term)
        if not terms:
            return ()
        candidates = self.filter(statuses=statuses, locked=locked, bookmarked=bookmarked)
        results: list[SessionSearchResult] = []
        for segment in candidates:
            score, matched_fields = _score_segment(segment, terms)
            if score > 0:
                results.append(SessionSearchResult(segment=segment, score=score, matched_fields=matched_fields))
        results.sort(
            key=lambda result: (
                -result.score,
                result.segment.start_ms if result.segment.start_ms is not None else 10**12,
                result.segment.created_at,
                result.segment.segment_id,
            )
        )
        if limit is not None:
            results = results[: max(0, int(limit))]
        return tuple(results)

    def qa_context(self, question: str, *, max_segments: int = 80) -> SessionQAContext:
        question = str(question or "").strip()
        max_segments = max(0, int(max_segments))
        candidates = tuple(
            segment
            for segment in self._segments
            if segment.status != "partial" and _segment_has_content(segment)
        )
        if max_segments and len(candidates) > max_segments:
            candidates = self._qa_context_excerpt(question, candidates, max_segments)
        elif max_segments == 0:
            candidates = ()
        rows = tuple(_segment_to_qa_row(segment) for segment in candidates)
        return SessionQAContext(question=question, segments=candidates, rows=rows)

    def _qa_context_excerpt(
        self,
        question: str,
        candidates: tuple[SegmentSnapshot, ...],
        max_segments: int,
    ) -> tuple[SegmentSnapshot, ...]:
        if question:
            hits = self.search(question, limit=max_segments)
            hit_ids = {result.segment.segment_id for result in hits}
            if hit_ids:
                return tuple(segment for segment in candidates if segment.segment_id in hit_ids)
        return candidates[-max_segments:]


def build_session_memory(snapshot: SessionSnapshot) -> SessionMemory:
    return SessionMemory.from_snapshot(snapshot)


def build_session_qa_context(
    snapshot: SessionSnapshot,
    question: str,
    *,
    max_segments: int = 80,
) -> SessionQAContext:
    return build_session_memory(snapshot).qa_context(question, max_segments=max_segments)


def session_terms(snapshot: SessionSnapshot, *, limit: int = 40) -> tuple[str, ...]:
    return build_session_memory(snapshot).terms(limit=limit)


def _matches_status_filter(segment: SegmentSnapshot, status_set: set[str]) -> bool:
    status = segment.status.strip().casefold()
    if status in status_set:
        return True
    if "locked" in status_set and segment.locked:
        return True
    if status_set.intersection({"bookmark", "bookmarked", "important"}) and segment.bookmark:
        return True
    if "revised" in status_set and segment.revision_count > 0:
        return True
    return False


def _score_segment(segment: SegmentSnapshot, terms: tuple[str, ...]) -> tuple[int, tuple[str, ...]]:
    fields = {
        "segment_id": segment.segment_id,
        "source_text": segment.source_text,
        "translated_text": segment.translated_text,
        "status": segment.status,
        "bookmark": _segment_bookmark_note(segment),
        "revision_history": " ".join(
            " ".join(
                (
                    revision.previous_source_text,
                    revision.revised_source_text,
                    revision.previous_translated_text,
                    revision.revised_translated_text,
                    revision.reason,
                )
            )
            for revision in segment.revision_history
        ),
    }
    score = 0
    matched: list[str] = []
    for name, value in fields.items():
        normalized = _normalize_query(value)
        if not normalized:
            continue
        field_score = sum(normalized.count(term) for term in terms)
        if field_score:
            score += field_score * (3 if name in {"source_text", "translated_text"} else 1)
            matched.append(name)
    return score, tuple(matched)


def _normalize_query(value: str) -> str:
    return " ".join(str(value or "").casefold().split())


def _segment_bookmarked(segment: SegmentSnapshot) -> bool:
    return bool(getattr(segment, "bookmark", False))


def _segment_bookmark_note(segment: SegmentSnapshot) -> str:
    return str(getattr(segment, "bookmark_note", "") or "")


def _segment_has_content(segment: SegmentSnapshot) -> bool:
    return bool(segment.source_text.strip() or segment.translated_text.strip())


def _segment_to_qa_row(segment: SegmentSnapshot) -> dict[str, object]:
    row: dict[str, object] = {
        "segment_id": segment.segment_id,
        "time": _format_time_range(segment),
        "start_ms": segment.start_ms,
        "end_ms": segment.end_ms,
        "source_text": segment.source_text,
        "translated_text": segment.translated_text,
        "status": segment.status,
        "stability": segment.stability,
        "locked": segment.locked,
        "bookmark": segment.bookmark,
        "bookmark_note": segment.bookmark_note,
        "revision_count": segment.revision_count,
    }
    revisions = tuple(_revision_to_qa_row(revision) for revision in segment.revision_history)
    if revisions:
        row["revision_history"] = revisions
    return row


def _revision_to_qa_row(revision) -> dict[str, object]:
    return {
        "revision_type": revision.revision_type,
        "previous_source_text": revision.previous_source_text,
        "revised_source_text": revision.revised_source_text,
        "previous_translated_text": revision.previous_translated_text,
        "revised_translated_text": revision.revised_translated_text,
        "reason": revision.reason,
    }


def _format_time_range(segment: SegmentSnapshot) -> str:
    if segment.start_ms is None and segment.end_ms is None:
        return ""
    if segment.start_ms is None:
        return f"until {_format_time_ms(segment.end_ms)}"
    if segment.end_ms is None:
        return _format_time_ms(segment.start_ms)
    return f"{_format_time_ms(segment.start_ms)}-{_format_time_ms(segment.end_ms)}"


def _format_time_ms(value: int | None) -> str:
    milliseconds = max(0, int(value or 0))
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"
    return f"{minutes:02d}:{seconds:02d}.{ms:03d}"


def _extract_terms_from_segment(segment: SegmentSnapshot) -> tuple[str, ...]:
    values = [
        segment.source_text,
        segment.translated_text,
        segment.bookmark_note,
    ]
    for revision in segment.revision_history:
        values.extend(
            [
                revision.previous_source_text,
                revision.revised_source_text,
                revision.previous_translated_text,
                revision.revised_translated_text,
                revision.reason,
            ]
        )
    terms: list[str] = []
    for value in values:
        for match in _TERM_PATTERN.finditer(str(value or "")):
            term = " ".join(match.group(0).split())
            if term in _TERM_STOPWORDS or len(term) < 2:
                continue
            terms.append(term)
    return tuple(terms)
