from __future__ import annotations

import json
from collections.abc import Iterable as IterableABC, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Iterable

from .audio.metrics import PipelineMetrics

SENSITIVE_CONFIG_KEYS = ("api_key", "apikey", "token", "secret", "password", "authorization")
DEFAULT_REGRESSION_THRESHOLDS = {
    "average_partial_latency_ms": 150.0,
    "average_final_latency_ms": 250.0,
    "average_translation_latency_ms": 150.0,
    "average_revision_latency_ms": 250.0,
    "subtitle_duplicate_rate": 0.05,
    "stale_event_dropped_count": 1.0,
    "average_lagging_ms": 250.0,
    "average_proportion": 0.1,
}


@dataclass(frozen=True, slots=True)
class RealtimeMetricSample:
    segment_id: str = ""
    status: str = ""
    source_start_ms: float | None = None
    source_end_ms: float | None = None
    emitted_at_ms: float | None = None
    partial_latency_ms: float | None = None
    final_latency_ms: float | None = None
    translation_latency_ms: float | None = None
    revision_latency_ms: float | None = None
    subtitle_text: str = ""


@dataclass(frozen=True, slots=True)
class RealtimeEvaluationSummary:
    sample_count: int = 0
    partial_sample_count: int = 0
    final_sample_count: int = 0
    revision_sample_count: int = 0
    average_partial_latency_ms: float | None = None
    average_final_latency_ms: float | None = None
    average_translation_latency_ms: float | None = None
    average_revision_latency_ms: float | None = None
    subtitle_duplicate_rate: float = 0.0
    stale_event_dropped_count: int = 0
    average_lagging_ms: float | None = None
    average_proportion: float | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class EvaluationAudioStatus:
    fixture_id: str
    audio_path: Path | None
    available: bool
    skip_reason: str = ""


@dataclass(frozen=True, slots=True)
class EvaluationFixture:
    fixture_id: str
    title: str
    scenario_tags: tuple[str, ...] = ()
    source_language: str = "auto"
    target_language: str = "zh"
    text: str = ""
    audio_path: str = ""
    expected_terms: tuple[str, ...] = ()
    notes: str = ""

    @property
    def has_text(self) -> bool:
        return bool(self.text.strip())

    @property
    def has_audio(self) -> bool:
        return bool(self.audio_path.strip())

    def resolved_audio_path(self, base_dir: Path | None = None) -> Path | None:
        if not self.has_audio:
            return None
        path = Path(self.audio_path)
        if path.is_absolute():
            return path
        return (base_dir or Path.cwd()) / path

    def audio_status(self, base_dir: Path | None = None) -> EvaluationAudioStatus:
        path = self.resolved_audio_path(base_dir)
        if path is None:
            return EvaluationAudioStatus(
                fixture_id=self.fixture_id,
                audio_path=None,
                available=False,
                skip_reason="没有配置音频文件路径。",
            )
        if not path.exists():
            return EvaluationAudioStatus(
                fixture_id=self.fixture_id,
                audio_path=path,
                available=False,
                skip_reason=f"音频文件不存在，跳过音频评估：{path}",
            )
        return EvaluationAudioStatus(fixture_id=self.fixture_id, audio_path=path, available=True)


@dataclass(frozen=True, slots=True)
class EvaluationManifest:
    manifest_version: int
    description: str
    fixtures: tuple[EvaluationFixture, ...]
    source_path: Path | None = None

    @property
    def text_fixtures(self) -> tuple[EvaluationFixture, ...]:
        return tuple(fixture for fixture in self.fixtures if fixture.has_text)

    @property
    def audio_fixtures(self) -> tuple[EvaluationFixture, ...]:
        return tuple(fixture for fixture in self.fixtures if fixture.has_audio)

    def audio_statuses(self) -> tuple[EvaluationAudioStatus, ...]:
        base_dir = self.source_path.parent if self.source_path is not None else Path.cwd()
        return tuple(fixture.audio_status(base_dir) for fixture in self.audio_fixtures)


