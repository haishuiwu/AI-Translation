from __future__ import annotations

import time
from collections import deque
from dataclasses import replace
from statistics import mean

from .metrics import AudioMetrics, recommendation_for_quality


class AudioFrontendState:
    """Aggregate recent audio metrics into a session-level input quality state."""

    def __init__(self, window_seconds: float = 5.0) -> None:
        self.window_seconds = max(3.0, min(10.0, float(window_seconds)))
        self._samples: deque[tuple[float, AudioMetrics]] = deque()

    def reset(self) -> None:
        self._samples.clear()

    def update(self, metrics: AudioMetrics, *, now: float | None = None) -> AudioMetrics:
        timestamp = time.monotonic() if now is None else float(now)
        self._samples.append((timestamp, metrics))
        self._trim(timestamp)
        quality = self._classify()
        noise_values = [sample.noise_dbfs for _, sample in self._samples if sample.noise_dbfs is not None]
        noise_dbfs = mean(noise_values) if noise_values else metrics.noise_dbfs
        clipping_ratio = max((sample.clipping_ratio for _, sample in self._samples), default=metrics.clipping_ratio)
        return replace(
            metrics,
            quality=quality,
            noise_dbfs=noise_dbfs,
            clipping_ratio=clipping_ratio,
            recommendation=recommendation_for_quality(quality, metrics.source_type),
        )

    def _trim(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

    def _classify(self) -> str:
        if not self._samples:
            return "waiting"
        samples = [sample for _, sample in self._samples]
        dbfs_values = [sample.dbfs for sample in samples]
        speech_dbfs = [sample.dbfs for sample in samples if sample.is_speech]
        clipping_frames = sum(1 for sample in samples if sample.clipping_ratio >= 0.01 or sample.dbfs > -6)
        noise_values = [sample.noise_dbfs for sample in samples if sample.noise_dbfs is not None]

        if clipping_frames / len(samples) >= 0.1:
            return "clipping"
        if dbfs_values and max(dbfs_values) <= -65:
            return "silent"
        if noise_values and mean(noise_values) > -38:
            return "noisy"
        if speech_dbfs and max(speech_dbfs) - min(speech_dbfs) > 28:
            return "unstable"
        if speech_dbfs:
            avg_speech = mean(speech_dbfs)
            if avg_speech < -45:
                return "low"
            if avg_speech > -12:
                return "high"
            return "good"
        return "waiting"
