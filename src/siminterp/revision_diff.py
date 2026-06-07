from __future__ import annotations

import difflib
import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DiffChunk:
    text: str
    changed: bool = False


@dataclass(frozen=True, slots=True)
class InlineDiff:
    before: tuple[DiffChunk, ...]
    after: tuple[DiffChunk, ...]


REVISION_MINOR = "minor"
REVISION_MAJOR = "major"


@dataclass(frozen=True, slots=True)
class RevisionImpact:
    level: str
    changed_chars: int
    ratio: float

    @property
    def is_major(self) -> bool:
        return self.level == REVISION_MAJOR


def build_inline_diff(previous: str, revised: str) -> InlineDiff:
    """Return display-friendly diff chunks for a before/after text pair."""

    before_tokens = _tokenize(previous)
    after_tokens = _tokenize(revised)
    matcher = difflib.SequenceMatcher(a=before_tokens, b=after_tokens)
    before_chunks: list[DiffChunk] = []
    after_chunks: list[DiffChunk] = []

    for tag, before_start, before_end, after_start, after_end in matcher.get_opcodes():
        previous_text = "".join(before_tokens[before_start:before_end])
        revised_text = "".join(after_tokens[after_start:after_end])
        if tag == "equal":
            _append_chunk(before_chunks, previous_text, changed=False)
            _append_chunk(after_chunks, revised_text, changed=False)
        elif tag == "delete":
            _append_chunk(before_chunks, previous_text, changed=True)
        elif tag == "insert":
            _append_chunk(after_chunks, revised_text, changed=True)
        else:
            _append_chunk(before_chunks, previous_text, changed=True)
            _append_chunk(after_chunks, revised_text, changed=True)

    return InlineDiff(before=tuple(before_chunks), after=tuple(after_chunks))


def changed_text(chunks: tuple[DiffChunk, ...]) -> str:
    changed_indexes = [index for index, chunk in enumerate(chunks) if chunk.changed]
    if not changed_indexes:
        return ""
    start = changed_indexes[0]
    end = changed_indexes[-1] + 1
    return "".join(chunk.text for chunk in chunks[start:end]).strip()


def classify_revision_change(previous: str, revised: str, *, major_ratio_threshold: float = 0.45) -> RevisionImpact:
    diff = build_inline_diff(previous, revised)
    changed_before = _changed_char_count(diff.before)
    changed_after = _changed_char_count(diff.after)
    changed_chars = max(changed_before, changed_after)
    total_chars = max(len(str(previous or "").strip()), len(str(revised or "").strip()), 1)
    ratio = changed_chars / total_chars
    threshold = max(0.0, min(1.0, float(major_ratio_threshold)))
    level = REVISION_MAJOR if changed_chars >= 24 or ratio >= threshold else REVISION_MINOR
    return RevisionImpact(level=level, changed_chars=changed_chars, ratio=ratio)


def strongest_revision_impact(
    *pairs: tuple[str, str],
    major_ratio_threshold: float = 0.45,
) -> RevisionImpact:
    impacts = [
        classify_revision_change(previous, revised, major_ratio_threshold=major_ratio_threshold)
        for previous, revised in pairs
        if previous != revised
    ]
    if not impacts:
        return RevisionImpact(level=REVISION_MINOR, changed_chars=0, ratio=0.0)
    impacts.sort(key=lambda impact: (impact.is_major, impact.changed_chars, impact.ratio), reverse=True)
    return impacts[0]


def _tokenize(text: str) -> list[str]:
    return re.findall(r"\s+|[A-Za-z0-9_]+|.", str(text or ""), flags=re.DOTALL)


def _changed_char_count(chunks: tuple[DiffChunk, ...]) -> int:
    return sum(len(chunk.text.strip()) for chunk in chunks if chunk.changed)


def _append_chunk(chunks: list[DiffChunk], text: str, *, changed: bool) -> None:
    if not text:
        return
    if chunks and chunks[-1].changed == changed:
        chunks[-1] = DiffChunk(chunks[-1].text + text, changed=changed)
    else:
        chunks.append(DiffChunk(text, changed=changed))
