from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ..events import (
    POLICY_ACCURATE,
    POLICY_BALANCED,
    POLICY_FAST,
    STATUS_FINAL,
    STATUS_PARTIAL,
)


SUPPORTED_POLICIES: tuple[str, ...] = (POLICY_FAST, POLICY_BALANCED, POLICY_ACCURATE)


@dataclass(frozen=True, slots=True)
class TranslationRequest:
    text: str
    status: str = STATUS_FINAL
    segment_id: str = ""
    version: int = 1
    previous_chunks: Sequence[str] = ()
    now: float = 0.0
    last_partial_translation_at: float = 0.0
    translation_queue_size: int = 0
    partial_translation_min_interval_ms: int | None = None

    @property
    def is_partial(self) -> bool:
        return self.status == STATUS_PARTIAL

    @property
    def is_final(self) -> bool:
        return self.status == STATUS_FINAL


@dataclass(frozen=True, slots=True)
class TranslationDecision:
    should_translate: bool
    policy: str
    status: str
    text: str = ""
    context_chunks: tuple[str, ...] = ()
    max_partial_chars: int = 0
    min_partial_interval_ms: int = 0
    reason: str = ""

    @property
    def is_partial(self) -> bool:
        return self.status == STATUS_PARTIAL

    @property
    def is_final(self) -> bool:
        return self.status == STATUS_FINAL


@dataclass(frozen=True, slots=True)
class FinalTranslationPlan:
    text: str
    context_chunks: tuple[str, ...]
    merge_candidates: tuple[str, ...] = ()
    wait_ms: int = 0
    reason: str = "final_stable"


@dataclass(frozen=True, slots=True)
class _PolicySettings:
    min_partial_chars: int
    max_partial_chars: int
    min_partial_interval_ms: int
    max_partial_queue: int
    final_context_chunks: int
    partial_context_chunks: int


_SETTINGS: dict[str, _PolicySettings] = {
    POLICY_FAST: _PolicySettings(
        min_partial_chars=24,
        max_partial_chars=80,
        min_partial_interval_ms=1300,
        max_partial_queue=0,
        final_context_chunks=4,
        partial_context_chunks=0,
    ),
    POLICY_BALANCED: _PolicySettings(
        min_partial_chars=14,
        max_partial_chars=120,
        min_partial_interval_ms=850,
        max_partial_queue=1,
        final_context_chunks=8,
        partial_context_chunks=1,
    ),
    POLICY_ACCURATE: _PolicySettings(
        min_partial_chars=8,
        max_partial_chars=180,
        min_partial_interval_ms=500,
        max_partial_queue=2,
        final_context_chunks=12,
        partial_context_chunks=2,
    ),
}


