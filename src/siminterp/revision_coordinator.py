from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from .asr_correction import ASRCorrectionEngine
from .correction import CorrectionEngine
from .segments import Segment, SegmentStore


REVISION_SOURCE = "source"
REVISION_TRANSLATION = "translation"
REVISION_TERMINOLOGY = "terminology"
REVISION_PUNCTUATION = "punctuation"
REVISION_MERGE_SPLIT = "merge_split"

REVISION_TYPES: tuple[str, ...] = (
    REVISION_SOURCE,
    REVISION_TRANSLATION,
    REVISION_TERMINOLOGY,
    REVISION_PUNCTUATION,
    REVISION_MERGE_SPLIT,
)


@dataclass(frozen=True, slots=True)
class RevisionCandidate:
    segment_id: str
    revision_type: str
    source_text: str
    translated_text: str
    version: int
    locked: bool = False


@dataclass(frozen=True, slots=True)
class RevisionDecision:
    revision_type: str
    candidates: tuple[RevisionCandidate, ...] = ()
    changed_segments: tuple[Segment, ...] = ()
    skipped: bool = False
    error_message: str = ""

    @property
    def changed_count(self) -> int:
        return len(self.changed_segments)

    @property
    def has_error(self) -> bool:
        return bool(self.error_message)


@dataclass(frozen=True, slots=True)
class RevisionCoordinatorResult:
    decisions: tuple[RevisionDecision, ...]

    @property
    def changed_segments(self) -> tuple[Segment, ...]:
        segments: list[Segment] = []
        seen: set[str] = set()
        for decision in self.decisions:
            for segment in decision.changed_segments:
                if segment.segment_id in seen:
                    continue
                seen.add(segment.segment_id)
                segments.append(segment)
        return tuple(segments)

    @property
    def errors(self) -> tuple[RevisionDecision, ...]:
        return tuple(decision for decision in self.decisions if decision.has_error)


SourceRevisionCallback = Callable[[Segment], None]
RevisionBatchCallback = Callable[[], None]


@dataclass(slots=True)
class RevisionCoordinator:
    source_engine: ASRCorrectionEngine | None = None
    translation_engine: CorrectionEngine | None = None
    fallback_window: int = 3

    def correct_recent(
        self,
        store: SegmentStore,
        *,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        on_source_revision: SourceRevisionCallback | None = None,
        after_source_revisions: RevisionBatchCallback | None = None,
    ) -> RevisionCoordinatorResult:
        decisions: list[RevisionDecision] = []
        source_decision = self._correct_sources(
            store,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
            on_source_revision=on_source_revision,
        )
        decisions.append(source_decision)
        if source_decision.changed_segments and after_source_revisions is not None:
            after_source_revisions()

        decisions.append(
            self._correct_translations(
                store,
                target_language=target_language,
                previous_chunks=previous_chunks,
                topic=topic,
                source_language=source_language,
            )
        )
        return RevisionCoordinatorResult(tuple(decisions))

    def _correct_sources(
        self,
        store: SegmentStore,
        *,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        on_source_revision: SourceRevisionCallback | None = None,
    ) -> RevisionDecision:
        window = self._source_window()
        candidates = revision_candidates(store, REVISION_SOURCE, window)
        if self.source_engine is None:
            return RevisionDecision(REVISION_SOURCE, candidates=candidates, skipped=True)
        try:
            changed = self.source_engine.correct_recent_sources(
                store,
                previous_chunks=previous_chunks,
                topic=topic,
                source_language=source_language,
            )
        except Exception as error:
            return RevisionDecision(REVISION_SOURCE, candidates=candidates, error_message=str(error))

        loggable: list[Segment] = []
        callback_errors: list[str] = []
        for segment in changed:
            if on_source_revision is None:
                loggable.append(segment)
                continue
            try:
                on_source_revision(segment)
            except Exception as error:
                callback_errors.append(f"{segment.segment_id}: {error}")
                continue
            loggable.append(segment)
        return RevisionDecision(
            REVISION_SOURCE,
            candidates=candidates,
            changed_segments=tuple(loggable),
            error_message="; ".join(callback_errors),
        )

    def _correct_translations(
        self,
        store: SegmentStore,
        *,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
    ) -> RevisionDecision:
        window = self._translation_window()
        candidates = revision_candidates(store, REVISION_TRANSLATION, window)
        if self.translation_engine is None:
            store.finalize_older_than_recent(window)
            return RevisionDecision(REVISION_TRANSLATION, candidates=candidates, skipped=True)
        try:
            changed = self.translation_engine.correct_recent(
                store,
                target_language=target_language,
                previous_chunks=previous_chunks,
                topic=topic,
                source_language=source_language,
            )
        except Exception as error:
            return RevisionDecision(REVISION_TRANSLATION, candidates=candidates, error_message=str(error))
        return RevisionDecision(
            REVISION_TRANSLATION,
            candidates=candidates,
            changed_segments=tuple(changed),
        )

    def _source_window(self) -> int:
        if self.source_engine is None:
            return max(1, int(self.fallback_window))
        return max(1, int(getattr(self.source_engine, "window", self.fallback_window)))

    def _translation_window(self) -> int:
        if self.translation_engine is None:
            return max(1, int(self.fallback_window))
        return max(1, int(getattr(self.translation_engine, "window", self.fallback_window)))


def revision_candidates(
    store: SegmentStore,
    revision_type: str,
    window: int,
) -> tuple[RevisionCandidate, ...]:
    normalized_type = revision_type if revision_type in REVISION_TYPES else REVISION_TRANSLATION
    return tuple(
        RevisionCandidate(
            segment_id=segment.segment_id,
            revision_type=normalized_type,
            source_text=segment.source_text,
            translated_text=segment.translated_text,
            version=segment.version,
            locked=segment.locked,
        )
        for segment in store.mutable_recent(window)
    )
