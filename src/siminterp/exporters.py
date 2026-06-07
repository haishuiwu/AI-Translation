from __future__ import annotations

from html import escape
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .session_memory import session_terms
from .segments import SegmentSnapshot, SessionSnapshot


@dataclass(frozen=True, slots=True)
class ExportResult:
    directory: Path
    files: dict[str, Path]


def export_session(
    snapshot: SessionSnapshot,
    directory: Path,
    *,
    basename: str | None = None,
    include_markdown: bool = True,
    include_html: bool = True,
) -> ExportResult:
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
    if include_markdown:
        files["markdown"] = directory / f"{basename}.md"
    if include_html:
        files["html"] = directory / f"{basename}.html"
    files["translation_txt"].write_text(render_translation_txt(snapshot), encoding="utf-8")
    files["source_txt"].write_text(render_source_txt(snapshot), encoding="utf-8")
    files["bilingual_txt"].write_text(render_bilingual_txt(snapshot), encoding="utf-8")
    files["srt"].write_text(render_srt(snapshot), encoding="utf-8")
    files["json"].write_text(render_session_json(snapshot), encoding="utf-8")
    if include_markdown:
        files["markdown"].write_text(render_markdown(snapshot), encoding="utf-8")
    if include_html:
        files["html"].write_text(render_html(snapshot), encoding="utf-8")
    return ExportResult(directory=directory, files=files)