@dataclass(frozen=True, slots=True)
class EvaluationReportRun:
    run_id: str
    metrics: RealtimeEvaluationSummary
    config: dict[str, object]
    provider: str = ""
    model: str = ""
    scenario: str = ""
    fixture_ids: tuple[str, ...] = ()
    skipped_fixture_ids: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    created_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "created_at": self.created_at.isoformat(timespec="seconds"),
            "provider": self.provider,
            "model": self.model,
            "scenario": self.scenario,
            "fixture_ids": list(self.fixture_ids),
            "skipped_fixture_ids": list(self.skipped_fixture_ids),
            "notes": list(self.notes),
            "config": self.config,
            "metrics": self.metrics.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class EvaluationRegressionFinding:
    metric: str
    baseline_value: float | None
    current_value: float | None
    delta: float | None
    threshold: float
    regression: bool

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    runs: tuple[EvaluationReportRun, ...]
    comparisons: tuple[EvaluationRegressionFinding, ...] = ()
    generated_at: datetime = field(default_factory=datetime.now)

    @property
    def has_regression(self) -> bool:
        return any(finding.regression for finding in self.comparisons)

    def to_dict(self) -> dict[str, object]:
        return {
            "generated_at": self.generated_at.isoformat(timespec="seconds"),
            "has_regression": self.has_regression,
            "runs": [run.to_dict() for run in self.runs],
            "comparisons": [finding.to_dict() for finding in self.comparisons],
        }


class RealtimeEvaluationState:
    """Collect realtime interpretation metrics without coupling to the pipeline."""

    def __init__(self) -> None:
        self._samples: list[RealtimeMetricSample] = []
        self._stale_event_dropped_count = 0

    def observe_sample(self, sample: RealtimeMetricSample) -> RealtimeEvaluationSummary:
        self._samples.append(sample)
        return self.snapshot()

    def observe_pipeline(self, metrics: PipelineMetrics) -> RealtimeEvaluationSummary:
        sample = sample_from_pipeline_metrics(metrics)
        if sample is not None:
            self._samples.append(sample)
        if metrics.stage == "stale_event_dropped":
            self._stale_event_dropped_count += 1
        return self.snapshot()

    def add_stale_event_dropped(self, count: int = 1) -> RealtimeEvaluationSummary:
        self._stale_event_dropped_count += max(0, int(count))
        return self.snapshot()

    def reset(self) -> RealtimeEvaluationSummary:
        self.__init__()
        return self.snapshot()

    def snapshot(self) -> RealtimeEvaluationSummary:
        return evaluate_realtime_metrics(
            self._samples,
            stale_event_dropped_count=self._stale_event_dropped_count,
        )


def sample_from_pipeline_metrics(metrics: PipelineMetrics) -> RealtimeMetricSample | None:
    stage = str(metrics.stage or "").strip()
    if stage in {"partial_translation", "translation_partial"}:
        return RealtimeMetricSample(
            status="partial",
            partial_latency_ms=_positive_float_or_none(metrics.total_ms),
            translation_latency_ms=_positive_float_or_none(metrics.translation_ms),
        )
    if stage == "translation":
        return RealtimeMetricSample(
            status="final",
            final_latency_ms=_positive_float_or_none(metrics.total_ms),
            translation_latency_ms=_positive_float_or_none(metrics.translation_ms),
        )
    if stage.startswith("revision"):
        return RealtimeMetricSample(
            status="revised",
            revision_latency_ms=_positive_float_or_none(metrics.total_ms),
            translation_latency_ms=_positive_float_or_none(metrics.translation_ms),
        )
    return None


