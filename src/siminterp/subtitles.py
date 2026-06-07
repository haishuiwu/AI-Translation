from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

from .events import STABILITY_STABLE, STABILITY_STABILIZING, STABILITY_UNSTABLE

FLOATING_LINE_CHAR_LIMIT = 44


@dataclass(frozen=True, slots=True)
class SubtitleEntry:
    segment_id: str
    source_text: str
    translated_text: str
    status: str = "translated"
    version: int = 1
    stability: str = STABILITY_UNSTABLE
    locked: bool = False
    bookmark: bool = False
    bookmark_note: str = ""


@dataclass(frozen=True, slots=True)
class SubtitleRenderLine:
    text: str
    role: str = "translated"


class SubtitleBuffer:
    """Keep the current recording subtitle transcript and recent subtitle view."""

    def __init__(self, max_lines: int = 4, line_char_limit: int = FLOATING_LINE_CHAR_LIMIT) -> None:
        self.max_lines = self._normalize_max_lines(max_lines)
        self.line_char_limit = self._normalize_line_char_limit(line_char_limit)
        self._entries: list[SubtitleEntry] = []

    @staticmethod
    def _normalize_max_lines(value: int) -> int:
        return max(3, min(6, int(value)))

    def set_max_lines(self, max_lines: int) -> None:
        self.max_lines = self._normalize_max_lines(max_lines)

    @staticmethod
    def _normalize_line_char_limit(value: int) -> int:
        return max(24, min(80, int(value)))

    def set_line_char_limit(self, line_char_limit: int) -> None:
        self.line_char_limit = self._normalize_line_char_limit(line_char_limit)

    def append(
        self,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str = "translated",
        version: int = 1,
        stability: str | None = None,
        locked: bool | None = None,
        bookmark: bool | None = None,
        bookmark_note: str | None = None,
    ) -> List[SubtitleEntry]:
        translated = translated_text.strip()
        segment_id = segment_id.strip()
        source = source_text.strip()
        if any(entry.segment_id == segment_id for entry in self._entries):
            return self.update(
                segment_id,
                source,
                translated,
                status,
                version=version,
                stability=stability,
                locked=locked,
                bookmark=bookmark,
                bookmark_note=bookmark_note,
            )
        if segment_id and (source or translated):
            self._entries.append(
                SubtitleEntry(
                    segment_id,
                    source,
                    translated,
                    status,
                    max(1, int(version)),
                    self._normalize_stability(stability, status),
                    bool(locked) if locked is not None else False,
                    bool(bookmark) if bookmark is not None else False,
                    str(bookmark_note or "").strip(),
                )
            )
        return self.entries()

    def update(
        self,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str = "revised",
        version: int = 1,
        stability: str | None = None,
        locked: bool | None = None,
        bookmark: bool | None = None,
        bookmark_note: str | None = None,
    ) -> List[SubtitleEntry]:
        source = source_text.strip()
        translated = translated_text.strip()
        if not segment_id or not (source or translated):
            return self.entries()
        version = max(1, int(version))
        found = False
        updated: list[SubtitleEntry] = []
        for entry in self._entries:
            if entry.segment_id == segment_id:
                if version < entry.version:
                    updated.append(entry)
                elif entry.locked and locked is None:
                    updated.append(entry)
                else:
                    next_locked = entry.locked if locked is None else bool(locked)
                    next_bookmark = entry.bookmark if bookmark is None else bool(bookmark)
                    next_bookmark_note = entry.bookmark_note if bookmark_note is None else str(bookmark_note or "").strip()
                    next_translated = translated or entry.translated_text
                    updated.append(
                        SubtitleEntry(
                            segment_id,
                            source or entry.source_text,
                            next_translated,
                            status,
                            version,
                            self._normalize_stability(stability, status),
                            next_locked,
                            next_bookmark,
                            next_bookmark_note,
                        )
                    )
                found = True
            else:
                updated.append(entry)
        self._entries = updated
        if not found:
            self._entries.append(
                SubtitleEntry(
                    segment_id,
                    source,
                    translated,
                    status,
                    version,
                    self._normalize_stability(stability, status),
                    bool(locked) if locked is not None else False,
                    bool(bookmark) if bookmark is not None else False,
                    str(bookmark_note or "").strip(),
                )
            )
        return self.entries()

    def clear(self) -> None:
        self._entries.clear()

    def entries(self) -> List[SubtitleEntry]:
        return list(self._entries)

    def session_entries(self) -> List[SubtitleEntry]:
        return self.entries()

    def stable_entry_count(self) -> int:
        return sum(1 for entry in self._entries if entry.status != "partial" and entry.translated_text.strip())

    def recent_entries(self, max_lines: int | None = None) -> List[SubtitleEntry]:
        line_count = self.max_lines if max_lines is None else self._normalize_max_lines(max_lines)
        return self._entries[-line_count:]

    def render_lines(self, show_source: bool = False, show_stability: bool = True) -> List[SubtitleRenderLine]:
        return self.render_session_lines(show_source=show_source, show_stability=show_stability)

    def render_session_lines(self, show_source: bool = False, show_stability: bool = True) -> List[SubtitleRenderLine]:
        return self._render_entries(self._entries, show_source=show_source, show_stability=show_stability)

    def render_recent_lines(self, show_source: bool = False, show_stability: bool = True) -> List[SubtitleRenderLine]:
        blocks = [
            self._render_entry_lines(
                entry,
                show_source=show_source,
                show_stability=show_stability,
                wrap_lines=True,
            )
            for entry in self._readable_recent_entries()
        ]
        max_text_lines = self._recent_text_line_limit(show_source)
        if blocks and self._is_partial_block(blocks[-1]) and len(blocks) > 1:
            return self._fit_recent_blocks_with_partial_tail(blocks, max_text_lines=max_text_lines)
        return self._fit_recent_blocks(blocks, max_text_lines=max_text_lines)

    def _render_entries(
        self,
        entries: Iterable[SubtitleEntry],
        *,
        show_source: bool = False,
        show_stability: bool = True,
    ) -> List[SubtitleRenderLine]:
        blocks = [
            self._render_entry_lines(
                entry,
                show_source=show_source,
                show_stability=show_stability,
                wrap_lines=False,
            )
            for entry in entries
        ]
        return self._flatten_blocks(blocks)

    def _render_entry_lines(
        self,
        entry: SubtitleEntry,
        *,
        show_source: bool,
        show_stability: bool,
        wrap_lines: bool,
    ) -> list[SubtitleRenderLine]:
        lines: list[SubtitleRenderLine] = []
        if show_source and entry.source_text:
            lines.extend(self._display_lines(entry.source_text, "source", wrap_lines=wrap_lines))
        text, role = self._entry_display_text(entry, show_stability=show_stability)
        lines.extend(self._display_lines(text, role, wrap_lines=wrap_lines))
        if lines:
            lines.append(SubtitleRenderLine("", "spacer"))
        return lines

    def _entry_display_text(self, entry: SubtitleEntry, *, show_stability: bool = True) -> tuple[str, str]:
        bookmark_prefix = "[书签] " if entry.bookmark else ""
        if not entry.translated_text.strip():
            return "", "unstable" if entry.status == "partial" else "translated"
        if entry.locked:
            return f"{bookmark_prefix}[已锁定] {entry.translated_text}", "locked"
        if entry.status == "revised":
            prefix = "[已修正] " if show_stability else ""
            return f"{bookmark_prefix}{prefix}{entry.translated_text}", "revised"
        if entry.status == "partial":
            prefix = "[临时] " if show_stability else ""
            return f"{bookmark_prefix}{prefix}{entry.translated_text}", "unstable"
        if entry.stability == STABILITY_STABLE:
            return f"{bookmark_prefix}{entry.translated_text}", "stable" if not entry.bookmark else "bookmark"
        if entry.status == "final":
            return f"{bookmark_prefix}{entry.translated_text}", "final" if not entry.bookmark else "bookmark"
        return f"{bookmark_prefix}{entry.translated_text}", "translated" if not entry.bookmark else "bookmark"

    def _display_lines(self, text: str, role: str, *, wrap_lines: bool) -> list[SubtitleRenderLine]:
        if not wrap_lines:
            return [SubtitleRenderLine(text, role)] if text else []
        return [SubtitleRenderLine(chunk, role) for chunk in self._wrap_text(text)]

    def _readable_recent_entries(self) -> list[SubtitleEntry]:
        if not self._entries:
            return []
        latest = self._entries[-1]
        if latest.status == "partial":
            stable_limit = max(1, self.max_lines - 1)
            selected = [entry for entry in self._entries if entry.status != "partial"][-stable_limit:]
            if latest.segment_id not in {entry.segment_id for entry in selected}:
                selected.append(latest)
            return selected
        return self.recent_entries()

    def _recent_text_line_limit(self, show_source: bool) -> int:
        return self.max_lines * (2 if show_source else 1)

    def _fit_recent_blocks(
        self,
        blocks: list[list[SubtitleRenderLine]],
        *,
        max_text_lines: int,
    ) -> list[SubtitleRenderLine]:
        selected: list[list[SubtitleRenderLine]] = []
        remaining = max(1, int(max_text_lines))
        for block in reversed(blocks):
            text_count = self._text_line_count(block)
            if text_count <= 0:
                continue
            if text_count <= remaining:
                selected.insert(0, block)
                remaining -= text_count
            elif not selected:
                selected.insert(0, self._trim_block_to_text_lines(block, remaining))
                remaining = 0
            if remaining <= 0:
                break
        return self._flatten_blocks(selected)

    def _fit_recent_blocks_with_partial_tail(
        self,
        blocks: list[list[SubtitleRenderLine]],
        *,
        max_text_lines: int,
    ) -> list[SubtitleRenderLine]:
        partial_block = blocks[-1]
        stable_budget = max(1, int(max_text_lines) - 1)
        stable_lines = self._fit_recent_blocks(blocks[:-1], max_text_lines=stable_budget)
        stable_count = self._text_line_count(stable_lines)
        partial_budget = max(1, int(max_text_lines) - stable_count)
        partial_lines = self._trim_partial_block_to_text_lines(partial_block, partial_budget)
        return self._flatten_blocks([stable_lines, partial_lines])

    @staticmethod
    def _is_partial_block(lines: list[SubtitleRenderLine]) -> bool:
        return any(line.role in {"partial", "unstable"} for line in lines)

    @staticmethod
    def _text_line_count(lines: list[SubtitleRenderLine]) -> int:
        return sum(1 for line in lines if line.text and line.role != "spacer")

    @staticmethod
    def _trim_block_to_text_lines(
        lines: list[SubtitleRenderLine],
        max_text_lines: int,
    ) -> list[SubtitleRenderLine]:
        trimmed: list[SubtitleRenderLine] = []
        kept = 0
        for line in lines:
            if line.role == "spacer":
                if trimmed:
                    trimmed.append(line)
                continue
            if kept >= max_text_lines:
                break
            trimmed.append(line)
            kept += 1
        return trimmed

    @staticmethod
    def _trim_partial_block_to_text_lines(
        lines: list[SubtitleRenderLine],
        max_text_lines: int,
    ) -> list[SubtitleRenderLine]:
        budget = max(1, int(max_text_lines))
        text_lines = [line for line in lines if line.text and line.role != "spacer"]
        partial_lines = [line for line in text_lines if line.role != "source"]
        if not partial_lines:
            return text_lines[:budget]
        selected = partial_lines[:budget]
        remaining = budget - len(selected)
        if remaining > 0:
            selected = [line for line in text_lines if line.role == "source"][:remaining] + selected
        return selected

    @staticmethod
    def _flatten_blocks(blocks: list[list[SubtitleRenderLine]]) -> list[SubtitleRenderLine]:
        lines = [line for block in blocks for line in block]
        while lines and lines[-1].role == "spacer":
            lines.pop()
        while lines and lines[0].role == "spacer":
            lines.pop(0)
        return lines

    def _wrap_text(self, text: str) -> list[str]:
        remaining = " ".join(str(text or "").split())
        if not remaining:
            return []
        limit = self.line_char_limit
        chunks: list[str] = []
        while len(remaining) > limit:
            break_at = remaining.rfind(" ", 0, limit + 1)
            if break_at < max(8, limit // 2):
                break_at = limit
            chunk = remaining[:break_at].strip()
            if chunk:
                chunks.append(chunk)
            remaining = remaining[break_at:].strip()
        if remaining:
            chunks.append(remaining)
        return chunks

    def render(self, show_source: bool = False, show_stability: bool = True) -> str:
        return "\n".join(
            line.text for line in self.render_lines(show_source=show_source, show_stability=show_stability)
        ).strip()

    def render_recent(self, show_source: bool = False, show_stability: bool = True) -> str:
        return "\n".join(
            line.text for line in self.render_recent_lines(show_source=show_source, show_stability=show_stability)
        ).strip()

    @staticmethod
    def _normalize_stability(stability: str | None, status: str) -> str:
        value = str(stability or "").strip()
        if value:
            return value
        if status == "partial":
            return STABILITY_UNSTABLE
        return STABILITY_STABILIZING
