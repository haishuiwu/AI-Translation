from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .segments import SegmentSnapshot, SessionSnapshot


@dataclass(frozen=True, slots=True)
class ExportResult:
    directory: Path
    files: dict[str, Path]


def export_session(snapshot: SessionSnapshot, directory: Path, *, basename: str | None = None) -> ExportResult:
    directory = Path(directory).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    basename = basename or f"session-{snapshot.created_at.strftime('%Y%m%d-%H%M%S')}"

    files = {
        "translation_txt": directory / f"{basename}-zh.txt",
        "source_txt": directory / f"{basename}-source.txt",
        "bilingual_txt": directory / f"{basename}-bilingual.txt",
        "srt": directory / f"{basename}.srt",
        "json": directory / f"{basename}.json",
    }
    files["translation_txt"].write_text(render_translation_txt(snapshot), encoding="utf-8")
    files["source_txt"].write_text(render_source_txt(snapshot), encoding="utf-8")
    files["bilingual_txt"].write_text(render_bilingual_txt(snapshot), encoding="utf-8")
    files["srt"].write_text(render_srt(snapshot), encoding="utf-8")
    files["json"].write_text(render_session_json(snapshot), encoding="utf-8")
    return ExportResult(directory=directory, files=files)


def render_translation_txt(snapshot: SessionSnapshot) -> str:
    return "\n".join(segment.translated_text for segment in _exportable_segments(snapshot)).strip()


def render_source_txt(snapshot: SessionSnapshot) -> str:
    return "\n".join(segment.source_text for segment in _exportable_segments(snapshot)).strip()


def render_bilingual_txt(snapshot: SessionSnapshot) -> str:
    blocks: list[str] = []
    for segment in _exportable_segments(snapshot):
        blocks.append(f"{segment.source_text}\n{segment.translated_text}".strip())
    return "\n\n".join(block for block in blocks if block).strip()


def render_srt(snapshot: SessionSnapshot) -> str:
    segments = _exportable_segments(snapshot)
    lines: list[str] = []
    for index, segment in enumerate(segments, start=1):
        start_seconds = _segment_start_seconds(segments, index - 1)
        end_seconds = _segment_end_seconds(segments, index - 1, start_seconds)
        lines.append(str(index))
        lines.append(f"{_format_srt_time(start_seconds)} --> {_format_srt_time(end_seconds)}")
        lines.append(segment.translated_text)
        lines.append("")
    return "\n".join(lines).strip()


def render_session_json(snapshot: SessionSnapshot) -> str:
    payload = {
        "created_at": snapshot.created_at.isoformat(timespec="seconds"),
        "exported_at": snapshot.exported_at.isoformat(timespec="seconds"),
        "segment_count": len(_exportable_segments(snapshot)),
        "segments": [_segment_to_dict(segment) for segment in _exportable_segments(snapshot)],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _exportable_segments(snapshot: SessionSnapshot) -> tuple[SegmentSnapshot, ...]:
    return tuple(segment for segment in snapshot.segments if segment.source_text or segment.translated_text)


def _segment_start_seconds(segments: tuple[SegmentSnapshot, ...], index: int) -> float:
    if index <= 0:
        return 0.0
    current = segments[index].created_at
    first = segments[0].created_at
    delta = (current - first).total_seconds()
    if delta > 0:
        return delta
    return index * 3.0


def _segment_end_seconds(
    segments: tuple[SegmentSnapshot, ...],
    index: int,
    start_seconds: float,
) -> float:
    if index + 1 < len(segments):
        next_start = _segment_start_seconds(segments, index + 1)
        if next_start > start_seconds:
            return max(start_seconds + 1.0, next_start)
    updated_delta = (segments[index].updated_at - segments[0].created_at).total_seconds()
    if updated_delta > start_seconds:
        return max(start_seconds + 1.0, updated_delta)
    return start_seconds + 3.0


def _format_srt_time(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds_value, milliseconds_value = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds_value:02d},{milliseconds_value:03d}"


def _segment_to_dict(segment: SegmentSnapshot) -> dict[str, object]:
    return {
        "segment_id": segment.segment_id,
        "source_text": segment.source_text,
        "translated_text": segment.translated_text,
        "status": segment.status,
        "version": segment.version,
        "source_version": segment.source_version,
        "translation_version": segment.translation_version,
        "stability": segment.stability,
        "locked": segment.locked,
        "start_ms": segment.start_ms,
        "end_ms": segment.end_ms,
        "provider": segment.provider,
        "confidence": segment.confidence,
        "revision_count": segment.revision_count,
        "created_at": segment.created_at.isoformat(timespec="seconds"),
        "updated_at": segment.updated_at.isoformat(timespec="seconds"),
        "revision_history": [
            {
                "segment_id": revision.segment_id,
                "revision_type": revision.revision_type,
                "previous_source_text": revision.previous_source_text,
                "revised_source_text": revision.revised_source_text,
                "previous_translated_text": revision.previous_translated_text,
                "revised_translated_text": revision.revised_translated_text,
                "created_at": revision.created_at.isoformat(timespec="seconds"),
            }
            for revision in segment.revision_history
        ],
    }
