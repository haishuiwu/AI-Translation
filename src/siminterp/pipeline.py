from __future__ import annotations

import queue
import threading
import time
import tempfile
import inspect
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Deque, Dict, Optional, Sequence, Union

import speech_recognition as sr

from .asr_correction import ASRCorrectionEngine
from .audio.metrics import PipelineMetrics
from .audio.rolling_buffer import RollingAudioBuffer
from .audio.stream_capture import VADStreamCapture
from .correction import CorrectionEngine
from .config import AppConfig
from .dictionary import TranslationTerminology, detect_terminology_hits
from .events import STABILITY_STABILIZING, STABILITY_UNSTABLE, STATUS_FINAL, STATUS_PARTIAL
from .logging_utils import RichLogger
from .presentation import PresentationCoordinator
from .segment_consolidator import SegmentConsolidator
from .segments import Segment, SegmentStore
from .stability import ASRProviderError, ProviderHealth, friendly_error_message
from .revision_coordinator import REVISION_SOURCE, REVISION_TRANSLATION, RevisionCoordinator, RevisionDecision
from .transcription.engines import Transcriber, create_transcriber
from .transcription.providers import ASREvent, StreamingCallbacks
from .translation.incremental import (
    IncrementalTranslationPolicy,
    TranslationDecision,
    TranslationRequest,
    build_final_translation_plan,
)
from .translation.openai_translator import OpenAITranslator
from .tts.speech import TTSEngineProtocol


@dataclass(slots=True)
class TranscriptItem:
    text: str
    received_at: float
    asr_ms: float = 0.0
    segment_id: str = ""
    status: str = "final"
    version: int = 1
    start_ms: int | None = None
    end_ms: int | None = None
    stability: str = STABILITY_STABILIZING
    stable_tokens: tuple[str, ...] = ()
    confidence: float | None = None
    provider: str = ""
    language: str = ""
    translation_context_chunks: tuple[str, ...] = ()
    translation_policy: str = ""
    translation_reason: str = ""


@dataclass(slots=True)
class AudioWorkItem:
    path: Path
    received_at: float
    segment_id: str = ""
    status: str = "final"
    version: int = 1


@dataclass(slots=True)
class TTSWorkItem:
    segment_id: str = ""
    text: str = ""
    status: str = "final"
    revision_count: int = 0
    created_at: float = field(default_factory=time.monotonic)


ADAPTIVE_NORMAL = "normal"
ADAPTIVE_DEGRADED = "degraded"
ADAPTIVE_RECOVERING = "recovering"


