from __future__ import annotations

from dataclasses import dataclass

from .events import STATUS_FINAL, STATUS_PARTIAL
from .segments import Segment, SegmentStore


@dataclass(frozen=True, slots=True)
class SegmentConsolidationResult:
    segment: Segment | None
    accepted: bool = True
    reason: str = ""


class SegmentConsolidator:
    """Adapter layer for turning ASR/translation events into versioned segments."""

    def __init__(
        self,
        store: SegmentStore | None = None,
        *,
        versioning_enabled: bool = True,
        respect_locked_segments: bool = True,
    ) -> None:
        self.store = store or SegmentStore()
        self.versioning_enabled = bool(versioning_enabled)
        self.respect_locked_segments = bool(respect_locked_segments)

    def begin_partial(self) -> Segment:
        return self.store.add_partial()

    def current_version(self, segment_id: str) -> int:
        if not self.versioning_enabled:
            return 1
        segment = self.find(segment_id)
        if segment is None:
            return 1
        return max(1, int(getattr(segment, "version", 1)))

    def next_version(self, segment_id: str) -> int:
        if not self.versioning_enabled:
            return 1
        return self.current_version(segment_id) + 1 if segment_id else 1

    def is_stale(self, segment_id: str, version: int) -> bool:
        if not self.versioning_enabled or not segment_id:
            return False
        return max(1, int(version)) < self.current_version(segment_id)

    def consolidate_translation(
        self,
        *,
        segment_id: str = "",
        source_text: str,
        translated_text: str,
        status: str = STATUS_FINAL,
        start_ms: int | None = None,
        end_ms: int | None = None,
        provider: str = "",
        confidence: float | None = None,
    ) -> SegmentConsolidationResult:
        existing = self.find(segment_id)
        if existing is not None and existing.locked and self.respect_locked_segments:
            return SegmentConsolidationResult(existing, accepted=False, reason="locked")

        metadata = {
            "start_ms": start_ms,
            "end_ms": end_ms,
            "provider": provider,
            "confidence": confidence,
        }
        if status == STATUS_PARTIAL:
            segment = self.store.upsert_partial(segment_id, source_text, translated_text, **metadata)
        elif segment_id:
            segment = self.store.finalize(segment_id, source_text, translated_text, **metadata)
        else:
            segment = self.store.add(source_text, translated_text, **metadata)
        return SegmentConsolidationResult(segment, accepted=True)

    def finalize_older_than_recent(self, window: int) -> None:
        self.store.finalize_older_than_recent(window)

    def find(self, segment_id: str) -> Segment | None:
        segment_id = str(segment_id or "").strip()
        if not segment_id:
            return None
        for segment in self.store.entries():
            if segment.segment_id == segment_id:
                return segment
        return None
