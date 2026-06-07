from __future__ import annotations

import unittest

from src.siminterp.events import POLICY_ACCURATE, POLICY_BALANCED, POLICY_FAST, STATUS_FINAL, STATUS_PARTIAL
from src.siminterp.translation.incremental import (
    IncrementalTranslationPolicy,
    TranslationRequest,
    build_final_translation_plan,
    normalize_translation_policy,
)


class IncrementalTranslationPolicyTests(unittest.TestCase):
    def test_normalizes_supported_policies(self) -> None:
        self.assertEqual(normalize_translation_policy("fast"), POLICY_FAST)
        self.assertEqual(normalize_translation_policy("balanced"), POLICY_BALANCED)
        self.assertEqual(normalize_translation_policy("accurate"), POLICY_ACCURATE)
        self.assertEqual(normalize_translation_policy("unknown"), POLICY_BALANCED)

    def test_final_translation_is_always_allowed_with_limited_context(self) -> None:
        policy = IncrementalTranslationPolicy(POLICY_FAST)
        request = TranslationRequest(
            text="We can deploy the service now.",
            status=STATUS_FINAL,
            previous_chunks=[f"chunk {index}" for index in range(8)],
        )

        decision = policy.decide(request)

        self.assertTrue(decision.should_translate)
        self.assertTrue(decision.is_final)
        self.assertEqual(decision.text, "We can deploy the service now.")
        self.assertEqual(decision.context_chunks, ("chunk 4", "chunk 5", "chunk 6", "chunk 7"))
        self.assertEqual(decision.reason, "final_always_translate")

    def test_fast_policy_allows_short_partials_earlier(self) -> None:
        request = TranslationRequest(
            text="Deploy",
            status=STATUS_PARTIAL,
            now=10.3,
            last_partial_translation_at=10.0,
        )

        fast_decision = IncrementalTranslationPolicy(POLICY_FAST).decide(request)
        balanced_decision = IncrementalTranslationPolicy(POLICY_BALANCED).decide(request)
        accurate_decision = IncrementalTranslationPolicy(POLICY_ACCURATE).decide(request)

        self.assertTrue(fast_decision.should_translate)
        self.assertEqual(fast_decision.reason, "partial_allowed")
        self.assertFalse(balanced_decision.should_translate)
        self.assertEqual(balanced_decision.reason, "partial_too_short")
        self.assertFalse(accurate_decision.should_translate)
        self.assertEqual(accurate_decision.reason, "partial_too_short")

    def test_partial_decision_enforces_queue_backlog_before_translation(self) -> None:
        policy = IncrementalTranslationPolicy(POLICY_BALANCED)
        request = TranslationRequest(
            text="This partial is long enough to translate.",
            status=STATUS_PARTIAL,
            translation_queue_size=2,
        )

        decision = policy.decide(request)

        self.assertFalse(decision.should_translate)
        self.assertEqual(decision.reason, "translation_queue_backlog")

    def test_partial_text_is_capped_by_policy(self) -> None:
        policy = IncrementalTranslationPolicy(POLICY_FAST)
        request = TranslationRequest(
            text="word " * 40,
            status=STATUS_PARTIAL,
            now=20.0,
        )

        decision = policy.decide(request)

        self.assertTrue(decision.should_translate)
        self.assertLessEqual(len(decision.text), decision.max_partial_chars)
        self.assertEqual(decision.max_partial_chars, 80)

    def test_accurate_policy_allows_more_final_context(self) -> None:
        previous = [f"context {index}" for index in range(20)]
        request = TranslationRequest(
            text="This is the final source.",
            status=STATUS_FINAL,
            previous_chunks=previous,
        )

        fast_context = IncrementalTranslationPolicy(POLICY_FAST).decide(request).context_chunks
        accurate_context = IncrementalTranslationPolicy(POLICY_ACCURATE).decide(request).context_chunks

        self.assertEqual(len(fast_context), 4)
        self.assertEqual(len(accurate_context), 12)
        self.assertEqual(accurate_context[0], "context 8")

    def test_final_plan_uses_stable_context_and_short_merge_candidates(self) -> None:
        previous = [f"stable translation {index}" for index in range(10)]

        plan = build_final_translation_plan(
            text="and",
            previous_chunks=previous,
            recent_source_chunks=["First stable source", "Second stable source"],
            policy_name=POLICY_FAST,
            scenario_preset="technical",
        )

        self.assertEqual(
            plan.context_chunks,
            (
                "stable translation 6",
                "stable translation 7",
                "stable translation 8",
                "stable translation 9",
            ),
        )
        self.assertEqual(plan.merge_candidates, ("First stable source", "Second stable source"))
        self.assertEqual(plan.wait_ms, 150)
        self.assertIn("final_incomplete_wait", plan.reason)

    def test_fast_scenario_disables_incomplete_final_wait(self) -> None:
        plan = build_final_translation_plan(
            text="because",
            previous_chunks=["stable translation"],
            recent_source_chunks=["Stable source"],
            policy_name=POLICY_BALANCED,
            scenario_preset=POLICY_FAST,
        )

        self.assertEqual(plan.wait_ms, 0)
        self.assertIn("final_stable", plan.reason)


if __name__ == "__main__":
    unittest.main()