def evaluate_realtime_metrics(
    samples: Iterable[RealtimeMetricSample],
    *,
    stale_event_dropped_count: int = 0,
) -> RealtimeEvaluationSummary:
    sample_tuple = tuple(samples)
    partial_latencies = _values(sample.partial_latency_ms for sample in sample_tuple)
    final_latencies = _values(sample.final_latency_ms for sample in sample_tuple)
    translation_latencies = _values(sample.translation_latency_ms for sample in sample_tuple)
    revision_latencies = _values(sample.revision_latency_ms for sample in sample_tuple)
    lagging_values = _values(_sample_lagging_ms(sample) for sample in sample_tuple)
    proportion_values = _values(_sample_average_proportion(sample) for sample in sample_tuple)
    return RealtimeEvaluationSummary(
        sample_count=len(sample_tuple),
        partial_sample_count=len(partial_latencies),
        final_sample_count=len(final_latencies),
        revision_sample_count=len(revision_latencies),
        average_partial_latency_ms=_average(partial_latencies),
        average_final_latency_ms=_average(final_latencies),
        average_translation_latency_ms=_average(translation_latencies),
        average_revision_latency_ms=_average(revision_latencies),
        subtitle_duplicate_rate=_subtitle_duplicate_rate(sample_tuple),
        stale_event_dropped_count=max(0, int(stale_event_dropped_count)),
        average_lagging_ms=_average(lagging_values),
        average_proportion=_average(proportion_values),
    )


def build_evaluation_report_run(
    run_id: str,
    metrics: RealtimeEvaluationSummary,
    *,
    config: object | None = None,
    provider: str = "",
    model: str = "",
    scenario: str = "",
    fixture_ids: Iterable[str] = (),
    skipped_fixture_ids: Iterable[str] = (),
    notes: Iterable[str] = (),
    created_at: datetime | None = None,
) -> EvaluationReportRun:
    return EvaluationReportRun(
        run_id=str(run_id or "run").strip() or "run",
        metrics=metrics,
        config=sanitize_evaluation_config(config),
        provider=str(provider or "").strip(),
        model=str(model or "").strip(),
        scenario=str(scenario or "").strip(),
        fixture_ids=_string_tuple(fixture_ids),
        skipped_fixture_ids=_string_tuple(skipped_fixture_ids),
        notes=_string_tuple(notes),
        created_at=created_at or datetime.now(),
    )


def build_fixture_readiness_evaluation_run(
    manifest: EvaluationManifest,
    *,
    run_id: str | None = None,
    config: object | None = None,
    created_at: datetime | None = None,
) -> EvaluationReportRun:
    audio_statuses = manifest.audio_statuses()
    skipped = tuple(status.fixture_id for status in audio_statuses if not status.available)
    available_audio = tuple(status.fixture_id for status in audio_statuses if status.available)
    notes = [
        f"text fixtures: {len(manifest.text_fixtures)}",
        f"audio fixtures: {len(manifest.audio_fixtures)}",
        f"available audio fixtures: {len(available_audio)}",
    ]
    notes.extend(f"{status.fixture_id}: {status.skip_reason}" for status in audio_statuses if status.skip_reason)
    metrics = RealtimeEvaluationSummary(
        sample_count=len(manifest.fixtures),
        final_sample_count=len(manifest.text_fixtures) + len(available_audio),
    )
    return build_evaluation_report_run(
        run_id or "fixture-readiness",
        metrics,
        config=config,
        provider=str(getattr(config, "asr_provider", "") or ""),
        model=str(getattr(config, "openai_model", "") or ""),
        scenario=str(getattr(config, "scenario_preset", "") or ""),
        fixture_ids=(fixture.fixture_id for fixture in manifest.fixtures),
        skipped_fixture_ids=skipped,
        notes=notes,
        created_at=created_at,
    )


def build_fixture_readiness_evaluation_report(
    manifest: EvaluationManifest,
    *,
    config: object | None = None,
    run_id: str | None = None,
    baseline_report_path: str | Path | None = None,
    generated_at: datetime | None = None,
) -> EvaluationReport:
    current = build_fixture_readiness_evaluation_run(manifest, run_id=run_id, config=config)
    if baseline_report_path:
        baseline_report = load_evaluation_report_json(baseline_report_path)
        if baseline_report.runs:
            return build_evaluation_report(
                (baseline_report.runs[-1], current),
                generated_at=generated_at,
            )
    return build_evaluation_report((current,), generated_at=generated_at)


