from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.siminterp.audio.metrics import build_audio_metrics
from src.siminterp.gui import GuiLogger, SimInterpGUI
from src.siminterp.presentation import PresentationCoordinator, PresentationMode
from src.siminterp.segments import SegmentStore
from src.siminterp.subtitles import SubtitleBuffer


def pcm_frame(amplitude: int, samples: int = 480) -> bytes:
    sample = int(amplitude).to_bytes(2, "little", signed=True)
    return sample * samples


class FakeTextWidget:
    def __init__(self) -> None:
        self.content = ""

    def after(self, _delay_ms: int, callback) -> None:
        callback()

    def get(self, *_args) -> str:
        return self.content

    def delete(self, *_args) -> None:
        self.content = ""

    def insert(self, _index, text: str, *_tags) -> None:
        self.content += text

    def see(self, _index) -> None:
        pass


class FakeRoot:
    def after(self, _delay_ms: int, callback) -> None:
        callback()


class FakeVar:
    def __init__(self) -> None:
        self.value = ""

    def set(self, value: str) -> None:
        self.value = value


class FakeSubtitleArea:
    def __init__(self) -> None:
        self.content = ""
        self.delete_count = 0
        self.see_count = 0

    def yview(self):
        return (0.0, 1.0)

    def delete(self, *_args) -> None:
        self.delete_count += 1
        self.content = ""

    def insert(self, _index, text: str, *_tags) -> None:
        self.content += text

    def see(self, _index) -> None:
        self.see_count += 1

    def yview_moveto(self, _fraction) -> None:
        pass


class FakeSubtitleWindow:
    def __init__(self) -> None:
        self.update_count = 0
        self.open_count = 0

    def update(self) -> None:
        self.update_count += 1

    def open(self) -> None:
        self.open_count += 1


class FakeCanvas:
    def __init__(self, yview=(0.2, 0.8)) -> None:
        self._yview = yview
        self.scrolls: list[tuple[int, str]] = []

    def yview(self):
        return self._yview

    def yview_scroll(self, amount: int, units: str) -> None:
        self.scrolls.append((amount, units))


class FakeWheelEvent:
    def __init__(self, *, delta: int = 0, num=None) -> None:
        self.delta = delta
        self.num = num


