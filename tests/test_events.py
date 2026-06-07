from __future__ import annotations

import unittest

from src.siminterp.events import (
    ASRStreamEvent,
    POLICY_FAST,
    REVISION_SOURCE,
    STABILITY_STABILIZING,
    STABILITY_UNSTABLE,
    STATUS_FINAL,
    STATUS_PARTIAL,
    STATUS_REVISED,
    PresentationStreamEvent,
    ProviderHealthStreamEvent,
    RevisionStreamEvent,
    TranslationStreamEvent,
)


class StreamEventTests(unittest.TestCase):
    def test_asr_event_represents_partial_with_stability_and_timing(self) -> None:
        event = ASRStreamEvent(
            segment_id="seg_000001",
            text="hello wor",
            status=STATUS_PARTIAL,
            version=2,
            start_ms=120,
            end_ms=980,
            stability=STABILITY_STABILIZING,
            stable_tokens=("hello",),
            confidence=0.82,
            provider="dashscope_realtime",
            language="en",
            received_at=10.5,
            asr_ms=240.0,
        )

        self.assertTrue(event.is_partial)
        self.assertFalse(event.is_final)
        self.assertEqual(event.version, 2)
        self.assertEqual(event.stable_tokens, ("hello",))
        self.assertEqual(event.start_ms, 120)
        self.assertEqual(event.end_ms, 980)

    def test_translation_event_represents_final_and_revised_statuses(self) -> None:
        final_event = TranslationStreamEvent(
            segment_id="seg_000001",
            source_text="hello world",
            translated_text="你好，世界",
            status=STATUS_FINAL,
            version=3,
            stability_score=0.95,
            policy=POLICY_FAST,
            translation_ms=350.0,
        )
        revised_event = TranslationStreamEvent(
            segment_id="seg_000001",
            translated_text="你好，世界。",
            status=STATUS_REVISED,
            version=4,
            reason="punctuation cleanup",
        )

        self.assertTrue(final_event.is_final)
        self.assertFalse(final_event.is_partial)
        self.assertTrue(revised_event.is_revised)
        self.assertEqual(final_event.policy, POLICY_FAST)
        self.assertEqual(revised_event.reason, "punctuation cleanup")

    def test_revision_event_keeps_before_after_text_and_reason(self) -> None:
        event = RevisionStreamEvent(
            revision_id="rev_1",
            segment_id="seg_000001",
            revision_type=REVISION_SOURCE,
            previous_source_text="doctor compose",
            revised_source_text="Docker Compose",
            previous_translated_text="医生组成",
            revised_translated_text="Docker Compose",
            version=5,
            reason="domain terminology",
        )

        self.assertEqual(event.revision_type, REVISION_SOURCE)
        self.assertEqual(event.version, 5)
        self.assertIn("Docker", event.revised_source_text)

    def test_presentation_event_controls_subtitle_and_speech(self) -> None:
        event = PresentationStreamEvent(
            segment_id="seg_000001",
            source_text="hello world",
            translated_text="你好，世界",
            status=STATUS_FINAL,
            version=3,
            stability=STABILITY_UNSTABLE,
            display_subtitle=True,
            speak=False,
        )

        self.assertTrue(event.display_subtitle)
        self.assertFalse(event.speak)
        self.assertEqual(event.stability, STABILITY_UNSTABLE)

    def test_events_serialize_datetimes_to_strings(self) -> None:
        event = ProviderHealthStreamEvent(
            provider="translation",
            status="ready",
            message="翻译服务待命。",
        )

        payload = event.to_dict()

        self.assertEqual(payload["provider"], "translation")
        self.assertEqual(payload["status"], "ready")
        self.assertIsInstance(payload["created_at"], str)


if __name__ == "__main__":
    unittest.main()
