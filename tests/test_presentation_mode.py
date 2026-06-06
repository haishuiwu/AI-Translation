from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.siminterp.gui import GuiLogger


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


class PresentationModeTests(unittest.TestCase):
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
        self.assertIn("译文: 你好", log_widget.content)
        self.assertIn("等待语音播报", statuses[-1])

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


if __name__ == "__main__":
    unittest.main()
