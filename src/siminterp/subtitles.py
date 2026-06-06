from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque, List


@dataclass(frozen=True, slots=True)
class SubtitleEntry:
    segment_id: str
    source_text: str
    translated_text: str
    status: str = "translated"


@dataclass(frozen=True, slots=True)
class SubtitleRenderLine:
    text: str
    role: str = "translated"


class SubtitleBuffer:
    """Keep the recent subtitle lines shown by the main UI and subtitle window."""

    def __init__(self, max_lines: int = 4) -> None:
        self.max_lines = max(3, min(6, int(max_lines)))
        self._entries: Deque[SubtitleEntry] = deque(maxlen=self.max_lines)

    def append(
        self,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str = "translated",
    ) -> List[SubtitleEntry]:
        translated = translated_text.strip()
        if translated:
            self._entries.append(SubtitleEntry(segment_id.strip(), source_text.strip(), translated, status))
        return self.entries()

    def update(
        self,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str = "revised",
    ) -> List[SubtitleEntry]:
        translated = translated_text.strip()
        if not segment_id or not translated:
            return self.entries()
        updated: Deque[SubtitleEntry] = deque(maxlen=self.max_lines)
        found = False
        for entry in self._entries:
            if entry.segment_id == segment_id:
                updated.append(SubtitleEntry(segment_id, source_text.strip(), translated, status))
                found = True
            else:
                updated.append(entry)
        self._entries = updated
        if not found:
            self._entries.append(SubtitleEntry(segment_id, source_text.strip(), translated, status))
        return self.entries()

    def clear(self) -> None:
        self._entries.clear()

    def entries(self) -> List[SubtitleEntry]:
        return list(self._entries)

    def render_lines(self, show_source: bool = False) -> List[SubtitleRenderLine]:
        lines: list[SubtitleRenderLine] = []
        for entry in self._entries:
            if show_source and entry.source_text:
                lines.append(SubtitleRenderLine(entry.source_text, "source"))
            if entry.status == "revised":
                text = f"[已修正] {entry.translated_text}"
                role = "revised"
            elif entry.status == "partial":
                text = f"[临时] {entry.translated_text}"
                role = "partial"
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
