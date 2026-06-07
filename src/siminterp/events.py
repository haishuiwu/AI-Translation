from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


STATUS_PARTIAL = "partial"
STATUS_FINAL = "final"
STATUS_REVISED = "revised"
STATUS_REVISED_SOURCE = "revised_source"

STABILITY_UNSTABLE = "unstable"
STABILITY_STABILIZING = "stabilizing"
STABILITY_STABLE = "stable"
STABILITY_LOCKED = "locked"

REVISION_SOURCE = "source"
REVISION_TRANSLATION = "translation"
REVISION_TERMINOLOGY = "terminology"
REVISION_PUNCTUATION = "punctuation"
REVISION_MERGE_SPLIT = "merge_split"

POLICY_FAST = "fast"
POLICY_BALANCED = "balanced"
POLICY_ACCURATE = "accurate"


class StreamEventMixin:
    def to_dict(self) -> dict[str, Any]:
        return _serialize_dataclass(self)


@dataclass(frozen=True, slots=True)
class ASRStreamEvent(StreamEventMixin):
    segment_id: str
    text: str
    status: str
    version: int = 1
    start_ms: int | None = None
    end_ms: int | None = None
    stability: str = STABILITY_UNSTABLE
    stable_tokens: tuple[str, ...] = ()
    confidence: float | None = None
    provider: str = ""
    language: str = ""
    received_at: float = 0.0
    asr_ms: float = 0.0
    created_at: datetime = field(default_factory=datetime.now)

    @property
    def is_partial(self) -> bool:
        return self.status == STATUS_PARTIAL

    @property
    def is_final(self) -> bool:
        return self.status == STATUS_FINAL


@dataclass(frozen=True, slots=True)
class TranslationStreamEvent(StreamEventMixin):
    segment_id: str
    translated_text: str
    status: str
    version: int = 1
    source_text: str = ""
    stability_score: float | None = None
    policy: str = POLICY_BALANCED
    reason: str = ""
    translation_ms: float = 0.0
    received_at: float = 0.0
    created_at: datetime = field(default_factory=datetime.now)

    @property
    def is_partial(self) -> bool:
        return self.status == STATUS_PARTIAL

    @property
    def is_final(self) -> bool:
        return self.status == STATUS_FINAL

    @property
    def is_revised(self) -> bool:
        return self.status == STATUS_REVISED


@dataclass(frozen=True, slots=True)
class RevisionStreamEvent(StreamEventMixin):
    revision_id: str
    segment_id: str
    revision_type: str
    previous_source_text: str
    revised_source_text: str
    previous_translated_text: str
    revised_translated_text: str
    version: int = 1
    reason: str = ""
    created_at: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True, slots=True)
class PresentationStreamEvent(StreamEventMixin):
    segment_id: str
    source_text: str
    translated_text: str
    status: str
    version: int = 1
    stability: str = STABILITY_UNSTABLE
    display_subtitle: bool = True
    speak: bool = False
    created_at: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True, slots=True)
class ProviderHealthStreamEvent(StreamEventMixin):
    provider: str
    status: str
    message: str
    recoverable: bool = True
    last_error: str = ""
    created_at: datetime = field(default_factory=datetime.now)


def _serialize_dataclass(value: Any) -> dict[str, Any]:
    payload = asdict(value)
    for key, item in list(payload.items()):
        if isinstance(item, datetime):
            payload[key] = item.isoformat(timespec="seconds")
    return payload
