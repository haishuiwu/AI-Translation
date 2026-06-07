from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

from .events import STABILITY_STABLE, STABILITY_STABILIZING, STABILITY_UNSTABLE


@dataclass(frozen=True, slots=True)
class SubtitleEntry:
    segment_id: str
    source_text: str
    translated_text: str
    status: str = "translated"
    version: int = 1
    stability: str = STABILITY_UNSTABLE
    locked: bool = False


@dataclass(frozen=True, slots=True)
class SubtitleRenderLine:
    text: str
    role: str = "translated"


class SubtitleBuffer:
    """Keep the current recording subtitle transcript and recent subtitle view."""

    def __init__(self, max_lines: int = 4) -> None:
        self.max_lines = self._normalize_max_lines(max_lines)
        self._entries: list[SubtitleEntry] = []

    @staticmethod
    def _normalize_max_lines(value: int) -> int:
        return max(3, min(6, int(value)))

    def set_max_lines(self, max_lines: int) -> None:
        self.max_lines = self._normalize_max_lines(max_lines)

    def append(
        self,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str = "translated",
        version: int = 1,
        stability: str | None = None,
        locked: bool | None = None,
    ) -> List[SubtitleEntry]:
        translated = translated_text.strip()
        segment_id = segment_id.strip()
        if any(entry.segment_id == segment_id for entry in self._entries):
            return self.update(
                segment_id,
                source_text,
                translated,
                status,
                version=version,
                stability=stability,
                locked=locked,
            )
        if translated:
            self._entries.append(
                SubtitleEntry(
                    segment_id,
                    source_text.strip(),
                    translated,
                    status,
                    max(1, int(version)),
                    self._normalize_stability(stability, status),
                    bool(locked) if locked is not None else False,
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
    ) -> List[SubtitleEntry]:
        translated = translated_text.strip()
        if not segment_id or not translated:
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
                    updated.append(
                        SubtitleEntry(
                            segment_id,
                            source_text.strip(),
                            translated,
                            status,
                            version,
                            self._normalize_stability(stability, status),
                            next_locked,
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
                    source_text.strip(),
                    translated,
                    status,
                    version,
                    self._normalize_stability(stability, status),
                    bool(locked) if locked is not None else False,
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

    def render_lines(self, show_source: bool = False) -> List[SubtitleRenderLine]:
        return self.render_session_lines(show_source=show_source)

    def render_session_lines(self, show_source: bool = False) -> List[SubtitleRenderLine]:
        return self._render_entries(self._entries, show_source=show_source)

    def render_recent_lines(self, show_source: bool = False) -> List[SubtitleRenderLine]:
        return self._render_entries(self.recent_entries(), show_source=show_source)

    def _render_entries(
        self,
        entries: Iterable[SubtitleEntry],
        *,
        show_source: bool = False,
    ) -> List[SubtitleRenderLine]:
        lines: list[SubtitleRenderLine] = []
        for entry in entries:
            if show_source and entry.source_text:
                lines.append(SubtitleRenderLine(entry.source_text, "source"))
            if entry.locked:
                text = f"[已锁定] {entry.translated_text}"
                role = "locked"
            elif entry.status == "revised":
                text = f"[已修正] {entry.translated_text}"
                role = "revised"
            elif entry.status == "partial":
                text = f"[临时] {entry.translated_text}"
                role = "unstable"
            elif entry.stability == STABILITY_STABLE:
                text = entry.translated_text
                role = "stable"
            elif entry.status == "final":
                text = entry.translated_text
                role = "final"
            else:
                text = entry.translated_text
                role = "translated"
            lines.append(SubtitleRenderLine(text, role))
            lines.append(SubtitleRenderLine("", "spacer"))
        if lines and lines[-1].role == "spacer":
            lines.pop()
        return lines

    def render(self, show_source: bool = False) -> str:
        return "\n".join(line.text for line in self.render_lines(show_source=show_source)).strip()

    def render_recent(self, show_source: bool = False) -> str:
        return "\n".join(line.text for line in self.render_recent_lines(show_source=show_source)).strip()

    @staticmethod
    def _normalize_stability(stability: str | None, status: str) -> str:
        value = str(stability or "").strip()
        if value:
            return value
        if status == "partial":
            return STABILITY_UNSTABLE
        return STABILITY_STABILIZING