def build_evaluation_report(
    runs: Iterable[EvaluationReportRun],
    *,
    baseline_run_id: str | None = None,
    current_run_id: str | None = None,
    thresholds: Mapping[str, float] | None = None,
    generated_at: datetime | None = None,
) -> EvaluationReport:
    run_tuple = tuple(runs)
    comparisons: tuple[EvaluationRegressionFinding, ...] = ()
    if len(run_tuple) >= 2:
        baseline = _find_report_run(run_tuple, baseline_run_id) if baseline_run_id else run_tuple[0]
        current = _find_report_run(run_tuple, current_run_id) if current_run_id else run_tuple[-1]
        comparisons = compare_evaluation_runs(baseline, current, thresholds=thresholds)
    return EvaluationReport(
        runs=run_tuple,
        comparisons=comparisons,
        generated_at=generated_at or datetime.now(),
    )


def compare_evaluation_runs(
    baseline: EvaluationReportRun,
    current: EvaluationReportRun,
    *,
    thresholds: Mapping[str, float] | None = None,
) -> tuple[EvaluationRegressionFinding, ...]:
    thresholds = {**DEFAULT_REGRESSION_THRESHOLDS, **dict(thresholds or {})}
    findings: list[EvaluationRegressionFinding] = []
    for metric, threshold in thresholds.items():
        baseline_value = _metric_value(baseline.metrics, metric)
        current_value = _metric_value(current.metrics, metric)
        delta = None
        regression = False
        if baseline_value is not None and current_value is not None:
            delta = current_value - baseline_value
            regression = delta > float(threshold)
        findings.append(
            EvaluationRegressionFinding(
                metric=metric,
                baseline_value=baseline_value,
                current_value=current_value,
                delta=delta,
                threshold=float(threshold),
                regression=regression,
            )
        )
    return tuple(findings)