def export_evaluation_report(report, directory: Path, *, basename: str | None = None) -> ExportResult:
    from .evaluation import render_evaluation_report_json, render_evaluation_report_markdown

    directory = Path(directory).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    basename = basename or "evaluation-report"
    files = {
        "json": directory / f"{basename}.json",
        "markdown": directory / f"{basename}.md",
    }
    files["json"].write_text(render_evaluation_report_json(report), encoding="utf-8")
    files["markdown"].write_text(render_evaluation_report_markdown(report), encoding="utf-8")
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
        "bookmarks": [_bookmark_to_dict(segment) for segment in _bookmarked_segments(snapshot)],
        "segments": [_segment_to_dict(segment) for segment in _exportable_segments(snapshot)],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def render_markdown(snapshot: SessionSnapshot) -> str:
    segments = _exportable_segments(snapshot)
    bookmarks = _bookmarked_segments(snapshot)
    revisions = _revision_items(segments)
    terms = session_terms(snapshot)
    lines = [
        "# 会话报告",
        "",
        f"- 创建时间：{snapshot.created_at.isoformat(timespec='seconds')}",
        f"- 导出时间：{snapshot.exported_at.isoformat(timespec='seconds')}",
        f"- 片段数：{len(segments)}",
        f"- 书签数：{len(bookmarks)}",
        f"- 修正数：{len(revisions)}",
        "",
    ]
    if not segments:
        lines.extend(["当前会话没有可导出的片段。", ""])
        return "\n".join(lines).strip()

    lines.extend(
        [
            "## 时间轴",
            "",
            "| 时间 | Segment | 原文 | 译文 | 状态 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for index, segment in enumerate(segments):
        lines.append(
            "| {time} | `{segment_id}` | {source} | {translation} | {status} |".format(
                time=_markdown_cell(_segment_time_label(segments, index)),
                segment_id=segment.segment_id,
                source=_markdown_cell(segment.source_text),
                translation=_markdown_cell(segment.translated_text),
                status=_markdown_cell(_status_label(segment)),
            )
        )
    lines.append("")

    lines.extend(["## 书签", ""])
    if bookmarks:
        for index, segment in enumerate(bookmarks, start=1):
            lines.append(
                "{index}. `{segment_id}` {time} {translation}{note}".format(
                    index=index,
                    segment_id=segment.segment_id,
                    time=_segment_time_label(segments, segments.index(segment)),
                    translation=segment.translated_text or segment.source_text,
                    note=f"；备注：{segment.bookmark_note}" if segment.bookmark_note else "",
                )
            )
    else:
        lines.append("无")
    lines.append("")

    lines.extend(["## 修正", ""])
    if revisions:
        for index, (segment, revision) in enumerate(revisions, start=1):
            lines.append(
                "{index}. `{segment_id}` {revision_type}：{reason}".format(
                    index=index,
                    segment_id=segment.segment_id,
                    revision_type=revision.revision_type,
                    reason=revision.reason or "无",
                )
            )
            if revision.previous_source_text != revision.revised_source_text:
                lines.append(f"   原文：{revision.previous_source_text} -> {revision.revised_source_text}")
            if revision.previous_translated_text != revision.revised_translated_text:
                lines.append(
                    f"   译文：{revision.previous_translated_text} -> {revision.revised_translated_text}"
                )
    else:
        lines.append("无")
    lines.append("")

    lines.extend(["## 术语", ""])
    if terms:
        lines.extend(f"- {term}" for term in terms)
    else:
        lines.append("无")
    lines.append("")
    return "\n".join(lines).strip()


def render_html(snapshot: SessionSnapshot) -> str:
    segments = _exportable_segments(snapshot)
    bookmarks = _bookmarked_segments(snapshot)
    revisions = _revision_items(segments)
    terms = session_terms(snapshot)
    timeline_rows = "\n".join(_html_timeline_row(segments, index, segment) for index, segment in enumerate(segments))
    bookmark_items = "\n".join(_html_bookmark_item(segments, segment) for segment in bookmarks) or "<p>无</p>"
    revision_items = "\n".join(_html_revision_item(segment, revision) for segment, revision in revisions) or "<p>无</p>"
    term_items = "\n".join(f"<li>{escape(term)}</li>" for term in terms) or "<li>无</li>"
    empty_note = "" if segments else "<p class=\"empty\">当前会话没有可导出的片段。</p>"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>会话报告</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #172033;
      --muted: #61718a;
      --line: #d8e0ea;
      --panel: #f8fbff;
      --accent: #0f766e;
      --accent-soft: #e6f5f2;
      --mark: #fff7ed;
    }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
      color: var(--ink);
      background: #eef3f8;
      line-height: 1.55;
    }}
    main {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 32px 20px 48px;
    }}
    header {{
      border-bottom: 1px solid var(--line);
      padding-bottom: 18px;
      margin-bottom: 22px;
    }}
    h1, h2 {{
      margin: 0;
      letter-spacing: 0;
    }}
    h1 {{
      font-size: 28px;
    }}
    h2 {{
      font-size: 19px;
      margin-bottom: 12px;
    }}
    .meta {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 8px 16px;
      margin-top: 14px;
      color: var(--muted);
      font-size: 14px;
    }}
    section {{
      background: #ffffff;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 18px;
      margin-top: 16px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 14px;
    }}
    th, td {{
      border-bottom: 1px solid var(--line);
      padding: 10px;
      text-align: left;
      vertical-align: top;
    }}
    th {{
      background: var(--panel);
      color: #334155;
      font-weight: 700;
    }}
    tbody tr.bookmarked {{
      background: var(--mark);
    }}
    .segment-id {{
      font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
      white-space: nowrap;
      color: var(--accent);
    }}
    .status {{
      display: inline-block;
      border-radius: 999px;
      padding: 2px 8px;
      background: var(--accent-soft);
      color: var(--accent);
      font-size: 12px;
      font-weight: 700;
    }}
    .bookmark-note, .muted {{
      color: var(--muted);
    }}
    .revision, .bookmark {{
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      margin: 10px 0;
      background: var(--panel);
    }}
    ul {{
      margin: 8px 0 0;
      padding-left: 20px;
    }}
    .terms {{
      columns: 2 220px;
    }}
    .empty {{
      color: var(--muted);
    }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>会话报告</h1>
      <div class="meta">
        <div>创建时间：{escape(snapshot.created_at.isoformat(timespec="seconds"))}</div>
        <div>导出时间：{escape(snapshot.exported_at.isoformat(timespec="seconds"))}</div>
        <div>片段数：{len(segments)}</div>
        <div>书签数：{len(bookmarks)}</div>
        <div>修正数：{len(revisions)}</div>
      </div>
    </header>
    {empty_note}
    <section id="timeline">
      <h2>时间轴</h2>
      <table>
        <thead>
          <tr><th>时间</th><th>Segment</th><th>原文</th><th>译文</th><th>状态</th></tr>
        </thead>
        <tbody>
          {timeline_rows}
        </tbody>
      </table>
    </section>
    <section id="bookmarks">
      <h2>书签</h2>
      {bookmark_items}
    </section>
    <section id="revisions">
      <h2>修正</h2>
      {revision_items}
    </section>
    <section id="terms">
      <h2>术语</h2>
      <ul class="terms">
        {term_items}
      </ul>
    </section>
  </main>
</body>
</html>"""


def _exportable_segments(snapshot: SessionSnapshot) -> tuple[SegmentSnapshot, ...]:
    return tuple(segment for segment in snapshot.segments if segment.source_text or segment.translated_text)


def _bookmarked_segments(snapshot: SessionSnapshot) -> tuple[SegmentSnapshot, ...]:
    return tuple(segment for segment in _exportable_segments(snapshot) if segment.bookmark)


def _bookmark_to_dict(segment: SegmentSnapshot) -> dict[str, object]:
    return {
        "segment_id": segment.segment_id,
        "source_text": segment.source_text,
        "translated_text": segment.translated_text,
        "note": segment.bookmark_note,
        "start_ms": segment.start_ms,
        "end_ms": segment.end_ms,
    }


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


def _segment_time_label(segments: tuple[SegmentSnapshot, ...], index: int) -> str:
    segment = segments[index]
    if segment.start_ms is not None or segment.end_ms is not None:
        return _format_segment_ms_range(segment.start_ms, segment.end_ms)
    start_seconds = _segment_start_seconds(segments, index)
    end_seconds = _segment_end_seconds(segments, index, start_seconds)
    return f"{_format_report_seconds(start_seconds)}-{_format_report_seconds(end_seconds)}"


def _format_segment_ms_range(start_ms: int | None, end_ms: int | None) -> str:
    if start_ms is None:
        return f"until {_format_report_ms(end_ms)}"
    if end_ms is None:
        return _format_report_ms(start_ms)
    return f"{_format_report_ms(start_ms)}-{_format_report_ms(end_ms)}"


def _format_report_ms(value: int | None) -> str:
    return _format_report_seconds(max(0, int(value or 0)) / 1000)


def _format_report_seconds(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    total_seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds_value = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds_value:02d}.{ms:03d}"
    return f"{minutes:02d}:{seconds_value:02d}.{ms:03d}"


def _status_label(segment: SegmentSnapshot) -> str:
    labels = [segment.status]
    if segment.locked:
        labels.append("locked")
    if segment.bookmark:
        labels.append("bookmark")
    return " / ".join(label for label in labels if label)


def _revision_items(segments: tuple[SegmentSnapshot, ...]):
    return tuple(
        (segment, revision)
        for segment in segments
        for revision in segment.revision_history
    )


def _markdown_cell(value: str) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", "<br>").strip() or " "


def _html_timeline_row(segments: tuple[SegmentSnapshot, ...], index: int, segment: SegmentSnapshot) -> str:
    row_class = " class=\"bookmarked\"" if segment.bookmark else ""
    return (
        f"<tr{row_class}>"
        f"<td>{escape(_segment_time_label(segments, index))}</td>"
        f"<td><span class=\"segment-id\">{escape(segment.segment_id)}</span></td>"
        f"<td>{_html_multiline(segment.source_text)}</td>"
        f"<td>{_html_multiline(segment.translated_text)}</td>"
        f"<td><span class=\"status\">{escape(_status_label(segment))}</span></td>"
        "</tr>"
    )


def _html_bookmark_item(segments: tuple[SegmentSnapshot, ...], segment: SegmentSnapshot) -> str:
    index = segments.index(segment)
    note = f"<div class=\"bookmark-note\">备注：{escape(segment.bookmark_note)}</div>" if segment.bookmark_note else ""
    content = segment.translated_text or segment.source_text
    return (
        "<div class=\"bookmark\">"
        f"<div><span class=\"segment-id\">{escape(segment.segment_id)}</span> "
        f"<span class=\"muted\">{escape(_segment_time_label(segments, index))}</span></div>"
        f"<div>{_html_multiline(content)}</div>"
        f"{note}"
        "</div>"
    )


def _html_revision_item(segment: SegmentSnapshot, revision) -> str:
    source_change = ""
    if revision.previous_source_text != revision.revised_source_text:
        source_change = (
            "<div><strong>原文：</strong>"
            f"{_html_multiline(revision.previous_source_text)} -> {_html_multiline(revision.revised_source_text)}</div>"
        )
    translation_change = ""
    if revision.previous_translated_text != revision.revised_translated_text:
        translation_change = (
            "<div><strong>译文：</strong>"
            f"{_html_multiline(revision.previous_translated_text)} -> {_html_multiline(revision.revised_translated_text)}</div>"
        )
    reason = escape(revision.reason or "无")
    return (
        "<div class=\"revision\">"
        f"<div><span class=\"segment-id\">{escape(segment.segment_id)}</span> "
        f"<span class=\"status\">{escape(revision.revision_type)}</span></div>"
        f"<div><strong>原因：</strong>{reason}</div>"
        f"{source_change}{translation_change}"
        "</div>"
    )


def _html_multiline(value: str) -> str:
    escaped = escape(str(value or "").strip())
    return escaped.replace("\n", "<br>") if escaped else ""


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
        "bookmark": segment.bookmark,
        "bookmark_note": segment.bookmark_note,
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
                "reason": revision.reason,
                "created_at": revision.created_at.isoformat(timespec="seconds"),
            }
            for revision in segment.revision_history
        ],
    }