@dataclass(frozen=True, slots=True)
class IncrementalTranslationPolicy:
    name: str = POLICY_BALANCED

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", normalize_translation_policy(self.name))

    @property
    def settings(self) -> _PolicySettings:
        return _SETTINGS[self.name]

    @classmethod
    def from_name(cls, value: str | None) -> "IncrementalTranslationPolicy":
        return cls(normalize_translation_policy(value))

    def decide(self, request: TranslationRequest) -> TranslationDecision:
        text = " ".join(str(request.text or "").split())
        if not text:
            return self._decision(False, request, reason="empty_source")

        if request.is_final:
            return self._decision(
                True,
                request,
                text=text,
                context_chunks=self._context_chunks(request.previous_chunks, self.settings.final_context_chunks),
                reason="final_always_translate",
            )

        if not request.is_partial:
            return self._decision(False, request, text=text, reason="unsupported_status")

        if request.translation_queue_size > self.settings.max_partial_queue:
            return self._decision(False, request, text=text, reason="translation_queue_backlog")

        if len(text) < self.settings.min_partial_chars:
            return self._decision(False, request, text=text, reason="partial_too_short")

        min_interval_ms = self._partial_interval_ms(request)
        elapsed_ms = (float(request.now) - float(request.last_partial_translation_at)) * 1000.0
        if request.last_partial_translation_at > 0 and elapsed_ms < min_interval_ms:
            return self._decision(False, request, text=text, reason="partial_too_frequent")

        return self._decision(
            True,
            request,
            text=text[: self.settings.max_partial_chars].strip(),
            context_chunks=self._context_chunks(request.previous_chunks, self.settings.partial_context_chunks),
            reason="partial_allowed",
        )

    def _partial_interval_ms(self, request: TranslationRequest) -> int:
        if request.partial_translation_min_interval_ms is None:
            return self.settings.min_partial_interval_ms
        return max(0, int(request.partial_translation_min_interval_ms))

    def _decision(
        self,
        should_translate: bool,
        request: TranslationRequest,
        *,
        text: str = "",
        context_chunks: Sequence[str] = (),
        reason: str,
    ) -> TranslationDecision:
        return TranslationDecision(
            should_translate=should_translate,
            policy=self.name,
            status=request.status,
            text=text,
            context_chunks=tuple(context_chunks),
            max_partial_chars=self.settings.max_partial_chars,
            min_partial_interval_ms=self._partial_interval_ms(request),
            reason=reason,
        )

    @staticmethod
    def _context_chunks(previous_chunks: Sequence[str], limit: int) -> tuple[str, ...]:
        if limit <= 0:
            return ()
        clean_chunks = tuple(chunk for chunk in previous_chunks if str(chunk).strip())
        return clean_chunks[-limit:]


def build_final_translation_plan(
    *,
    text: str,
    previous_chunks: Sequence[str],
    recent_source_chunks: Sequence[str] = (),
    policy_name: str | None = None,
    scenario_preset: str | None = None,
) -> FinalTranslationPlan:
    policy = IncrementalTranslationPolicy.from_name(policy_name)
    decision = policy.decide(
        TranslationRequest(
            text=text,
            status=STATUS_FINAL,
            previous_chunks=previous_chunks,
        )
    )
    clean_text = decision.text
    merge_candidates = _merge_candidates(clean_text, recent_source_chunks)
    wait_ms = final_wait_ms_for_scenario(scenario_preset) if is_likely_incomplete_final(clean_text) else 0
    reason = "final_incomplete_wait" if wait_ms else "final_stable"
    if merge_candidates:
        reason = f"{reason}_with_merge_candidates"
    return FinalTranslationPlan(
        text=clean_text,
        context_chunks=decision.context_chunks,
        merge_candidates=merge_candidates,
        wait_ms=wait_ms,
        reason=reason,
    )


def final_wait_ms_for_scenario(value: str | None) -> int:
    normalized = (value or "general").strip().casefold()
    return {
        POLICY_FAST: 0,
        "general": 120,
        "technical": 150,
        "conference": 180,
        "course": 220,
        POLICY_ACCURATE: 260,
    }.get(normalized, 120)


def is_likely_incomplete_final(text: str) -> bool:
    normalized = " ".join(str(text or "").strip().split())
    if not normalized:
        return False
    if normalized.endswith((",", ":", ";", "-")):
        return True
    last_word = normalized.casefold().rstrip(".!?。！？").split(" ")[-1]
    return last_word in {
        "and",
        "or",
        "but",
        "because",
        "so",
        "if",
        "when",
        "while",
        "although",
        "though",
        "that",
        "which",
        "who",
        "to",
        "for",
        "of",
        "in",
        "on",
        "with",
        "as",
        "by",
        "from",
    }


def _merge_candidates(text: str, recent_source_chunks: Sequence[str]) -> tuple[str, ...]:
    normalized = " ".join(str(text or "").split())
    if not normalized:
        return ()
    word_count = len(normalized.split())
    if len(normalized) > 48 and word_count > 7:
        return ()
    candidates = tuple(chunk.strip() for chunk in recent_source_chunks if str(chunk).strip())
    return candidates[-2:]


def normalize_translation_policy(value: str | None) -> str:
    normalized = (value or POLICY_BALANCED).strip().casefold().replace("-", "_")
    if normalized in SUPPORTED_POLICIES:
        return normalized
    return POLICY_BALANCED