def render_evaluation_report_json(report: EvaluationReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def render_evaluation_report_markdown(report: EvaluationReport) -> str:
    lines = [
        "# 实时传译评估报告",
        "",
        f"- 生成时间：{report.generated_at.isoformat(timespec='seconds')}",
        f"- 运行次数：{len(report.runs)}",
        f"- 结果：{'发现明显回退' if report.has_regression else '未发现明显回退'}",
        "",
        "## 运行摘要",
        "",
        "| Run | Provider | Model | 场景 | Final 延迟 | 翻译延迟 | Lagging | AP | 重复率 | Stale Drop |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    if report.runs:
        for run in report.runs:
            metrics = run.metrics
            lines.append(
                "| {run_id} | {provider} | {model} | {scenario} | {final} | {translation} | {lagging} | {ap} | {duplicate} | {stale} |".format(
                    run_id=_markdown_cell(run.run_id),
                    provider=_markdown_cell(run.provider or "unknown"),
                    model=_markdown_cell(run.model or "unknown"),
                    scenario=_markdown_cell(run.scenario or "general"),
                    final=_format_metric_ms(metrics.average_final_latency_ms),
                    translation=_format_metric_ms(metrics.average_translation_latency_ms),
                    lagging=_format_metric_ms(metrics.average_lagging_ms),
                    ap=_format_metric_ratio(metrics.average_proportion),
                    duplicate=_format_metric_ratio(metrics.subtitle_duplicate_rate),
                    stale=str(metrics.stale_event_dropped_count),
                )
            )
    else:
        lines.append("| 无 | unknown | unknown | general | -- | -- | -- | -- | -- | 0 |")
    lines.append("")

    lines.extend(["## 配置", ""])
    if report.runs:
        for run in report.runs:
            lines.append(f"### {run.run_id}")
            if run.fixture_ids:
                lines.append(f"- Fixtures：{', '.join(run.fixture_ids)}")
            if run.skipped_fixture_ids:
                lines.append(f"- 跳过 Fixtures：{', '.join(run.skipped_fixture_ids)}")
            for note in run.notes:
                lines.append(f"- {note}")
            if run.config:
                for key, value in sorted(run.config.items()):
                    lines.append(f"- `{key}`：{value}")
            else:
                lines.append("- 无")
            lines.append("")
    else:
        lines.append("无")
        lines.append("")

    lines.extend(["## 回归对比", ""])
    if report.comparisons:
        lines.extend(
            [
                "| 指标 | Baseline | Current | Delta | 阈值 | 状态 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for finding in report.comparisons:
            lines.append(
                "| {metric} | {baseline} | {current} | {delta} | {threshold} | {status} |".format(
                    metric=finding.metric,
                    baseline=_format_metric_number(finding.baseline_value),
                    current=_format_metric_number(finding.current_value),
                    delta=_format_metric_number(finding.delta),
                    threshold=_format_metric_number(finding.threshold),
                    status="明显回退" if finding.regression else "正常",
                )
            )
    else:
        lines.append("无可对比运行。")
    lines.append("")
    return "\n".join(lines).strip()


def sanitize_evaluation_config(config: object | None) -> dict[str, object]:
    if config is None:
        return {}
    if isinstance(config, Mapping):
        items = config.items()
    else:
        items = (
            (name, getattr(config, name))
            for name in dir(config)
            if not name.startswith("_") and not callable(getattr(config, name, None))
        )
    sanitized: dict[str, object] = {}
    for key, value in items:
        key_text = str(key)
        if _is_sensitive_config_key(key_text):
            sanitized[key_text] = "[redacted]"
            continue
        sanitized[key_text] = _json_safe_value(value)
    return sanitized


def default_evaluation_manifest_path() -> Path:
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "evaluation_manifest.json"


def load_default_evaluation_manifest() -> EvaluationManifest:
    return load_evaluation_manifest(default_evaluation_manifest_path())


def load_evaluation_manifest(path: str | Path) -> EvaluationManifest:
    path = Path(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Evaluation manifest must be a JSON object.")
    fixtures_payload = payload.get("fixtures", ())
    if not isinstance(fixtures_payload, list):
        raise ValueError("Evaluation manifest field 'fixtures' must be a list.")
    fixtures = tuple(_parse_evaluation_fixture(item) for item in fixtures_payload)
    return EvaluationManifest(
        manifest_version=max(1, int(payload.get("manifest_version", 1))),
        description=str(payload.get("description", "") or "").strip(),
        fixtures=fixtures,
        source_path=path,
    )


def load_evaluation_report_json(path: str | Path) -> EvaluationReport:
    path = Path(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Evaluation report must be a JSON object.")
    runs_payload = payload.get("runs", ())
    if not isinstance(runs_payload, list):
        raise ValueError("Evaluation report field 'runs' must be a list.")
    return EvaluationReport(
        runs=tuple(_parse_evaluation_report_run(item) for item in runs_payload),
        generated_at=_parse_datetime(payload.get("generated_at")) or datetime.now(),
    )


def _parse_evaluation_fixture(item: object) -> EvaluationFixture:
    if not isinstance(item, dict):
        raise ValueError("Each evaluation fixture must be a JSON object.")
    fixture_id = str(item.get("id", item.get("fixture_id", "")) or "").strip()
    if not fixture_id:
        raise ValueError("Evaluation fixture requires an id.")
    fixture = EvaluationFixture(
        fixture_id=fixture_id,
        title=str(item.get("title", fixture_id) or "").strip() or fixture_id,
        scenario_tags=_string_tuple(item.get("scenario_tags", ())),
        source_language=str(item.get("source_language", "auto") or "auto").strip(),
        target_language=str(item.get("target_language", "zh") or "zh").strip(),
        text=str(item.get("text", "") or "").strip(),
        audio_path=str(item.get("audio_path", "") or "").strip(),
        expected_terms=_string_tuple(item.get("expected_terms", ())),
        notes=str(item.get("notes", "") or "").strip(),
    )
    if not fixture.has_text and not fixture.has_audio:
        raise ValueError(f"Evaluation fixture {fixture.fixture_id!r} must provide text or audio_path.")
    return fixture


def _parse_evaluation_report_run(item: object) -> EvaluationReportRun:
    if not isinstance(item, dict):
        raise ValueError("Each evaluation report run must be a JSON object.")
    metrics = _parse_evaluation_summary(item.get("metrics", {}))
    created_at = _parse_datetime(item.get("created_at")) or datetime.now()
    return build_evaluation_report_run(
        str(item.get("run_id", "run") or "run"),
        metrics,
        config=item.get("config", {}) if isinstance(item.get("config", {}), dict) else {},
        provider=str(item.get("provider", "") or ""),
        model=str(item.get("model", "") or ""),
        scenario=str(item.get("scenario", "") or ""),
        fixture_ids=_string_tuple(item.get("fixture_ids", ())),
        skipped_fixture_ids=_string_tuple(item.get("skipped_fixture_ids", ())),
        notes=_string_tuple(item.get("notes", ())),
        created_at=created_at,
    )


def _parse_evaluation_summary(value: object) -> RealtimeEvaluationSummary:
    if not isinstance(value, dict):
        return RealtimeEvaluationSummary()
    allowed = RealtimeEvaluationSummary.__dataclass_fields__
    kwargs = {key: item for key, item in value.items() if key in allowed}
    return RealtimeEvaluationSummary(**kwargs)


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, IterableABC):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _find_report_run(runs: tuple[EvaluationReportRun, ...], run_id: str | None) -> EvaluationReportRun:
    normalized = str(run_id or "").strip()
    for run in runs:
        if run.run_id == normalized:
            return run
    raise ValueError(f"Evaluation run not found: {normalized}")


def _metric_value(summary: RealtimeEvaluationSummary, metric: str) -> float | None:
    value = getattr(summary, metric, None)
    if value is None:
        return None
    return float(value)


def _is_sensitive_config_key(key: str) -> bool:
    normalized = key.replace("-", "_").casefold()
    return any(token in normalized for token in SENSITIVE_CONFIG_KEYS)


def _json_safe_value(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {
            str(key): "[redacted]" if _is_sensitive_config_key(str(key)) else _json_safe_value(item)
            for key, item in value.items()
        }
    if isinstance(value, IterableABC):
        return [_json_safe_value(item) for item in value]
    return str(value)


def _markdown_cell(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip() or "--"


def _format_metric_ms(value: float | None) -> str:
    if value is None:
        return "--"
    return f"{value:.0f} ms"


def _format_metric_ratio(value: float | None) -> str:
    if value is None:
        return "--"
    return f"{value:.3f}"


def _format_metric_number(value: float | None) -> str:
    if value is None:
        return "--"
    if abs(value) >= 10:
        return f"{value:.0f}"
    return f"{value:.3f}"


def _values(values: Iterable[float | None]) -> tuple[float, ...]:
    return tuple(value for value in (_positive_float_or_none(value) for value in values) if value is not None)


def _average(values: tuple[float, ...]) -> float | None:
    if not values:
        return None
    return mean(values)


def _sample_lagging_ms(sample: RealtimeMetricSample) -> float | None:
    if sample.emitted_at_ms is not None and sample.source_end_ms is not None:
        return max(0.0, float(sample.emitted_at_ms) - float(sample.source_end_ms))
    if sample.final_latency_ms is not None:
        return sample.final_latency_ms
    if sample.partial_latency_ms is not None:
        return sample.partial_latency_ms
    if sample.revision_latency_ms is not None:
        return sample.revision_latency_ms
    return sample.translation_latency_ms


def _sample_average_proportion(sample: RealtimeMetricSample) -> float | None:
    if sample.source_start_ms is not None and sample.source_end_ms is not None:
        duration = float(sample.source_end_ms) - float(sample.source_start_ms)
        if duration <= 0:
            return None
        if sample.emitted_at_ms is not None:
            elapsed = float(sample.emitted_at_ms) - float(sample.source_start_ms)
            return max(0.0, elapsed / duration)
        lagging = _sample_lagging_ms(sample)
        if lagging is not None:
            return max(0.0, (duration + lagging) / duration)
    return None


def _subtitle_duplicate_rate(samples: tuple[RealtimeMetricSample, ...]) -> float:
    texts = tuple(_normalize_text(sample.subtitle_text) for sample in samples if _normalize_text(sample.subtitle_text))
    if len(texts) < 2:
        return 0.0
    duplicate_count = sum(1 for previous, current in zip(texts, texts[1:]) if previous == current)
    return duplicate_count / len(texts)


def _normalize_text(value: str) -> str:
    return " ".join(str(value or "").casefold().split())


def _positive_float_or_none(value: float | None) -> float | None:
    if value is None:
        return None
    return max(0.0, float(value))
