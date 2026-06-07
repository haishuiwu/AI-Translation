from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.siminterp.audio.metrics import PipelineMetrics
from src.siminterp.evaluation import (
    RealtimeEvaluationState,
    RealtimeEvaluationSummary,
    RealtimeMetricSample,
    build_evaluation_report,
    build_evaluation_report_run,
    build_fixture_readiness_evaluation_report,
    evaluate_realtime_metrics,
    load_default_evaluation_manifest,
    load_evaluation_manifest,
    load_evaluation_report_json,
    render_evaluation_report_json,
    render_evaluation_report_markdown,
)
from src.siminterp.exporters import export_evaluation_report


class EvaluationMetricsTests(unittest.TestCase):
    def test_empty_realtime_metrics_are_safe(self) -> None:
        summary = evaluate_realtime_metrics(())

        self.assertEqual(summary.sample_count, 0)
        self.assertIsNone(summary.average_partial_latency_ms)
        self.assertIsNone(summary.average_final_latency_ms)
        self.assertIsNone(summary.average_translation_latency_ms)
        self.assertIsNone(summary.average_revision_latency_ms)
        self.assertEqual(summary.subtitle_duplicate_rate, 0.0)
        self.assertEqual(summary.stale_event_dropped_count, 0)
        self.assertIsNone(summary.average_lagging_ms)
        self.assertIsNone(summary.average_proportion)
        self.assertEqual(summary.to_dict()["sample_count"], 0)

    def test_realtime_metrics_summarize_latency_lagging_ap_duplicates_and_stale_drops(self) -> None:
        samples = (
            RealtimeMetricSample(
                segment_id="seg_000001",
                status="final",
                source_start_ms=0,
                source_end_ms=1000,
                emitted_at_ms=1500,
                partial_latency_ms=400,
                final_latency_ms=1200,
                translation_latency_ms=180,
                subtitle_text="你好",
            ),
            RealtimeMetricSample(
                segment_id="seg_000002",
                status="revised",
                source_start_ms=1000,
                source_end_ms=2000,
                emitted_at_ms=2300,
                final_latency_ms=800,
                translation_latency_ms=160,
                revision_latency_ms=300,
                subtitle_text="你好",
            ),
        )

        summary = evaluate_realtime_metrics(samples, stale_event_dropped_count=2)

        self.assertEqual(summary.sample_count, 2)
        self.assertEqual(summary.partial_sample_count, 1)
        self.assertEqual(summary.final_sample_count, 2)
        self.assertEqual(summary.revision_sample_count, 1)
        self.assertEqual(summary.average_partial_latency_ms, 400)
        self.assertEqual(summary.average_final_latency_ms, 1000)
        self.assertEqual(summary.average_translation_latency_ms, 170)
        self.assertEqual(summary.average_revision_latency_ms, 300)
        self.assertEqual(summary.subtitle_duplicate_rate, 0.5)
        self.assertEqual(summary.stale_event_dropped_count, 2)
        self.assertEqual(summary.average_lagging_ms, 400)
        self.assertAlmostEqual(summary.average_proportion or 0.0, 1.4)

    def test_evaluation_state_observes_pipeline_metrics_without_coupling_to_pipeline(self) -> None:
        state = RealtimeEvaluationState()

        state.observe_pipeline(PipelineMetrics(stage="translation_partial", total_ms=420.0, translation_ms=80.0))
        state.observe_pipeline(PipelineMetrics(stage="translation", total_ms=900.0, translation_ms=180.0))
        state.observe_pipeline(PipelineMetrics(stage="stale_event_dropped"))
        summary = state.observe_pipeline(PipelineMetrics(stage="stale_event_dropped"))

        self.assertEqual(summary.sample_count, 2)
        self.assertEqual(summary.partial_sample_count, 1)
        self.assertEqual(summary.final_sample_count, 1)
        self.assertEqual(summary.average_partial_latency_ms, 420.0)
        self.assertEqual(summary.average_final_latency_ms, 900.0)
        self.assertEqual(summary.average_translation_latency_ms, 130.0)
        self.assertEqual(summary.stale_event_dropped_count, 2)

        reset_summary = state.reset()
        self.assertEqual(reset_summary.sample_count, 0)
        self.assertEqual(reset_summary.stale_event_dropped_count, 0)

    def test_loads_evaluation_manifest_with_text_audio_terms_and_tags(self) -> None:
        payload = {
            "manifest_version": 1,
            "description": "demo",
            "fixtures": [
                {
                    "id": "text-case",
                    "title": "Text Case",
                    "scenario_tags": ["technical", "course"],
                    "source_language": "en",
                    "target_language": "zh",
                    "text": "Docker Compose starts services.",
                    "expected_terms": ["Docker Compose"],
                },
                {
                    "id": "audio-case",
                    "title": "Audio Case",
                    "scenario_tags": ["meeting"],
                    "source_language": "en",
                    "target_language": "zh",
                    "audio_path": "audio/missing.wav",
                    "expected_terms": ["latency"],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest_path = Path(temp_dir) / "manifest.json"
            manifest_path.write_text(json.dumps(payload), encoding="utf-8")

            manifest = load_evaluation_manifest(manifest_path)

        self.assertEqual(manifest.manifest_version, 1)
        self.assertEqual(len(manifest.fixtures), 2)
        self.assertEqual([fixture.fixture_id for fixture in manifest.text_fixtures], ["text-case"])
        self.assertEqual([fixture.fixture_id for fixture in manifest.audio_fixtures], ["audio-case"])
        self.assertEqual(manifest.fixtures[0].scenario_tags, ("technical", "course"))
        self.assertEqual(manifest.fixtures[0].expected_terms, ("Docker Compose",))

    def test_missing_audio_fixture_reports_skip_reason_without_loading_audio(self) -> None:
        manifest = load_default_evaluation_manifest()

        statuses = manifest.audio_statuses()

        missing = [status for status in statuses if not status.available]
        self.assertGreaterEqual(len(missing), 1)
        self.assertTrue(any(status.fixture_id == "conference-audio-placeholder" for status in missing))
        self.assertTrue(all("跳过音频评估" in status.skip_reason for status in missing))

    def test_default_evaluation_manifest_loads_fast_text_fixture(self) -> None:
        manifest = load_default_evaluation_manifest()

        self.assertGreaterEqual(len(manifest.fixtures), 2)
        self.assertEqual(manifest.text_fixtures[0].fixture_id, "technical-short-text")
        self.assertIn("Kubernetes", manifest.text_fixtures[0].expected_terms)
        self.assertTrue(manifest.text_fixtures[0].has_text)

    def test_manifest_validation_rejects_fixture_without_text_or_audio(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest_path = Path(temp_dir) / "manifest.json"
            manifest_path.write_text(
                json.dumps({"fixtures": [{"id": "broken"}]}),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "text or audio_path"):
                load_evaluation_manifest(manifest_path)

    def test_evaluation_report_renders_json_markdown_and_redacts_secrets(self) -> None:
        baseline = build_evaluation_report_run(
            "baseline",
            RealtimeEvaluationSummary(
                average_final_latency_ms=900,
                average_translation_latency_ms=160,
                average_lagging_ms=300,
                average_proportion=1.2,
            ),
            config={"api_key": "sk-secret", "temperature": 0.0, "nested": {"token": "hidden"}},
            provider="dashscope",
            model="qwen-plus",
            scenario="technical",
            fixture_ids=("technical-short-text",),
        )
        current = build_evaluation_report_run(
            "current",
            RealtimeEvaluationSummary(
                average_final_latency_ms=1300,
                average_translation_latency_ms=180,
                average_lagging_ms=620,
                average_proportion=1.5,
            ),
            config={"api_key": "sk-secret", "temperature": 0.0},
            provider="dashscope",
            model="qwen-plus",
            scenario="technical",
            fixture_ids=("technical-short-text",),
        )

        report = build_evaluation_report(
            (baseline, current),
            baseline_run_id="baseline",
            current_run_id="current",
        )
        json_report = render_evaluation_report_json(report)
        markdown = render_evaluation_report_markdown(report)

        self.assertTrue(report.has_regression)
        self.assertNotIn("sk-secret", json_report)
        self.assertNotIn("hidden", json_report)
        self.assertIn("[redacted]", json_report)
        self.assertIn("明显回退", markdown)
        self.assertIn("dashscope", markdown)
        self.assertIn("qwen-plus", markdown)
        self.assertIn("technical", markdown)

        payload = json.loads(json_report)
        self.assertTrue(payload["has_regression"])
        self.assertEqual(payload["runs"][0]["config"]["api_key"], "[redacted]")
        self.assertTrue(any(item["regression"] for item in payload["comparisons"]))

    def test_evaluation_report_handles_missing_metrics_and_exports_files(self) -> None:
        run = build_evaluation_report_run(
            "empty",
            RealtimeEvaluationSummary(),
            config={"base_url": "https://example.test"},
            provider="openai",
            model="gpt-test",
            scenario="general",
        )
        report = build_evaluation_report((run,))

        markdown = render_evaluation_report_markdown(report)

        self.assertIn("--", markdown)
        self.assertFalse(report.has_regression)

        with tempfile.TemporaryDirectory() as temp_dir:
            result = export_evaluation_report(report, Path(temp_dir), basename="eval-demo")

            self.assertEqual(set(result.files), {"json", "markdown"})
            self.assertTrue(result.files["json"].exists())
            self.assertTrue(result.files["markdown"].exists())
            self.assertIn("实时传译评估报告", result.files["markdown"].read_text(encoding="utf-8"))

    def test_fixture_readiness_report_lists_skipped_audio_and_can_reload_baseline(self) -> None:
        manifest = load_default_evaluation_manifest()
        report = build_fixture_readiness_evaluation_report(
            manifest,
            config={"api_key": "secret", "scenario_preset": "technical"},
            run_id="current",
        )
        markdown = render_evaluation_report_markdown(report)

        self.assertEqual(len(report.runs), 1)
        self.assertGreaterEqual(report.runs[0].metrics.sample_count, 2)
        self.assertIn("跳过 Fixtures", markdown)
        self.assertIn("conference-audio-placeholder", markdown)
        self.assertNotIn("secret", render_evaluation_report_json(report))

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "report.json"
            path.write_text(render_evaluation_report_json(report), encoding="utf-8")

            loaded = load_evaluation_report_json(path)
            compared = build_fixture_readiness_evaluation_report(
                manifest,
                run_id="next",
                baseline_report_path=path,
            )

        self.assertEqual(loaded.runs[0].run_id, "current")
        self.assertEqual(len(compared.runs), 2)


if __name__ == "__main__":
    unittest.main()