class PresentationModeTests(unittest.TestCase):
    def test_presentation_coordinator_decides_output_surfaces_by_mode(self) -> None:
        subtitle_only = PresentationCoordinator.from_mode("subtitle_only").decision_for("final")
        voice_only = PresentationCoordinator.from_mode("voice_only").decision_for("final")
        subtitle_voice = PresentationCoordinator.from_mode("subtitle_voice").decision_for("final")

        self.assertEqual(subtitle_only.mode, PresentationMode.SUBTITLE_ONLY)
        self.assertTrue(subtitle_only.show_subtitle)
        self.assertFalse(subtitle_only.create_tts_worker)
        self.assertFalse(subtitle_only.enqueue_tts)
        self.assertTrue(subtitle_only.open_subtitle_window)

        self.assertFalse(voice_only.show_subtitle)
        self.assertTrue(voice_only.create_tts_worker)
        self.assertTrue(voice_only.enqueue_tts)
        self.assertFalse(voice_only.open_subtitle_window)

        self.assertTrue(subtitle_voice.show_subtitle)
        self.assertTrue(subtitle_voice.create_tts_worker)
        self.assertTrue(subtitle_voice.enqueue_tts)
        self.assertTrue(subtitle_voice.open_subtitle_window)

    def test_presentation_coordinator_controls_revised_tts_policy(self) -> None:
        default_decision = PresentationCoordinator.from_mode("subtitle_voice").decision_for(
            "revised",
            segment_started=True,
        )
        enabled_decision = PresentationCoordinator.from_mode(
            "subtitle_voice",
            tts_speak_revisions=True,
        ).decision_for("revised", segment_started=True)

        self.assertFalse(default_decision.enqueue_tts)
        self.assertFalse(default_decision.speak_revision)
        self.assertTrue(enabled_decision.enqueue_tts)
        self.assertTrue(enabled_decision.speak_revision)

    def test_gui_logger_suppresses_subtitle_callback_when_subtitles_are_disabled(self) -> None:
        subtitle_events: list[tuple[str, str, str, str, str]] = []
        statuses: list[str] = []
        log_widget = FakeTextWidget()

        with tempfile.TemporaryDirectory() as temp_dir:
            logger = GuiLogger(
                Path(temp_dir) / "log.txt",
                log_widget,
                lambda *event: subtitle_events.append(event),
                lambda _record: None,
                lambda _record: None,
                statuses.append,
                lambda _metrics: None,
                lambda _metrics: None,
                subtitle_enabled_getter=lambda: False,
            )

            logger.log_translation(
                segment_id="seg_000001",
                source_text="hello",
                translated_text="你好",
                status="final",
            )

        self.assertEqual(subtitle_events, [])
        self.assertNotIn("译文: 你好", log_widget.content)
        self.assertIn("等待语音播报", statuses[-1])

    def test_gui_logger_emits_source_to_subtitle_without_log_body(self) -> None:
        subtitle_events: list[tuple[tuple, dict]] = []
        statuses: list[str] = []
        log_widget = FakeTextWidget()

        def subtitle_callback(*event, **metadata):
            subtitle_events.append((event, metadata))

        with tempfile.TemporaryDirectory() as temp_dir:
            logger = GuiLogger(
                Path(temp_dir) / "log.txt",
                log_widget,
                subtitle_callback,
                lambda _record: None,
                lambda _record: None,
                statuses.append,
                lambda _metrics: None,
                lambda _metrics: None,
                subtitle_enabled_getter=lambda: True,
            )

            logger.log_source(
                segment_id="seg_000001",
                source_text="hello wor",
                status="partial",
                version=3,
                stability="unstable",
            )

        self.assertEqual(subtitle_events[0][0], ("update", "seg_000001", "hello wor", "", "partial"))
        self.assertEqual(subtitle_events[0][1]["version"], 3)
        self.assertEqual(log_widget.content, "")
        self.assertIn("正在识别原文", statuses[-1])

    def test_gui_logger_keeps_subtitle_callback_when_subtitles_are_enabled(self) -> None:
        subtitle_events: list[tuple[str, str, str, str, str]] = []

        with tempfile.TemporaryDirectory() as temp_dir:
            logger = GuiLogger(
                Path(temp_dir) / "log.txt",
                FakeTextWidget(),
                lambda *event: subtitle_events.append(event),
                lambda _record: None,
                lambda _record: None,
                lambda _status: None,
                lambda _metrics: None,
                lambda _metrics: None,
                subtitle_enabled_getter=lambda: True,
            )

            logger.log_translation(
                segment_id="seg_000001",
                source_text="hello",
                translated_text="你好",
                status="final",
            )

        self.assertEqual(subtitle_events[0], ("update", "seg_000001", "hello", "你好", "final"))

    def test_gui_revision_records_include_and_render_reason(self) -> None:
        revision_records: list[dict[str, str]] = []

        with tempfile.TemporaryDirectory() as temp_dir:
            logger = GuiLogger(
                Path(temp_dir) / "log.txt",
                FakeTextWidget(),
                lambda *event: None,
                revision_records.append,
                lambda _record: None,
                lambda _status: None,
                lambda _metrics: None,
                lambda _metrics: None,
                subtitle_enabled_getter=lambda: False,
            )

            logger.log_revision(
                segment_id="seg_000001",
                source_text="Docker Compose",
                translated_text="Docker Compose",
                status="revised",
                revision_type="source",
                previous_source_text="doctor compose",
                previous_translated_text="医生组成",
                reason="recognized product name",
            )

        self.assertEqual(revision_records[0]["reason"], "recognized product name")

        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.revision_area = FakeTextWidget()
        gui.revision_records = revision_records
        gui._terms_for_segment = lambda _segment_id: []

        gui._render_revisions()

        self.assertIn("原因：recognized product name", gui.revision_area.content)

    def test_gui_revision_reason_display_can_be_disabled(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(revision_reason_enabled=False)
        gui.revision_area = FakeTextWidget()
        gui.revision_records = [
            {
                "segment_id": "seg_000001",
                "revision_type": "translation",
                "previous_source_text": "hello",
                "revised_source_text": "hello",
                "previous_translated_text": "旧译文",
                "revised_translated_text": "新译文",
                "reason": "context correction",
            }
        ]
        gui._terms_for_segment = lambda _segment_id: []

        gui._render_revisions()

        self.assertNotIn("原因：context correction", gui.revision_area.content)

    def test_gui_revision_records_distinguish_minor_and_major_changes(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.revision_area = FakeTextWidget()
        gui.revision_records = [
            {
                "segment_id": "seg_000001",
                "revision_type": "translation",
                "previous_source_text": "hello world",
                "revised_source_text": "hello world",
                "previous_translated_text": "hello world",
                "revised_translated_text": "hello, world",
            },
            {
                "segment_id": "seg_000002",
                "revision_type": "translation",
                "previous_source_text": "service is ready",
                "revised_source_text": "service is ready",
                "previous_translated_text": "service is ready",
                "revised_translated_text": "deployment rolled back after the readiness probe failed",
            },
        ]
        gui._terms_for_segment = lambda _segment_id: []

        gui._render_revisions()

        self.assertIn("轻微译文修正", gui.revision_area.content)
        self.assertIn("大幅译文修正", gui.revision_area.content)
        self.assertIn("译文前：hello world", gui.revision_area.content)
        self.assertIn("译文后：hello, world", gui.revision_area.content)

    def test_subtitle_session_version_ignores_stale_callbacks(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(enable_subtitle=True)
        gui.root = FakeRoot()
        gui.subtitle_buffer = SubtitleBuffer(max_lines=3)
        gui._subtitle_session_version = 2
        gui._render_subtitles = lambda: None

        gui._on_subtitle_entry(
            "update",
            "seg_old",
            "old source",
            "旧译文",
            "final",
            session_version=1,
        )
        gui._on_subtitle_entry(
            "update",
            "seg_new",
            "new source",
            "新译文",
            "final",
            session_version=2,
        )

        entries = gui.subtitle_buffer.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].segment_id, "seg_new")

    def test_subtitle_entry_uses_presentation_coordinator_over_stale_flag(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.root = FakeRoot()
        gui.subtitle_buffer = SubtitleBuffer(max_lines=3)
        gui._subtitle_session_version = 1
        gui._render_subtitles = lambda: None

        gui.config = SimpleNamespace(presentation_mode="voice_only", enable_subtitle=True)
        gui._on_subtitle_entry("update", "seg_voice", "voice source", "语音译文", "final")
        self.assertEqual(gui.subtitle_buffer.entries(), [])

        gui.config = SimpleNamespace(presentation_mode="subtitle_voice", enable_subtitle=False)
        gui._on_subtitle_entry("update", "seg_both", "both source", "字幕译文", "final")
        entries = gui.subtitle_buffer.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].segment_id, "seg_both")

    def test_subtitle_render_skips_unchanged_main_text_refresh(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(subtitle_bilingual=False)
        gui.subtitle_buffer = SubtitleBuffer(max_lines=3)
        gui.subtitle_area = FakeSubtitleArea()
        gui.subtitle_window = FakeSubtitleWindow()
        gui.subtitle_session_count_var = FakeVar()
        gui._subtitle_follow_latest = True
        gui._rendering_subtitles = False
        gui._subtitle_render_signature = None

        gui.subtitle_buffer.append("seg_1", "source one", "译文一", "final")
        gui._render_subtitles()
        gui._render_subtitles()

        self.assertEqual(gui.subtitle_area.delete_count, 1)
        self.assertEqual(gui.subtitle_window.update_count, 2)
        self.assertEqual(gui.subtitle_session_count_var.value, "本次录音已翻译 1 条")

        gui.subtitle_buffer.update("seg_1", "source one", "译文一修正", "revised")
        gui._render_subtitles()

        self.assertEqual(gui.subtitle_area.delete_count, 2)
        self.assertIn("[已修正] 译文一修正", gui.subtitle_area.content)
        self.assertNotIn("原因：", gui.subtitle_area.content)
        self.assertNotIn("译文前：", gui.subtitle_area.content)

    def test_lock_latest_subtitle_updates_store_buffer_and_revision_notice(self) -> None:
        store = SegmentStore()
        segment = store.add("source one", "译文一")
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(subtitle_bilingual=False, enable_subtitle=True)
        gui.root = FakeRoot()
        gui.pipeline = SimpleNamespace(segment_store=store)
        gui.subtitle_buffer = SubtitleBuffer(max_lines=3)
        gui.subtitle_area = FakeSubtitleArea()
        gui.subtitle_window = FakeSubtitleWindow()
        gui.subtitle_session_count_var = FakeVar()
        gui.status_var = FakeVar()
        gui.revision_summary_var = FakeVar()
        gui.revision_area = FakeTextWidget()
        gui.revision_records = []
        gui.terminology_hit_terms = []
        gui.terminology_hit_total = 0
        gui._subtitle_follow_latest = True
        gui._rendering_subtitles = False
        gui._subtitle_render_signature = None
        gui.subtitle_buffer.update(
            segment.segment_id,
            segment.source_text,
            segment.translated_text,
            segment.status,
            version=segment.version,
            stability=segment.stability,
            locked=segment.locked,
        )

        gui.lock_latest_subtitle()

        entries = gui.subtitle_buffer.entries()
        self.assertTrue(segment.locked)
        self.assertTrue(entries[0].locked)
        self.assertIn("[已锁定] 译文一", gui.subtitle_area.content)
        self.assertIn("已锁定，跳过自动修正", gui.revision_area.content)
        self.assertIn("锁定 1", gui.revision_summary_var.value)

        gui.unlock_latest_subtitle()

        entries = gui.subtitle_buffer.entries()
        self.assertFalse(segment.locked)
        self.assertFalse(entries[0].locked)
        self.assertIn("已解锁当前字幕", gui.status_var.value)

    def test_bookmark_selected_transcript_entry_updates_store_buffer_and_revision_notice(self) -> None:
        store = SegmentStore()
        first = store.add("source one", "译文一")
        second = store.add("source two", "译文二")
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(subtitle_bilingual=False, enable_subtitle=True)
        gui.root = FakeRoot()
        gui.pipeline = SimpleNamespace(segment_store=store)
        gui.subtitle_buffer = SubtitleBuffer(max_lines=3)
        gui.subtitle_area = FakeSubtitleArea()
        gui.subtitle_window = FakeSubtitleWindow()
        gui.subtitle_session_count_var = FakeVar()
        gui.status_var = FakeVar()
        gui.revision_summary_var = FakeVar()
        gui.revision_area = FakeTextWidget()
        gui.revision_records = []
        gui.terminology_hit_terms = []
        gui.terminology_hit_total = 0
        gui._subtitle_follow_latest = True
        gui._rendering_subtitles = False
        gui._subtitle_render_signature = None
        for segment in (first, second):
            gui.subtitle_buffer.update(
                segment.segment_id,
                segment.source_text,
                segment.translated_text,
                segment.status,
                version=segment.version,
                stability=segment.stability,
                locked=segment.locked,
            )
        gui._selected_text = lambda _widget: "译文一"

        with patch("src.siminterp.gui.simpledialog.askstring", return_value="重点复看"):
            gui.bookmark_latest_subtitle()

        entries = gui.subtitle_buffer.entries()
        self.assertTrue(first.bookmark)
        self.assertFalse(second.bookmark)
        self.assertTrue(entries[0].bookmark)
        self.assertEqual(entries[0].bookmark_note, "重点复看")
        self.assertIn("[书签] 译文一", gui.subtitle_area.content)
        self.assertIn("备注：重点复看", gui.revision_area.content)
        self.assertIn("书签 1", gui.revision_summary_var.value)

        gui.clear_latest_bookmark()

        entries = gui.subtitle_buffer.entries()
        self.assertFalse(first.bookmark)
        self.assertFalse(entries[0].bookmark)
        self.assertIn("已取消书签", gui.status_var.value)

    def test_undo_latest_revision_restores_same_subtitle_entry(self) -> None:
        store = SegmentStore()
        segment = store.add("doctor compose", "医生组成")
        store.apply_revisions(
            [
                {
                    "segment_id": segment.segment_id,
                    "source_text": "Docker Compose",
                    "translated_text": "Docker Compose",
                    "changed": True,
                    "reason": "technical term correction",
                }
            ]
        )
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(subtitle_bilingual=False, enable_subtitle=True)
        gui.root = FakeRoot()
        gui.pipeline = SimpleNamespace(segment_store=store)
        gui.subtitle_buffer = SubtitleBuffer(max_lines=3)
        gui.subtitle_area = FakeSubtitleArea()
        gui.subtitle_window = FakeSubtitleWindow()
        gui.subtitle_session_count_var = FakeVar()
        gui.status_var = FakeVar()
        gui.revision_summary_var = FakeVar()
        gui.revision_area = FakeTextWidget()
        gui.revision_records = [
            {
                "segment_id": segment.segment_id,
                "revision_type": "translation",
                "previous_source_text": "doctor compose",
                "revised_source_text": "Docker Compose",
                "previous_translated_text": "医生组成",
                "revised_translated_text": "Docker Compose",
                "reason": "technical term correction",
            }
        ]
        gui.terminology_hit_terms = []
        gui.terminology_hit_records = []
        gui.terminology_hit_total = 0
        gui._subtitle_follow_latest = True
        gui._rendering_subtitles = False
        gui._subtitle_render_signature = None
        gui.subtitle_buffer.update(
            segment.segment_id,
            segment.source_text,
            segment.translated_text,
            segment.status,
            version=segment.version,
            stability=segment.stability,
            locked=segment.locked,
        )

        gui.undo_latest_revision()

        entries = gui.subtitle_buffer.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].segment_id, segment.segment_id)
        self.assertEqual(entries[0].source_text, "doctor compose")
        self.assertEqual(entries[0].translated_text, "医生组成")
        self.assertEqual(segment.revision_history, [])
        self.assertIn("已撤销最近修正", gui.status_var.value)
        self.assertIn("撤销修正", gui.revision_area.content)

    def test_voice_only_mode_does_not_open_subtitle_window(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(presentation_mode="voice_only")
        gui.root = FakeRoot()
        gui.status_var = FakeVar()
        gui.subtitle_window = FakeSubtitleWindow()

        gui.open_subtitle_window()

        self.assertEqual(gui.subtitle_window.open_count, 0)
        self.assertEqual(gui.status_var.value, "仅语音模式不打开字幕窗")

    def test_calibration_seconds_is_clamped_to_plan_window(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)

        gui.config = SimpleNamespace(audio_calibration_seconds=1.0)
        self.assertEqual(gui._calibration_seconds(), 3.0)

        gui.config = SimpleNamespace(audio_calibration_seconds=9.0)
        self.assertEqual(gui._calibration_seconds(), 5.0)

    def test_finish_input_calibration_warns_for_low_microphone_input(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace()
        gui.root = FakeRoot()
        gui.status_var = FakeVar()
        metrics = build_audio_metrics(
            pcm_frame(120),
            is_speech=True,
            segment_ms=30,
            frame_ms=30,
            source_type="microphone",
        )

        with patch("src.siminterp.gui.messagebox.showwarning") as showwarning:
            gui._finish_input_calibration(metrics)

        self.assertIs(gui._last_calibration_metrics, metrics)
        self.assertIn("输入校准完成", gui.status_var.value)
        self.assertIn("偏低", gui.status_var.value)
        showwarning.assert_called_once()
        self.assertIn("系统混音", showwarning.call_args.args[1])

    def test_calibration_warning_can_cancel_start(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        gui.config = SimpleNamespace(audio_quality_warning_enabled=True)
        gui.root = FakeRoot()
        gui.status_var = FakeVar()
        gui._last_calibration_metrics = build_audio_metrics(
            pcm_frame(120),
            is_speech=True,
            segment_ms=30,
            frame_ms=30,
            source_type="microphone",
        )

        with patch("src.siminterp.gui.messagebox.askyesno", return_value=False):
            self.assertFalse(gui._confirm_calibration_before_start())

        self.assertIn("已取消启动", gui.status_var.value)

    def test_module_scroll_stops_at_boundaries(self) -> None:
        gui = SimInterpGUI.__new__(SimInterpGUI)
        top_canvas = FakeCanvas((0.0, 0.5))
        bottom_canvas = FakeCanvas((0.5, 1.0))
        full_canvas = FakeCanvas((0.0, 1.0))
        middle_canvas = FakeCanvas((0.2, 0.8))

        self.assertEqual(gui._scroll_module_canvas(top_canvas, FakeWheelEvent(delta=120)), "break")
        self.assertEqual(gui._scroll_module_canvas(bottom_canvas, FakeWheelEvent(delta=-120)), "break")
        self.assertEqual(gui._scroll_module_canvas(full_canvas, FakeWheelEvent(delta=-120)), "break")
        self.assertEqual(gui._scroll_module_canvas(middle_canvas, FakeWheelEvent(delta=-120)), "break")

        self.assertEqual(top_canvas.scrolls, [])
        self.assertEqual(bottom_canvas.scrolls, [])
        self.assertEqual(full_canvas.scrolls, [])
        self.assertEqual(middle_canvas.scrolls, [(1, "units")])


if __name__ == "__main__":
    unittest.main()