class InterpretationPipeline:
    def __init__(
        self,
        config: AppConfig,
        logger: RichLogger,
        transcriber: Transcriber,
        dictionary: Optional[Dict[str, str]] = None,
        translator: Optional[OpenAITranslator] = None,
        tts_engine: Optional[TTSEngineProtocol] = None,
        terminology: Optional[TranslationTerminology] = None,
    ) -> None:
        self.config = config
        self.logger = logger
        self.transcriber = transcriber
        self.dictionary = dictionary or {}
        self.translator = translator
        self.tts_engine = tts_engine
        self.terminology = terminology or TranslationTerminology()

        self.recognizer = sr.Recognizer()
        self.audio_queue: "queue.Queue[Optional[Union[Path, AudioWorkItem]]]" = queue.Queue()
        self.partial_audio_queue: "queue.Queue[Optional[AudioWorkItem]]" = queue.Queue(maxsize=1)
        self.transcription_queue: "queue.Queue[Optional[Union[str, TranscriptItem]]]" = queue.Queue()
        self.translation_queue: Optional["queue.Queue[Optional[Union[str, TranscriptItem]]]"] = (
            queue.Queue() if translator is not None and config.enable_translation else None
        )
        self.presentation = PresentationCoordinator.from_config(config)
        self.tts_queue: Optional["queue.Queue[Optional[TTSWorkItem]]"] = (
            queue.Queue(maxsize=max(1, int(getattr(config, "tts_queue_max", 3))))
            if tts_engine is not None and self.presentation.should_create_tts_worker()
            else None
        )
        self.previous_chunks: Deque[str] = deque(maxlen=config.chunk_history)
        self.translation_policy = IncrementalTranslationPolicy.from_name(
            getattr(config, "incremental_translation_policy", None)
        )
        self._last_partial_translation_at = 0.0
        self._adaptive_strategy = ADAPTIVE_NORMAL
        self._adaptive_recovering_ticks = 0
        self._recent_translation_ms: Deque[float] = deque(maxlen=5)
        self._recent_asr_ms: Deque[float] = deque(maxlen=5)
        self._recent_partial_drop_pressure = 0
        self._partial_translation_dropped_count = 0
        self._last_provider_partial_asr_at = 0.0
        self.segment_store = SegmentStore()
        self.segment_consolidator = SegmentConsolidator(
            self.segment_store,
            versioning_enabled=getattr(config, "enable_segment_versioning", True),
            respect_locked_segments=getattr(config, "revision_respect_locked_segments", True),
        )
        self.correction_engine: Optional[CorrectionEngine] = (
            CorrectionEngine(translator, window=config.correction_window)
            if translator is not None and config.correction_enabled
            else None
        )
        self.asr_correction_engine: Optional[ASRCorrectionEngine] = (
            ASRCorrectionEngine(
                translator,
                window=getattr(config, "asr_correction_window", 3),
                max_revisions=getattr(config, "asr_correction_max_revisions", 2),
            )
            if translator is not None and bool(getattr(config, "asr_correction_enabled", True))
            else None
        )
        self.revision_coordinator: RevisionCoordinator | None = (
            RevisionCoordinator(
                source_engine=self.asr_correction_engine,
                translation_engine=self.correction_engine,
                fallback_window=getattr(config, "correction_window", 3),
            )
            if self.asr_correction_engine is not None or self.correction_engine is not None
            else None
        )
        self.threads: list[threading.Thread] = []
        self._stopping = threading.Event()
        self._paused = threading.Event()
        self._stop_listening = None
        self._vad_capture: Optional[VADStreamCapture] = None
        self._rolling_buffer: Optional[RollingAudioBuffer] = None
        self._active_partial_id = ""
        self._partial_lock = threading.Lock()
        self._fallback_lock = threading.Lock()
        self._last_partial_at = 0.0
        self._streaming_segment_ids: dict[str, str] = {}
        self._provider_health: dict[str, ProviderHealth] = {}
        self._seen_terminology_hits: set[tuple[str, str]] = set()
        self._tts_history: set[tuple[str, str]] = set()
        self._tts_latest_by_segment: dict[str, tuple[str, float]] = {}
        self._tts_started_segments: set[str] = set()
        self._tts_lock = threading.RLock()
        self._tts_current_item: Optional[TTSWorkItem] = None
        self._tts_stop_requested = threading.Event()
        self._tts_spoken_count = 0
        self._tts_dropped_count = 0
        self._tts_failed_count = 0
        self._audio_worker_started = False
        self._partial_worker_started = False
        self._asr_fallback_started = False

    def start(self) -> None:
        self._stopping.clear()
        self._paused.clear()
        self._emit_provider_health(
            ProviderHealth(
                name="demo",
                status="running" if getattr(self.config, "demo_mode", False) else "disabled",
                message="演示模式已启用，正在使用推荐配置。"
                if getattr(self.config, "demo_mode", False)
                else "演示模式未启用。",
            )
        )
        self._emit_provider_health(ProviderHealth(name="translation", status="ready", message="翻译服务待命。"))
        self._emit_provider_health(
            ProviderHealth(
                name="tts",
                status="ready" if self.tts_queue is not None else "disabled",
                message="稳定译文语音播报待命。" if self.tts_queue is not None else "语音播报关闭。",
            )
        )
        self._start_workers()

        if self._use_vad_capture():
            self._start_vad_capture()
            return

        self._start_legacy_capture()

    def _start_legacy_capture(self) -> None:
        microphone = sr.Microphone(device_index=self.config.input_device_index)
        self._emit_provider_health(ProviderHealth(name="mic", status="connecting", message="正在初始化麦克风。"))
        self.recognizer.pause_threshold = self.config.pause_threshold
        with microphone as source:
            self.logger.log_panel(
                f"Adjusting for ambient noise... (Language: {self.config.input_language})",
                "ACTION",
                "blue1",
            )
            self.recognizer.adjust_for_ambient_noise(source, duration=self.config.ambient_duration)

        self._stop_listening = self.recognizer.listen_in_background(
            sr.Microphone(device_index=self.config.input_device_index),
            self._callback,
            phrase_time_limit=self.config.phrase_time_limit,
        )
        self.logger.log_panel("Start speaking. Press Stop to exit", "ACTION", "green1")
        self._emit_provider_health(ProviderHealth(name="mic", status="running", message="麦克风采集运行中。"))

    def _start_vad_capture(self) -> None:
        if self._use_provider_streaming_asr():
            self._start_provider_stream()
        elif self._use_rolling_partial_asr():
            max_seconds = max(
                float(getattr(self.config, "partial_window_seconds", 6.0)),
                float(getattr(self.config, "max_segment_seconds", 8.0)),
            )
            self._rolling_buffer = RollingAudioBuffer(
                sample_rate=16000,
                sample_width=2,
                channels=1,
                max_seconds=max_seconds,
            )
        self._vad_capture = VADStreamCapture(
            config=self.config,
            logger=self.logger,
            on_segment=self._discard_audio_file if self._use_provider_streaming_asr() else self._enqueue_audio_file,
            on_frame=self._push_provider_audio if self._use_provider_streaming_asr() else (
                self._handle_audio_frame if self._use_rolling_partial_asr() else None
            ),
            is_active=lambda: not self._stopping.is_set() and not self._paused.is_set(),
        )
        self._vad_capture.start()
        self.logger.log_panel("Start speaking. VAD segmentation is active.", "ACTION", "green1")
        capture_message = (
            "Loopback 系统音频采集运行中。"
            if getattr(self.config, "input_source_mode", "device") == "loopback"
            else "VAD 音频采集运行中。"
        )
        self._emit_provider_health(ProviderHealth(name="mic", status="running", message=capture_message))

    def _use_vad_capture(self) -> bool:
        return bool(
            getattr(self.config, "vad_enabled", False)
            or getattr(self.config, "audio_capture_mode", "legacy") == "vad"
        )

    def _use_streaming_asr(self) -> bool:
        return bool(self._use_vad_capture() and getattr(self.config, "streaming_asr_enabled", False))

    def _use_rolling_partial_asr(self) -> bool:
        return bool(self._use_streaming_asr() and not self._use_provider_streaming_asr())

    def _use_provider_streaming_asr(self) -> bool:
        return bool(
            self._use_vad_capture()
            and getattr(self.config, "asr_provider", "") == "dashscope_realtime"
            and callable(getattr(self.transcriber, "start_stream", None))
            and callable(getattr(self.transcriber, "push_audio", None))
        )

    def pause(self) -> None:
        if self._stopping.is_set():
            return
        self._paused.set()
        if self._vad_capture is not None:
            self._vad_capture.reset()
        if self._rolling_buffer is not None:
            self._rolling_buffer.clear()
        self._clear_active_partial()
        self._streaming_segment_ids.clear()
        drained = self._drain_pending_work()
        self.logger.log_panel(
            f"Paused. Cleared {drained} pending chunk(s).",
            "ACTION",
            "yellow",
        )

    def resume(self) -> None:
        if self._stopping.is_set():
            return
        self._paused.clear()
        self.logger.log_panel("Resumed listening.", "ACTION", "green1")

    @property
    def is_paused(self) -> bool:
        return self._paused.is_set()

    def clear_tts_queue(self) -> int:
        """Drop pending speech work without touching ASR, translation, or subtitles."""

        dropped = self._drain_tts_queue(count_dropped=True)
        if dropped:
            self._emit_provider_health(
                ProviderHealth(name="tts", status="ready", message=f"已清空 {dropped} 条待播译文。")
            )
        else:
            self._emit_provider_health(ProviderHealth(name="tts", status="ready", message="播报队列为空。"))
        self._log_pipeline_metrics(PipelineMetrics(stage="tts_cleared"))
        return dropped

    def stop_current_tts(self) -> bool:
        """Request the current TTS playback to stop if the engine supports it."""

        with self._tts_lock:
            has_current = self._tts_current_item is not None
            if has_current:
                self._tts_stop_requested.set()
        stopper = getattr(self.tts_engine, "stop", None)
        if has_current and callable(stopper):
            stopper()
        message = "已请求停止当前播报。" if has_current else "当前没有正在播报的译文。"
        self._emit_provider_health(ProviderHealth(name="tts", status="ready", message=message))
        self._log_pipeline_metrics(PipelineMetrics(stage="tts_stop_requested"))
        return has_current

    def stop(self) -> None:
        self._stopping.set()
        self._paused.clear()
        if self._vad_capture:
            self._vad_capture.stop(timeout=self.config.stop_join_timeout)
            self._vad_capture = None
        stop_stream = getattr(self.transcriber, "stop_stream", None)
        if callable(stop_stream):
            stop_stream()
        if self._rolling_buffer is not None:
            self._rolling_buffer.clear()
        if self._stop_listening:
            self._stop_listening(wait_for_stop=False)
            self._stop_listening = None
        with self._tts_lock:
            has_current_tts = self._tts_current_item is not None
        if has_current_tts:
            self.stop_current_tts()
        
        self._drain_pending_work()

        self.logger.log_panel("Stopping listening...", "ACTION", "magenta3")
        self._emit_provider_health(ProviderHealth(name="mic", status="stopped", message="音频采集已停止。"))
        self._emit_provider_health(ProviderHealth(name="asr", status="stopped", message="ASR 已停止。"))
        self._shutdown_workers()
        self.logger.save_transcript()

    def run(self) -> None:
        self.start()
        self.logger.log_panel("Start speaking. Press CTRL+C to exit", "ACTION", "green1")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def _start_workers(self) -> None:
        if self._use_vad_capture():
            if not self._use_provider_streaming_asr():
                self._start_audio_worker_once()
            if self._use_rolling_partial_asr():
                self._start_partial_worker_once()

        transcription_thread = threading.Thread(target=self._transcription_worker, daemon=True)
        transcription_thread.start()
        self.threads.append(transcription_thread)

        if self.translation_queue is not None and self.translator:
            translation_thread = threading.Thread(target=self._translation_worker, daemon=True)
            translation_thread.start()
            self.threads.append(translation_thread)

        if self.tts_queue is not None and self.tts_engine:
            tts_thread = threading.Thread(target=self._tts_worker, daemon=True)
            tts_thread.start()
            self.threads.append(tts_thread)

    def _start_audio_worker_once(self) -> None:
        if self._audio_worker_started:
            return
        audio_thread = threading.Thread(target=self._audio_worker, daemon=True)
        audio_thread.start()
        self.threads.append(audio_thread)
        self._audio_worker_started = True

    def _start_partial_worker_once(self) -> None:
        if self._partial_worker_started:
            return
        partial_thread = threading.Thread(target=self._partial_audio_worker, daemon=True)
        partial_thread.start()
        self.threads.append(partial_thread)
        self._partial_worker_started = True

    def _shutdown_workers(self) -> None:
        # Send termination signals
        if self._audio_worker_started:
            self.audio_queue.put(None)
        if self._partial_worker_started:
            self.partial_audio_queue.put(None)
        self.transcription_queue.put(None)
        if self.translation_queue is not None:
            self.translation_queue.put(None)
        if self.tts_queue is not None:
            self._signal_tts_shutdown()
        
        # Wait for threads to finish with a timeout to avoid hanging
        for thread in self.threads:
            thread.join(timeout=self.config.stop_join_timeout)

    def _drain_queue(self, target_queue: "queue.Queue") -> int:
        drained = 0
        while True:
            try:
                item = target_queue.get_nowait()
            except queue.Empty:
                break
            else:
                drained += 1
                if isinstance(item, AudioWorkItem):
                    item.path.unlink(missing_ok=True)
                elif isinstance(item, Path):
                    item.unlink(missing_ok=True)
                try:
                    target_queue.task_done()
                except ValueError:
                    pass
        return drained

    def _drain_pending_work(self) -> int:
        drained = self._drain_queue(self.audio_queue)
        drained += self._drain_queue(self.partial_audio_queue)
        drained += self._drain_queue(self.transcription_queue)
        if self.translation_queue:
            drained += self._drain_queue(self.translation_queue)
        if self.tts_queue:
            drained += self._drain_queue(self.tts_queue)
        return drained

    def _callback(self, recognizer: sr.Recognizer, audio: sr.AudioData) -> None:
        if self._stopping.is_set() or self._paused.is_set():
            return
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as buffer:
                buffer.write(audio.get_wav_data())
                temp_path = Path(buffer.name)

            self._transcribe_audio_file(temp_path)
        except Exception as error:  # pragma: no cover - runtime safety
            self.logger.log_exception(error)
        finally:
            if temp_path:
                temp_path.unlink(missing_ok=True)

    def _enqueue_audio_file(self, audio_path: Path) -> None:
        if self._stopping.is_set() or self._paused.is_set():
            audio_path.unlink(missing_ok=True)
            return
        segment_id = self._take_active_partial_id()
        version = self._next_segment_version(segment_id) if segment_id else 1
        if self._rolling_buffer is not None:
            self._rolling_buffer.clear()
        self._drain_queue(self.partial_audio_queue)
        self.audio_queue.put(
            AudioWorkItem(
                path=audio_path,
                received_at=time.monotonic(),
                segment_id=segment_id,
                status="final",
                version=version,
            )
        )

    def _handle_audio_frame(self, frame: bytes) -> None:
        if self._rolling_buffer is None or self._stopping.is_set() or self._paused.is_set():
            return
        self._rolling_buffer.append(frame)
        now = time.monotonic()
        interval_seconds = max(0.2, self._adaptive_partial_asr_interval_ms() / 1000.0)
        if now - self._last_partial_at < interval_seconds:
            return
        self._last_partial_at = now
        path = self._rolling_buffer.write_snapshot_wav(
            getattr(self.config, "partial_window_seconds", 6.0),
            min_seconds=max(0.3, float(getattr(self.config, "min_segment_seconds", 0.5))),
        )
        if path is None:
            return
        segment_id = self._ensure_active_partial_id()
        self._replace_pending_partial(
            AudioWorkItem(
                path=path,
                received_at=now,
                segment_id=segment_id,
                status="partial",
                version=self._current_segment_version(segment_id),
            )
        )

    def _ensure_active_partial_id(self) -> str:
        with self._partial_lock:
            if not self._active_partial_id:
                self._active_partial_id = self.segment_consolidator.begin_partial().segment_id
            return self._active_partial_id

    def _take_active_partial_id(self) -> str:
        with self._partial_lock:
            segment_id = self._active_partial_id
            self._active_partial_id = ""
            return segment_id

    def _clear_active_partial(self) -> None:
        with self._partial_lock:
            self._active_partial_id = ""

    def _is_current_partial(self, segment_id: str) -> bool:
        with self._partial_lock:
            return bool(segment_id and segment_id == self._active_partial_id)

    def _accepts_partial(self, segment_id: str) -> bool:
        return self._use_provider_streaming_asr() or self._is_current_partial(segment_id)

    def _current_segment_version(self, segment_id: str) -> int:
        return self.segment_consolidator.current_version(segment_id)

    def _next_segment_version(self, segment_id: str) -> int:
        return self.segment_consolidator.next_version(segment_id)

    def _is_stale_transcript_item(self, item: TranscriptItem) -> bool:
        return self.segment_consolidator.is_stale(item.segment_id, item.version)

    def _log_stale_event(self, item: TranscriptItem, stage: str) -> None:
        self._log_queue_status(
            f"Dropped stale {item.status} transcript for {item.segment_id} at {stage}; "
            f"event_version={item.version}, current_version={self._current_segment_version(item.segment_id)}."
        )
        self._log_pipeline_metrics(PipelineMetrics(stage="stale_event_dropped"))

    def _replace_pending_partial(self, item: AudioWorkItem) -> None:
        self._drain_queue(self.partial_audio_queue)
        try:
            self.partial_audio_queue.put_nowait(item)
        except queue.Full:
            item.path.unlink(missing_ok=True)

    def _discard_audio_file(self, audio_path: Path) -> None:
        audio_path.unlink(missing_ok=True)

    def _start_provider_stream(self) -> None:
        start_stream = getattr(self.transcriber, "start_stream", None)
        if not callable(start_stream):
            return
        callbacks = StreamingCallbacks(
            on_partial=lambda event: self._on_streaming_asr_event(event, "partial"),
            on_final=lambda event: self._on_streaming_asr_event(event, "final"),
            on_error=self._on_streaming_asr_error,
            on_health=self._on_provider_health,
        )
        start_stream(callbacks)

    def _push_provider_audio(self, frame: bytes) -> None:
        push_audio = getattr(self.transcriber, "push_audio", None)
        if callable(push_audio):
            push_audio(frame)

    def _on_streaming_asr_event(self, event: ASREvent, status: str) -> None:
        if self._stopping.is_set() or self._paused.is_set():
            return
        text = event.text.strip()
        if not text:
            return
        status = str(getattr(event, "status", "") or status or STATUS_FINAL).strip()
        if status == STATUS_PARTIAL and not self._accept_adaptive_partial_asr_event(event.received_at):
            return
        segment_id = self._internal_stream_segment_id(event.segment_id)
        version = (
            self._next_segment_version(segment_id)
            if status == STATUS_FINAL
            else self._current_segment_version(segment_id)
        )
        if status == STATUS_FINAL:
            self._streaming_segment_ids.pop(event.segment_id, None)
        self.transcription_queue.put(
            TranscriptItem(
                text=text,
                received_at=event.received_at or time.monotonic(),
                asr_ms=event.asr_ms,
                segment_id=segment_id,
                status=status,
                version=version,
                start_ms=getattr(event, "start_ms", None),
                end_ms=getattr(event, "end_ms", None),
                stability=getattr(event, "stability", "") or (
                    STABILITY_STABILIZING if status == STATUS_FINAL else STABILITY_UNSTABLE
                ),
                stable_tokens=tuple(getattr(event, "stable_tokens", ()) or ()),
                confidence=getattr(event, "confidence", None),
                provider=getattr(event, "provider", "") or getattr(self.config, "asr_provider", ""),
                language=getattr(event, "language", "") or getattr(self.config, "input_language", ""),
            )
        )
        self._emit_provider_health(ProviderHealth(name="asr", status="running", message="实时 ASR 正常输出。"))
        self._log_pipeline_metrics(PipelineMetrics(stage=f"{status}_asr", asr_ms=event.asr_ms))

    def _internal_stream_segment_id(self, external_id: str) -> str:
        external_id = external_id.strip() or f"dashscope_{time.monotonic_ns()}"
        segment_id = self._streaming_segment_ids.get(external_id)
        if segment_id:
            return segment_id
        segment_id = self.segment_consolidator.begin_partial().segment_id
        self._streaming_segment_ids[external_id] = segment_id
        return segment_id

    def _on_streaming_asr_error(self, error: Exception) -> None:
        message = getattr(error, "user_message", "") or friendly_error_message(error, context="ASR")
        self._emit_provider_health(
            ProviderHealth(name="asr", status="error", message=message, last_error=str(error))
        )
        self.logger.log_panel(message, "ASR", "yellow")
        if getattr(self.config, "asr_fallback_enabled", True) and getattr(error, "recoverable", True):
            threading.Thread(target=self._fallback_to_local_asr, args=(error,), daemon=True).start()

    def _fallback_to_local_asr(self, error: Exception) -> None:
        with self._fallback_lock:
            if self._asr_fallback_started or self._stopping.is_set():
                return
            self._asr_fallback_started = True

        self._emit_provider_health(
            ProviderHealth(
                name="asr",
                status="fallback",
                message="云端 ASR 不可用，正在降级到本地 faster-whisper。",
                last_error=str(error),
            )
        )
        try:
            if self._vad_capture is not None:
                self._vad_capture.stop(timeout=self.config.stop_join_timeout)
                self._vad_capture = None
            stop_stream = getattr(self.transcriber, "stop_stream", None)
            if callable(stop_stream):
                stop_stream()
            if self._rolling_buffer is not None:
                self._rolling_buffer.clear()
            self._clear_active_partial()
            self._streaming_segment_ids.clear()
            self._drain_queue(self.partial_audio_queue)
            self._drain_queue(self.audio_queue)

            self.config.asr_provider = "local_faster_whisper"
            self.config.audio_capture_mode = "vad"
            self.config.vad_enabled = True
            self.config.streaming_asr_enabled = True
            self.config.whisper_internal_vad = False
            self.transcriber = create_transcriber(self.config)
            self._start_audio_worker_once()
            if self._use_rolling_partial_asr():
                self._start_partial_worker_once()
            if not self._stopping.is_set():
                self._start_vad_capture()
            self._emit_provider_health(
                ProviderHealth(name="asr", status="running", message="已降级到本地 faster-whisper。")
            )
        except Exception as fallback_error:  # pragma: no cover - runtime fallback safety
            message = friendly_error_message(fallback_error, context="ASR")
            self._emit_provider_health(
                ProviderHealth(name="asr", status="error", message=message, last_error=str(fallback_error))
            )
            self.logger.log_panel(message, "ASR", "yellow")

    def _on_provider_health(self, health: ProviderHealth) -> None:
        self._emit_provider_health(health)

    def _audio_worker(self) -> None:
        while True:
            item = self.audio_queue.get()
            if item is None:
                self.audio_queue.task_done()
                break
            try:
                if self._stopping.is_set() or self._paused.is_set():
                    continue
                if isinstance(item, AudioWorkItem):
                    self._transcribe_audio_file(
                        item.path,
                        segment_id=item.segment_id,
                        status=item.status,
                        received_at=item.received_at,
                        version=item.version,
                    )
                else:
                    self._transcribe_audio_file(item)
            except Exception as error:  # pragma: no cover - runtime safety
                message = friendly_error_message(error, context="ASR")
                self._emit_provider_health(
                    ProviderHealth(name="asr", status="error", message=message, last_error=str(error))
                )
                self.logger.log_panel(message, "ASR", "yellow")
            finally:
                if isinstance(item, AudioWorkItem):
                    item.path.unlink(missing_ok=True)
                else:
                    item.unlink(missing_ok=True)
                self.audio_queue.task_done()

    def _partial_audio_worker(self) -> None:
        while True:
            item = self.partial_audio_queue.get()
            if item is None:
                self.partial_audio_queue.task_done()
                break
            try:
                if self._stopping.is_set() or self._paused.is_set():
                    continue
                if not self._accepts_partial(item.segment_id):
                    continue
                self._transcribe_audio_file(
                    item.path,
                    segment_id=item.segment_id,
                    status="partial",
                    received_at=item.received_at,
                    version=item.version,
                )
            except Exception as error:  # pragma: no cover - runtime safety
                message = friendly_error_message(error, context="ASR")
                self._emit_provider_health(
                    ProviderHealth(name="asr", status="error", message=message, last_error=str(error))
                )
                self.logger.log_panel(message, "ASR", "yellow")
            finally:
                item.path.unlink(missing_ok=True)
                self.partial_audio_queue.task_done()

    def _transcribe_audio_file(
        self,
        audio_path: Path,
        *,
        segment_id: str = "",
        status: str = "final",
        received_at: Optional[float] = None,
        version: int = 1,
    ) -> None:
        if self._stopping.is_set() or self._paused.is_set():
            return
        received_at = received_at or time.monotonic()
        text = self.transcriber.transcribe_file(audio_path, getattr(self.config, "input_language", "en"))
        asr_ms = (time.monotonic() - received_at) * 1000.0
        cleaned = text.strip()
        if cleaned and not self._stopping.is_set() and not self._paused.is_set():
            if status == "partial" and not self._accepts_partial(segment_id):
                return
            self._emit_provider_health(ProviderHealth(name="asr", status="running", message="ASR 识别正常。"))
            self.transcription_queue.put(
                TranscriptItem(
                    text=cleaned,
                    received_at=received_at,
                    asr_ms=asr_ms,
                    segment_id=segment_id,
                    status=status,
                    version=version,
                    stability=STABILITY_STABILIZING if status == STATUS_FINAL else STABILITY_UNSTABLE,
                    provider=getattr(self.config, "asr_provider", "") or getattr(self.config, "transcriber", ""),
                    language=getattr(self.config, "input_language", ""),
                )
            )
            self._log_pipeline_metrics(PipelineMetrics(stage=f"{status}_asr", asr_ms=asr_ms))

    def _transcription_worker(self) -> None:
        while True:
            item = self.transcription_queue.get()
            if item is None:
                self.transcription_queue.task_done()
                break
            if self._stopping.is_set() or self._paused.is_set():
                self.transcription_queue.task_done()
                continue
            text = item.text if isinstance(item, TranscriptItem) else item
            status = item.status if isinstance(item, TranscriptItem) else "final"
            if isinstance(item, TranscriptItem) and not item.segment_id:
                item.segment_id = self.segment_consolidator.begin_partial().segment_id
                item.version = self._current_segment_version(item.segment_id)
            if isinstance(item, TranscriptItem) and self._is_stale_transcript_item(item):
                self._log_stale_event(item, "transcription")
                self.transcription_queue.task_done()
                continue
            if status == "partial":
                if not self._accepts_partial(item.segment_id):
                    self.transcription_queue.task_done()
                    continue
                self._log_source_transcript(item, text, status)
            else:
                if isinstance(item, TranscriptItem):
                    self._log_source_transcript(item, text, status)
                else:
                    log_transcript = getattr(self.logger, "log_transcript", None)
                    if callable(log_transcript):
                        log_transcript(text)
                    else:
                        self.logger.log_text(text)
            if self.translation_queue is not None:
                self._enqueue_translation(item)
            self.transcription_queue.task_done()

    def _log_source_transcript(self, item: TranscriptItem, text: str, status: str) -> None:
        log_source = getattr(self.logger, "log_source", None)
        if callable(log_source):
            log_source(
                segment_id=item.segment_id,
                source_text=text,
                status=status,
                version=item.version,
                stability=item.stability,
            )
            return
        if status == STATUS_PARTIAL:
            self.logger.log_text(f"原文(临时): {text}")
            return
        log_transcript = getattr(self.logger, "log_transcript", None)
        if callable(log_transcript):
            log_transcript(text)
        else:
            self.logger.log_text(text)

    def _enqueue_translation(self, item: Union[str, TranscriptItem]) -> None:
        assert self.translation_queue is not None
        is_partial = isinstance(item, TranscriptItem) and item.status == STATUS_PARTIAL
        dropped = self._drop_pending_partials()
        if dropped:
            self._log_queue_status(
                f"Dropped {dropped} stale partial transcript chunk(s); translation queue size={self.translation_queue.qsize()}."
            )
            self._log_pipeline_metrics(
                PipelineMetrics(
                    stage="translation_partial_dropped",
                    partial_dropped_count=dropped,
                    message=f"dropped={dropped}",
                )
            )
        if is_partial:
            decision = self._decide_partial_translation(item)
            if not decision.should_translate:
                self._log_partial_translation_skip(decision)
                return
            item.text = decision.text
            item.translation_context_chunks = decision.context_chunks
            item.translation_policy = decision.policy
            item.translation_reason = decision.reason
        if self.translation_queue.qsize() >= self.config.max_translation_queue:
            if is_partial:
                self._log_queue_status(
                    "Dropped a stale partial transcript because final translation work is backed up."
                )
                self._log_pipeline_metrics(
                    PipelineMetrics(
                        stage="translation_partial_dropped",
                        partial_dropped_count=1,
                        message="max_translation_queue",
                    )
                )
                return
            self._log_queue_status(
                "Translation queue is full; keeping final transcript and allowing a temporary backlog."
            )
        self.translation_queue.put(item)
        if is_partial:
            self._last_partial_translation_at = time.monotonic()
        self._log_pipeline_metrics(PipelineMetrics(stage="queue"))

    def _drop_pending_partials(self) -> int:
        assert self.translation_queue is not None
        kept: list[Union[str, TranscriptItem]] = []
        dropped = 0
        while True:
            try:
                item = self.translation_queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, TranscriptItem) and item.status == STATUS_PARTIAL:
                dropped += 1
            else:
                kept.append(item)
            try:
                self.translation_queue.task_done()
            except ValueError:
                pass
        for item in kept:
            self.translation_queue.put(item)
        return dropped

    def _decide_partial_translation(self, item: TranscriptItem) -> TranslationDecision:
        if not bool(getattr(self.config, "partial_translation_enabled", True)):
            return TranslationDecision(
                should_translate=False,
                policy=self.translation_policy.name,
                status=item.status,
                text=item.text,
                reason="partial_translation_disabled",
            )
        now = time.monotonic()
        configured_interval_ms = int(getattr(self.config, "partial_translation_min_interval_ms", 0) or 0)
        base_interval_ms = configured_interval_ms or self.translation_policy.settings.min_partial_interval_ms
        interval_ms = self._adaptive_partial_translation_interval_ms(base_interval_ms)
        request = TranslationRequest(
            text=item.text,
            status=item.status,
            segment_id=item.segment_id,
            version=item.version,
            previous_chunks=tuple(self.previous_chunks),
            now=now,
            last_partial_translation_at=self._last_partial_translation_at,
            translation_queue_size=self.translation_queue.qsize() if self.translation_queue else 0,
            partial_translation_min_interval_ms=interval_ms,
        )
        return self.translation_policy.decide(request)

    def _log_partial_translation_skip(self, decision: TranslationDecision) -> None:
        assert self.translation_queue is not None
        self._log_queue_status(
            f"Skipped partial translation ({decision.reason}); translation queue size={self.translation_queue.qsize()}."
        )
        self._log_pipeline_metrics(
            PipelineMetrics(
                stage="translation_partial_skipped",
                message=decision.reason,
            )
        )

    def _log_queue_status(self, message: str) -> None:
        log_queue_status = getattr(self.logger, "log_queue_status", None)
        if callable(log_queue_status):
            log_queue_status(message)
        else:
            self.logger.log_panel(message, "QUEUE", "yellow")

    def _translation_worker(self) -> None:
        assert self.translation_queue is not None
        assert self.translator is not None
        while True:
            item = self.translation_queue.get()
            if item is None:
                self.translation_queue.task_done()
                break
            if self._stopping.is_set() or self._paused.is_set():
                self.translation_queue.task_done()
                continue
            try:
                text = item.text if isinstance(item, TranscriptItem) else item
                status = item.status if isinstance(item, TranscriptItem) else "final"
                if isinstance(item, TranscriptItem) and self._is_stale_transcript_item(item):
                    self._log_stale_event(item, "translation")
                    continue
                if status == STATUS_PARTIAL and not self._accepts_partial(item.segment_id):
                    continue
                previous_chunks: Sequence[str] = self.previous_chunks
                merge_candidates: Sequence[str] = ()
                if (
                    isinstance(item, TranscriptItem)
                    and status == STATUS_PARTIAL
                    and item.translation_context_chunks
                ):
                    previous_chunks = item.translation_context_chunks
                elif status == STATUS_FINAL:
                    final_plan = self._build_final_translation_plan(text)
                    text = final_plan.text
                    previous_chunks = final_plan.context_chunks
                    merge_candidates = final_plan.merge_candidates
                    if final_plan.wait_ms > 0:
                        self._wait_for_final_translation(final_plan.wait_ms, final_plan.reason)
                        if self._stopping.is_set() or self._paused.is_set():
                            continue
                        if isinstance(item, TranscriptItem) and self._is_stale_transcript_item(item):
                            self._log_stale_event(item, "translation")
                            continue
                stream_segment_id = item.segment_id if isinstance(item, TranscriptItem) else ""
                can_stream_translation = bool(
                    self._streaming_translation_enabled()
                    and callable(getattr(self.translator, "translate_stream", None))
                )
                if can_stream_translation and (
                    not stream_segment_id or self.segment_consolidator.find(stream_segment_id) is None
                ):
                    stream_segment_id = self.segment_consolidator.begin_partial().segment_id
                    if isinstance(item, TranscriptItem):
                        item.segment_id = stream_segment_id
                stream_update = self._translation_stream_preview_callback(
                    segment_id=stream_segment_id,
                    source_text=text,
                    status=status,
                    version=item.version if isinstance(item, TranscriptItem) else 1,
                )
                translation_started_at = time.monotonic()
                translated = self._translate_text(
                    sentence=text,
                    target_language=self.config.translation_language,
                    previous_chunks=previous_chunks,
                    topic=self.config.topic,
                    source_language=getattr(self.config, "input_language", "en"),
                    translation_status=status,
                    merge_candidates=merge_candidates,
                    on_stream_update=stream_update,
                )
                self._emit_provider_health(
                    ProviderHealth(name="translation", status="running", message="翻译接口正常。")
                )
                translation_ms = (time.monotonic() - translation_started_at) * 1000.0
                if self._stopping.is_set() or self._paused.is_set():
                    continue
                if isinstance(item, TranscriptItem) and self._is_stale_transcript_item(item):
                    self._log_stale_event(item, "translation")
                    continue
                if status == STATUS_PARTIAL:
                    if not self._accepts_partial(item.segment_id):
                        continue
                    metadata = self._segment_metadata(item) if isinstance(item, TranscriptItem) else {}
                    result = self.segment_consolidator.consolidate_translation(
                        segment_id=item.segment_id,
                        source_text=text,
                        translated_text=translated,
                        status=STATUS_PARTIAL,
                        **metadata,
                    )
                    if not result.accepted or result.segment is None:
                        self._log_pipeline_metrics(PipelineMetrics(stage="stale_event_dropped", message=result.reason))
                        continue
                    segment = result.segment
                    self._log_translation(segment, status="partial")
                    self._log_pipeline_metrics(
                        PipelineMetrics(
                            stage="translation_partial",
                            asr_ms=item.asr_ms,
                            translation_ms=translation_ms,
                            total_ms=(time.monotonic() - item.received_at) * 1000.0,
                            message=item.translation_reason,
                        )
                    )
                    continue

                segment_id = item.segment_id if isinstance(item, TranscriptItem) else stream_segment_id
                metadata = self._segment_metadata(item) if isinstance(item, TranscriptItem) else {}
                result = self.segment_consolidator.consolidate_translation(
                    segment_id=segment_id,
                    source_text=text,
                    translated_text=translated,
                    status=STATUS_FINAL,
                    **metadata,
                )
                if not result.accepted or result.segment is None:
                    self._log_pipeline_metrics(PipelineMetrics(stage="stale_event_dropped", message=result.reason))
                    continue
                segment = result.segment
                self._log_translation(segment, status="final")
                total_ms = None
                asr_ms = None
                if isinstance(item, TranscriptItem):
                    asr_ms = item.asr_ms
                    total_ms = (time.monotonic() - item.received_at) * 1000.0
                self._log_pipeline_metrics(
                    PipelineMetrics(
                        stage="translation",
                        asr_ms=asr_ms,
                        translation_ms=translation_ms,
                        total_ms=total_ms,
                    )
                )
                revision_count_before = segment.revision_count
                self._sync_previous_chunks()
                self._correct_recent_revisions()
                if segment.revision_count == revision_count_before:
                    self._enqueue_stable_tts(segment, "final")
            except Exception as error:  # pragma: no cover - runtime safety
                message = friendly_error_message(error, context="翻译")
                self._emit_provider_health(
                    ProviderHealth(name="translation", status="error", message=message, last_error=str(error))
                )
                self.logger.log_panel(message, "ERROR", "red")
            finally:
                self.translation_queue.task_done()

    def _build_final_translation_plan(self, text: str):
        merge_window = max(0, int(getattr(self.config, "final_merge_window", 3) or 0))
        return build_final_translation_plan(
            text=text,
            previous_chunks=tuple(self.previous_chunks),
            recent_source_chunks=self._recent_stable_source_chunks(merge_window),
            policy_name=getattr(self.config, "incremental_translation_policy", None),
            scenario_preset=getattr(self.config, "scenario_preset", None),
        )

    def _recent_stable_source_chunks(self, limit: int) -> tuple[str, ...]:
        if limit <= 0:
            return ()
        chunks = [
            segment.source_text.strip()
            for segment in self.segment_store.entries()
            if segment.status != STATUS_PARTIAL and segment.source_text.strip()
        ]
        return tuple(chunks[-limit:])

    def _wait_for_final_translation(self, wait_ms: int, reason: str) -> None:
        wait_ms = max(0, min(300, int(wait_ms)))
        if wait_ms <= 0:
            return
        self._log_pipeline_metrics(
            PipelineMetrics(stage="translation_final_wait", message=f"{reason}:{wait_ms}ms")
        )
        self._stopping.wait(wait_ms / 1000.0)

    def _translate_text(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates: Sequence[str] = (),
        on_stream_update: Optional[Callable[[str], None]] = None,
    ) -> str:
        assert self.translator is not None
        if on_stream_update is not None and self._streaming_translation_enabled():
            streamed = self._translate_text_stream(
                sentence=sentence,
                target_language=target_language,
                previous_chunks=previous_chunks,
                topic=topic,
                source_language=source_language,
                translation_status=translation_status,
                merge_candidates=merge_candidates,
                on_stream_update=on_stream_update,
            )
            if streamed and streamed.strip():
                return streamed

        method = self.translator.translate
        kwargs = self._translation_call_kwargs(
            method,
            sentence=sentence,
            target_language=target_language,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
            translation_status=translation_status,
            merge_candidates=merge_candidates,
        )
        return method(**kwargs)

    def _translate_text_stream(
        self,
        *,
        sentence: str,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates: Sequence[str] = (),
        on_stream_update: Callable[[str], None],
    ) -> Optional[str]:
        assert self.translator is not None
        method = getattr(self.translator, "translate_stream", None)
        if not callable(method):
            return None
        kwargs = self._translation_call_kwargs(
            method,
            sentence=sentence,
            target_language=target_language,
            previous_chunks=previous_chunks,
            topic=topic,
            source_language=source_language,
            translation_status=translation_status,
            merge_candidates=merge_candidates,
        )
        chunks: list[str] = []
        try:
            stream = method(**kwargs)
            if isinstance(stream, str):
                on_stream_update(stream)
                return stream.strip()
            for chunk in stream:
                if self._stopping.is_set() or self._paused.is_set():
                    break
                text = str(chunk or "")
                if not text:
                    continue
                chunks.append(text)
                on_stream_update("".join(chunks))
        except Exception as error:
            self._log_queue_status(f"Streaming translation failed; falling back to non-streaming translation: {error}")
            return None
        return "".join(chunks).strip()

    def _translation_call_kwargs(
        self,
        method,
        *,
        sentence: str,
        target_language: str,
        previous_chunks: Sequence[str],
        topic: str,
        source_language: str = "",
        translation_status: str = STATUS_FINAL,
        merge_candidates: Sequence[str] = (),
    ) -> dict[str, object]:
        kwargs: dict[str, object] = {
            "sentence": sentence,
            "target_language": target_language,
            "previous_chunks": previous_chunks,
            "topic": topic,
            "source_language": source_language,
        }
        optional_kwargs = {
            "translation_status": translation_status,
            "merge_candidates": merge_candidates,
        }
        try:
            signature = inspect.signature(method)
        except (TypeError, ValueError):
            kwargs.update(optional_kwargs)
        else:
            parameters = signature.parameters
            accepts_extra_kwargs = any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                for parameter in parameters.values()
            )
            for key, value in optional_kwargs.items():
                if accepts_extra_kwargs or key in parameters:
                    kwargs[key] = value
        return kwargs

    def _streaming_translation_enabled(self) -> bool:
        return bool(getattr(self.config, "streaming_translation_enabled", True))

    def _translation_stream_preview_callback(
        self,
        *,
        segment_id: str,
        source_text: str,
        status: str,
        version: int,
    ) -> Optional[Callable[[str], None]]:
        if not self._streaming_translation_enabled() or not segment_id:
            return None
        update_interval = max(
            0,
            int(getattr(self.config, "translation_stream_update_interval_ms", 80) or 0),
        ) / 1000.0
        last_text = ""
        last_at = 0.0

        def _update(translated_text: str) -> None:
            nonlocal last_text, last_at
            text = str(translated_text or "").strip()
            if not text or text == last_text:
                return
            now = time.monotonic()
            first_update = not last_text
            grew_enough = len(text) - len(last_text) >= 4
            if not first_update and update_interval and now - last_at < update_interval and not grew_enough:
                return
            last_text = text
            last_at = now
            self._log_translation_preview(
                segment_id=segment_id,
                source_text=source_text,
                translated_text=text,
                status=STATUS_PARTIAL if status in {STATUS_PARTIAL, STATUS_FINAL} else status,
                version=version,
            )

        return _update

    def _log_translation_preview(
        self,
        *,
        segment_id: str,
        source_text: str,
        translated_text: str,
        status: str,
        version: int,
    ) -> None:
        log_translation = getattr(self.logger, "log_translation", None)
        if not callable(log_translation):
            return
        base_kwargs = {
            "segment_id": segment_id,
            "source_text": source_text,
            "translated_text": translated_text,
            "status": status,
            "version": version,
            "stability": STABILITY_UNSTABLE,
            "locked": False,
            "preview": True,
        }
        variants = [
            base_kwargs,
            {key: value for key, value in base_kwargs.items() if key != "preview"},
            {
                key: value
                for key, value in base_kwargs.items()
                if key not in {"preview", "stability", "locked"}
            },
            {
                key: value
                for key, value in base_kwargs.items()
                if key not in {"preview", "stability", "locked", "version"}
            },
        ]
        for kwargs in variants:
            try:
                log_translation(**kwargs)
                return
            except TypeError:
                continue

    def _adaptive_partial_translation_interval_ms(self, base_interval_ms: int | None = None) -> int:
        if base_interval_ms is None:
            configured = int(getattr(self.config, "partial_translation_min_interval_ms", 0) or 0)
            base_interval_ms = configured or self.translation_policy.settings.min_partial_interval_ms
        return max(0, int(base_interval_ms * self._adaptive_interval_multiplier()))

    def _adaptive_partial_asr_interval_ms(self, base_interval_ms: int | None = None) -> int:
        if base_interval_ms is None:
            base_interval_ms = int(getattr(self.config, "partial_update_interval_ms", 1000) or 1000)
        return max(200, int(base_interval_ms * self._adaptive_interval_multiplier()))

    def _adaptive_interval_multiplier(self) -> float:
        if self._adaptive_strategy == ADAPTIVE_DEGRADED:
            return 2.5
        if self._adaptive_strategy == ADAPTIVE_RECOVERING:
            return 1.5
        return 1.0

    def _accept_adaptive_partial_asr_event(self, received_at: float = 0.0) -> bool:
        if not bool(getattr(self.config, "adaptive_realtime_enabled", True)):
            return True
        if self._adaptive_strategy == ADAPTIVE_NORMAL:
            return True
        now = float(received_at or time.monotonic())
        interval_seconds = self._adaptive_partial_asr_interval_ms() / 1000.0
        if self._last_provider_partial_asr_at and now - self._last_provider_partial_asr_at < interval_seconds:
            self._log_pipeline_metrics(
                PipelineMetrics(stage="partial_asr_skipped", message=self._adaptive_strategy)
            )
            return False
        self._last_provider_partial_asr_at = now
        return True

    def _observe_adaptive_metrics(self, metrics: PipelineMetrics) -> None:
        if not bool(getattr(self.config, "adaptive_realtime_enabled", True)):
            self._adaptive_strategy = ADAPTIVE_NORMAL
            self._adaptive_recovering_ticks = 0
            return
        if metrics.stage == "translation_partial_dropped":
            dropped = max(1, int(metrics.partial_dropped_count or 0))
            self._partial_translation_dropped_count += dropped
            self._recent_partial_drop_pressure = min(10, self._recent_partial_drop_pressure + dropped)
        elif metrics.stage in {"translation", "translation_partial", "translation_partial_skipped"}:
            self._recent_partial_drop_pressure = max(0, self._recent_partial_drop_pressure - 1)

        if metrics.translation_ms is not None:
            self._recent_translation_ms.append(max(0.0, float(metrics.translation_ms)))
        if metrics.asr_ms is not None:
            self._recent_asr_ms.append(max(0.0, float(metrics.asr_ms)))

        if self._has_adaptive_pressure(metrics):
            self._adaptive_strategy = ADAPTIVE_DEGRADED
            self._adaptive_recovering_ticks = 0
            return

        if self._adaptive_strategy == ADAPTIVE_DEGRADED:
            self._adaptive_strategy = ADAPTIVE_RECOVERING
            self._adaptive_recovering_ticks = 1
        elif self._adaptive_strategy == ADAPTIVE_RECOVERING:
            self._adaptive_recovering_ticks += 1
            if self._adaptive_recovering_ticks >= 2:
                self._adaptive_strategy = ADAPTIVE_NORMAL
                self._adaptive_recovering_ticks = 0

    def _has_adaptive_pressure(self, metrics: PipelineMetrics) -> bool:
        max_translation_queue = max(1, int(getattr(self.config, "max_translation_queue", 3) or 3))
        if metrics.translation_queue >= max_translation_queue:
            return True
        if self._recent_partial_drop_pressure > 0:
            return True
        if self._recent_translation_ms and self._average(self._recent_translation_ms) >= self._translation_slow_ms():
            return True
        if self._recent_asr_ms and self._average(self._recent_asr_ms) >= self._asr_slow_ms():
            return True
        return False

    def _translation_slow_ms(self) -> float:
        base = self.translation_policy.settings.min_partial_interval_ms * 2.0
        return max(1200.0, base)

    def _asr_slow_ms(self) -> float:
        base = int(getattr(self.config, "partial_update_interval_ms", 1000) or 1000)
        return max(1000.0, base * 1.5)

    @staticmethod
    def _average(values: Sequence[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    def _emit_provider_health(self, health: ProviderHealth) -> None:
        self._provider_health[health.name] = health
        log_provider_health = getattr(self.logger, "log_provider_health", None)
        if callable(log_provider_health):
            log_provider_health(health)
        self._log_pipeline_metrics(PipelineMetrics(stage="health"))

    def _log_pipeline_metrics(self, metrics: PipelineMetrics) -> None:
        metrics.audio_queue = self.audio_queue.qsize()
        metrics.transcription_queue = self.transcription_queue.qsize()
        metrics.translation_queue = self.translation_queue.qsize() if self.translation_queue else 0
        metrics.tts_queue = self.tts_queue.qsize() if self.tts_queue else 0
        self._observe_adaptive_metrics(metrics)
        metrics.realtime_strategy = self._adaptive_strategy
        metrics.partial_dropped_count = self._partial_translation_dropped_count
        metrics.partial_translation_interval_ms = self._adaptive_partial_translation_interval_ms()
        metrics.partial_asr_interval_ms = self._adaptive_partial_asr_interval_ms()
        with self._tts_lock:
            metrics.tts_spoken_count = self._tts_spoken_count
            metrics.tts_dropped_count = self._tts_dropped_count
            metrics.tts_failed_count = self._tts_failed_count
            metrics.tts_current_text = self._tts_current_item.text if self._tts_current_item else ""
        metrics.asr_status = self._provider_health.get("asr", ProviderHealth("asr", "waiting")).message
        metrics.translation_status = self._provider_health.get(
            "translation",
            ProviderHealth("translation", "waiting"),
        ).message
        metrics.mic_status = self._provider_health.get("mic", ProviderHealth("mic", "waiting")).message
        metrics.demo_status = self._provider_health.get("demo", ProviderHealth("demo", "disabled")).message
        metrics.tts_status = self._provider_health.get("tts", ProviderHealth("tts", "disabled")).message
        log_pipeline_metrics = getattr(self.logger, "log_pipeline_metrics", None)
        if callable(log_pipeline_metrics):
            log_pipeline_metrics(metrics)

    def _log_translation(self, segment: Segment, status: Optional[str] = None) -> None:
        log_translation = getattr(self.logger, "log_translation", None)
        display_status = status or segment.status
        logged = False
        if callable(log_translation):
            try:
                translation_kwargs = {
                    "segment_id": segment.segment_id,
                    "source_text": segment.source_text,
                    "translated_text": segment.translated_text,
                    "status": display_status,
                    "version": segment.version,
                    "stability": segment.stability,
                    "locked": segment.locked,
                }
                try:
                    log_translation(**translation_kwargs)
                except TypeError:
                    translation_kwargs.pop("stability", None)
                    translation_kwargs.pop("locked", None)
                    try:
                        log_translation(**translation_kwargs)
                    except TypeError:
                        translation_kwargs.pop("version", None)
                        log_translation(**translation_kwargs)
                logged = True
            except TypeError:
                log_translation(segment.translated_text)
                logged = True
        if not logged:
            self.logger.log_text(f"Translated: {segment.translated_text}")
        self._log_terminology_hits(segment, display_status)

    def _log_revision(self, segment: Segment) -> None:
        log_revision = getattr(self.logger, "log_revision", None)
        logged = False
        if callable(log_revision):
            try:
                latest_revision = segment.latest_revision()
                revision_kwargs = {}
                if latest_revision is not None:
                    revision_kwargs = {
                    "revision_type": latest_revision.revision_type,
                    "previous_source_text": latest_revision.previous_source_text,
                    "previous_translated_text": latest_revision.previous_translated_text,
                    "reason": latest_revision.reason,
                    "revised_at": latest_revision.created_at.isoformat(timespec="seconds"),
                }
                log_revision(
                    segment_id=segment.segment_id,
                    source_text=segment.source_text,
                    translated_text=segment.translated_text,
                    status=segment.status,
                    version=segment.version,
                    stability=segment.stability,
                    locked=segment.locked,
                    **revision_kwargs,
                )
                logged = True
            except TypeError:
                try:
                    log_revision(
                        segment_id=segment.segment_id,
                        source_text=segment.source_text,
                        translated_text=segment.translated_text,
                        status=segment.status,
                    )
                    logged = True
                except TypeError:
                    pass
        if not logged:
            self.logger.log_text(f"Revised: {segment.translated_text}")
        self._log_terminology_hits(segment, "revised")
        self._enqueue_stable_tts(segment, "revised")

    def _enqueue_stable_tts(self, segment: Segment, status: str) -> None:
        if self.tts_queue is None or not self.presentation.should_enqueue_tts(status, segment_started=False):
            return
        text = segment.translated_text.strip()
        if not text:
            return
        normalized_status = "revised" if status == "revised" else "final"
        item = TTSWorkItem(
            segment_id=segment.segment_id,
            text=text,
            status=normalized_status,
            revision_count=segment.revision_count,
        )
        if not self._accept_tts_work_item(item):
            return
        previous_latest = self._reserve_tts_work_item(item)
        if item.status == "revised" and item.segment_id:
            self._drain_tts_queue(segment_id=item.segment_id, count_dropped=True)
        try:
            self.tts_queue.put_nowait(item)
        except queue.Full:
            if not self._tts_compaction_enabled():
                self._forget_tts_work_item(item, previous_latest)
                self._emit_provider_health(
                    ProviderHealth(name="tts", status="backlog", message="语音播报队列已满，已跳过新增译文。")
                )
                self._increment_tts_dropped(1)
                self._log_pipeline_metrics(PipelineMetrics(stage="tts_dropped"))
                return
            self._drop_oldest_tts_task()
            try:
                self.tts_queue.put_nowait(item)
            except queue.Full:
                self._forget_tts_work_item(item, previous_latest)
                self._emit_provider_health(
                    ProviderHealth(name="tts", status="backlog", message="语音播报队列已满，已跳过过旧译文。")
                )
                self._increment_tts_dropped(1)
                self._log_pipeline_metrics(PipelineMetrics(stage="tts_dropped"))
                return
        self._emit_provider_health(ProviderHealth(name="tts", status="queued", message="稳定译文已加入语音播报队列。"))
        self._log_pipeline_metrics(PipelineMetrics(stage="tts_queued"))

    def _accept_tts_work_item(self, item: TTSWorkItem) -> bool:
        segment_started = item.segment_id in self._tts_started_segments
        if not self.presentation.should_enqueue_tts(item.status, segment_started=segment_started):
            if item.status == "revised":
                self._log_pipeline_metrics(PipelineMetrics(stage="tts_revision_skipped"))
            return False
        key = self._tts_key(item)
        with self._tts_lock:
            if key in self._tts_history:
                self._log_pipeline_metrics(PipelineMetrics(stage="tts_deduped"))
                return False
            return True

    def _tts_key(self, item: TTSWorkItem) -> tuple[str, str]:
        return item.segment_id.strip(), item.text.strip()

    def _reserve_tts_work_item(self, item: TTSWorkItem) -> tuple[str, float] | None:
        key = self._tts_key(item)
        with self._tts_lock:
            previous_latest = self._tts_latest_by_segment.get(item.segment_id) if item.segment_id else None
            self._tts_history.add(key)
            if item.segment_id:
                self._tts_latest_by_segment[item.segment_id] = (key[1], item.created_at)
            return previous_latest

    def _forget_tts_work_item(self, item: TTSWorkItem, previous_latest: tuple[str, float] | None = None) -> None:
        key = self._tts_key(item)
        with self._tts_lock:
            self._tts_history.discard(key)
            if self._tts_latest_by_segment.get(item.segment_id) == (key[1], item.created_at):
                if previous_latest is None:
                    self._tts_latest_by_segment.pop(item.segment_id, None)
                else:
                    self._tts_latest_by_segment[item.segment_id] = previous_latest

    def _is_superseded_tts_work_item(self, item: TTSWorkItem) -> bool:
        if not item.segment_id:
            return False
        key = self._tts_key(item)
        with self._tts_lock:
            return self._tts_latest_by_segment.get(item.segment_id) != (key[1], item.created_at)

    def _tts_compaction_enabled(self) -> bool:
        return bool(getattr(self.config, "tts_compaction_enabled", True))

    def _drop_oldest_tts_task(self) -> None:
        if self.tts_queue is None:
            return
        try:
            dropped = self.tts_queue.get_nowait()
            self.tts_queue.task_done()
        except queue.Empty:
            return
        if dropped is not None:
            self._increment_tts_dropped(1)
            self._log_queue_status("语音播报队列积压，已丢弃一条过旧译文。")
            self._log_pipeline_metrics(PipelineMetrics(stage="tts_dropped"))

    def _drain_tts_queue(self, *, segment_id: str | None = None, count_dropped: bool = False) -> int:
        if self.tts_queue is None:
            return 0
        kept: list[Optional[TTSWorkItem]] = []
        dropped = 0
        while True:
            try:
                item = self.tts_queue.get_nowait()
            except queue.Empty:
                break
            should_drop = item is not None and (segment_id is None or item.segment_id == segment_id)
            if should_drop:
                dropped += 1
            else:
                kept.append(item)
            try:
                self.tts_queue.task_done()
            except ValueError:
                pass
        for item in kept:
            self.tts_queue.put_nowait(item)
        if count_dropped and dropped:
            self._increment_tts_dropped(dropped)
            self._log_pipeline_metrics(PipelineMetrics(stage="tts_dropped"))
        return dropped

    def _increment_tts_dropped(self, count: int = 1) -> None:
        with self._tts_lock:
            self._tts_dropped_count += max(0, int(count))

    def _tts_delay_buffer_ms(self) -> int:
        return max(0, int(getattr(self.config, "tts_delay_buffer_ms", 0) or 0))

    def _wait_for_tts_delay_buffer(self, item: TTSWorkItem) -> bool:
        delay_ms = self._tts_delay_buffer_ms()
        if delay_ms <= 0:
            return True
        deadline = item.created_at + (delay_ms / 1000.0)
        if time.monotonic() < deadline:
            self._emit_provider_health(
                ProviderHealth(name="tts", status="buffering", message="正在等待译文稳定缓冲。")
            )
            self._log_pipeline_metrics(PipelineMetrics(stage="tts_buffering"))
        while True:
            if self._stopping.is_set() or self._paused.is_set():
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            self._stopping.wait(min(0.05, remaining))

    def _adapt_tts_speed_for_backlog(self) -> float | None:
        if not bool(getattr(self.config, "tts_adaptive_speed_enabled", False)):
            return None
        if self.tts_queue is None or self.tts_engine is None or not hasattr(self.tts_engine, "speed"):
            return None
        backlog = self.tts_queue.qsize()
        if backlog <= 0:
            return None
        try:
            original_speed = float(getattr(self.tts_engine, "speed"))
        except (TypeError, ValueError):
            return None
        adjusted_speed = min(1.5, max(original_speed, original_speed + min(0.4, backlog * 0.1)))
        if adjusted_speed <= original_speed:
            return None
        setattr(self.tts_engine, "speed", adjusted_speed)
        self._log_pipeline_metrics(PipelineMetrics(stage="tts_speed_adapted"))
        return original_speed

    def _signal_tts_shutdown(self) -> None:
        if self.tts_queue is None:
            return
        while True:
            try:
                self.tts_queue.put_nowait(None)
                return
            except queue.Full:
                self._drop_oldest_tts_task()

    def _log_terminology_hits(self, segment: Segment, status: str) -> None:
        if status == "partial" or self.terminology.is_empty():
            return
        hits = []
        for hit in detect_terminology_hits(segment.source_text, segment.translated_text, self.terminology):
            key = (segment.segment_id, hit.term.casefold())
            if key in self._seen_terminology_hits:
                continue
            self._seen_terminology_hits.add(key)
            hits.append(
                {
                    "term": hit.term,
                    "translation": hit.translation,
                    "matched_text": hit.matched_text,
                    "location": hit.location,
                }
            )
        if not hits:
            return
        log_terminology_hits = getattr(self.logger, "log_terminology_hits", None)
        if callable(log_terminology_hits):
            log_terminology_hits(
                segment_id=segment.segment_id,
                source_text=segment.source_text,
                translated_text=segment.translated_text,
                status=status,
                hits=hits,
            )

    def _correct_recent_revisions(self) -> None:
        if self.revision_coordinator is None:
            self.segment_store.finalize_older_than_recent(self.config.correction_window)
            return
        result = self.revision_coordinator.correct_recent(
            self.segment_store,
            target_language=self.config.translation_language,
            previous_chunks=self.previous_chunks,
            topic=self.config.topic,
            source_language=getattr(self.config, "input_language", "en"),
            on_source_revision=self._retranslate_source_revision,
            after_source_revisions=self._sync_previous_chunks,
        )
        self._handle_revision_decisions(result.decisions)
        if result.changed_segments:
            self._sync_previous_chunks()

    def _correct_recent_segments(self) -> None:
        if self.revision_coordinator is None:
            self.segment_store.finalize_older_than_recent(self.config.correction_window)
            return
        decision = self.revision_coordinator._correct_translations(
            self.segment_store,
            target_language=self.config.translation_language,
            previous_chunks=self.previous_chunks,
            topic=self.config.topic,
            source_language=getattr(self.config, "input_language", "en"),
        )
        self._handle_revision_decisions((decision,))
        if decision.changed_segments:
            self._sync_previous_chunks()

    def _correct_recent_sources(self) -> None:
        if self.revision_coordinator is None or self.translator is None:
            return
        decision = self.revision_coordinator._correct_sources(
            self.segment_store,
            previous_chunks=self.previous_chunks,
            topic=self.config.topic,
            source_language=getattr(self.config, "input_language", "en"),
            on_source_revision=self._retranslate_source_revision,
        )
        self._handle_revision_decisions((decision,))
        if decision.changed_segments:
            self._sync_previous_chunks()

    def _retranslate_source_revision(self, segment: Segment) -> None:
        if self._stopping.is_set() or self._paused.is_set():
            return
        translated_text = self._translate_text(
            sentence=segment.source_text,
            target_language=self.config.translation_language,
            previous_chunks=self.previous_chunks,
            topic=self.config.topic,
            source_language=getattr(self.config, "input_language", "en"),
            translation_status=STATUS_FINAL,
        ).strip()
        self.segment_store.update_latest_revision_translation(
            segment.segment_id,
            translated_text,
        )

    def _handle_revision_decisions(self, decisions: Sequence[RevisionDecision]) -> None:
        for decision in decisions:
            if decision.error_message:
                self._log_revision_decision_error(decision)
            for segment in decision.changed_segments:
                self._log_revision(segment)

    def _log_revision_decision_error(self, decision: RevisionDecision) -> None:
        if decision.revision_type == REVISION_SOURCE:
            self.logger.log_panel(
                f"识别纠错跳过：{friendly_error_message(decision.error_message)}",
                "ASR",
                "yellow",
            )
            return
        if decision.revision_type == REVISION_TRANSLATION:
            self.logger.log_panel(
                f"修正跳过：{friendly_error_message(decision.error_message)}",
                "CORRECTION",
                "yellow",
            )
            return
        self.logger.log_panel(
            f"修正跳过：{friendly_error_message(decision.error_message)}",
            "CORRECTION",
            "yellow",
        )

    def _sync_previous_chunks(self) -> None:
        self.previous_chunks.clear()
        for segment in self.segment_store.entries()[-self.config.chunk_history :]:
            if segment.translated_text and segment.status != "partial":
                self.previous_chunks.append(segment.translated_text)

    @staticmethod
    def _segment_metadata(item: TranscriptItem) -> dict[str, object]:
        return {
            "start_ms": item.start_ms,
            "end_ms": item.end_ms,
            "provider": item.provider,
            "confidence": item.confidence,
        }

    def _tts_worker(self) -> None:
        assert self.tts_queue is not None
        assert self.tts_engine is not None
        while True:
            item = self.tts_queue.get()
            if item is None:
                self.tts_queue.task_done()
                break
            if self._stopping.is_set() or self._paused.is_set():
                self.tts_queue.task_done()
                continue
            tts_started_at: float | None = None
            original_tts_speed: float | None = None
            try:
                if not self._wait_for_tts_delay_buffer(item):
                    continue
                if self._is_superseded_tts_work_item(item):
                    self._increment_tts_dropped(1)
                    self._emit_provider_health(
                        ProviderHealth(name="tts", status="queued", message="已跳过被修正版替换的旧译文。")
                    )
                    self._log_pipeline_metrics(PipelineMetrics(stage="tts_superseded"))
                    continue
                with self._tts_lock:
                    self._tts_current_item = item
                    self._tts_stop_requested.clear()
                    if item.segment_id:
                        self._tts_started_segments.add(item.segment_id)
                self._emit_provider_health(ProviderHealth(name="tts", status="running", message="正在播报稳定译文。"))
                self._log_pipeline_metrics(PipelineMetrics(stage="tts_running"))
                original_tts_speed = self._adapt_tts_speed_for_backlog()
                tts_started_at = time.monotonic()
                self.tts_engine.speak(item.text, self.config.output_device_index)
                tts_ms = (time.monotonic() - tts_started_at) * 1000.0
                if self._tts_stop_requested.is_set():
                    with self._tts_lock:
                        self._tts_current_item = None
                    self._emit_provider_health(ProviderHealth(name="tts", status="ready", message="当前播报已停止。"))
                    self._log_pipeline_metrics(PipelineMetrics(stage="tts_stopped", tts_ms=tts_ms))
                else:
                    with self._tts_lock:
                        self._tts_spoken_count += 1
                        self._tts_current_item = None
                    self._emit_provider_health(
                        ProviderHealth(name="tts", status="ready", message="语音播报完成，等待下一条稳定译文。")
                    )
                    self._log_pipeline_metrics(PipelineMetrics(stage="tts_spoken", tts_ms=tts_ms))
            except Exception as error:  # pragma: no cover - runtime safety
                tts_ms = None
                if tts_started_at is not None:
                    tts_ms = (time.monotonic() - tts_started_at) * 1000.0
                with self._tts_lock:
                    self._tts_failed_count += 1
                    self._tts_current_item = None
                message = friendly_error_message(error, context="语音播报")
                self._emit_provider_health(
                    ProviderHealth(name="tts", status="error", message=message, last_error=str(error))
                )
                self.logger.log_panel(message, "TTS", "yellow")
                self._log_pipeline_metrics(PipelineMetrics(stage="tts_failed", tts_ms=tts_ms))
            finally:
                if original_tts_speed is not None and self.tts_engine is not None:
                    setattr(self.tts_engine, "speed", original_tts_speed)
                with self._tts_lock:
                    self._tts_current_item = None
                    self._tts_stop_requested.clear()
                self.tts_queue.task_done()
