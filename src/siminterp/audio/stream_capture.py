from __future__ import annotations

import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Callable, Optional

from ..config import AppConfig
from ..logging_utils import RichLogger
from .devices import classify_input_source
from .metrics import AudioMetrics, build_audio_metrics, pcm16_rms, rms_to_dbfs
from .vad import AudioSegment, VADSegmenter, VoiceActivityDetector


class VADStreamCapture:
    def __init__(
        self,
        config: AppConfig,
        logger: RichLogger,
        on_segment: Callable[[Path], None],
        on_frame: Optional[Callable[[bytes], None]] = None,
        is_active: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.config = config
        self.logger = logger
        self.on_segment = on_segment
        self.on_frame = on_frame
        self.is_active = is_active or (lambda: True)
        self.sample_rate = 16000
        self.sample_width = 2
        self.channels = 1
        self.frame_duration_ms = 30
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._segmenter: Optional[VADSegmenter] = None
        self._last_metrics_at = 0.0
        self._noise_dbfs: Optional[float] = None
        self._device_name = ""
        self._source_type = "unknown"

    def start(self) -> None:
        self._stop_event.clear()
        self._last_metrics_at = 0.0
        self._noise_dbfs = None
        self._device_name = ""
        self._source_type = "unknown"
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=timeout)
            self._thread = None

    def reset(self) -> None:
        if self._segmenter is not None:
            self._segmenter.reset()

    def _run(self) -> None:
        try:
            import pyaudio
        except ImportError as error:  # pragma: no cover - runtime environment
            self.logger.log_exception(error)
            return

        audio = pyaudio.PyAudio()
        stream = None
        try:
            self._load_device_info(audio)
            frame_samples = int(self.sample_rate * self.frame_duration_ms / 1000)
            detector = VoiceActivityDetector(
                engine=self.config.vad_engine,
                aggressiveness=self.config.vad_aggressiveness,
                sample_rate=self.sample_rate,
                sample_width=self.sample_width,
            )
            self._segmenter = VADSegmenter(
                detector=detector,
                frame_duration_ms=self.frame_duration_ms,
                pre_roll_ms=self.config.vad_pre_roll_ms,
                end_silence_ms=self.config.vad_end_silence_ms,
                min_segment_ms=int(self.config.min_segment_seconds * 1000),
                max_segment_ms=int(self.config.max_segment_seconds * 1000),
            )
            if detector.fallback_reason:
                self.logger.log_panel(detector.fallback_reason, "VAD", "yellow")

            stream = audio.open(
                format=pyaudio.paInt16,
                channels=self.channels,
                rate=self.sample_rate,
                input=True,
                input_device_index=self.config.input_device_index,
                frames_per_buffer=frame_samples,
            )
            self.logger.log_panel(
                f"VAD capture started ({detector.engine}, {self.sample_rate} Hz).",
                "ACTION",
                "green1",
            )

            while not self._stop_event.is_set():
                frame = stream.read(frame_samples, exception_on_overflow=False)
                if not self.is_active():
                    self.reset()
                    continue
                if self.on_frame is not None:
                    try:
                        self.on_frame(frame)
                    except Exception as error:  # pragma: no cover - runtime safety
                        self.logger.log_exception(error)
                is_speech = detector.is_speech(frame)
                if not is_speech:
                    self._update_noise_floor(frame)
                for segment in self._segmenter.process_frame(frame, speech=is_speech):
                    self._handle_segment(segment)
                self._log_audio_metrics(
                    build_audio_metrics(
                        frame,
                        is_speech=is_speech,
                        segment_ms=self._segmenter.current_segment_ms,
                        frame_ms=self.frame_duration_ms,
                        noise_dbfs=self._noise_dbfs,
                        sample_rate=self.sample_rate,
                        channels=self.channels,
                        device_name=self._device_name,
                        source_type=self._source_type,
                    )
                )
        except Exception as error:  # pragma: no cover - runtime safety
            self.logger.log_exception(error)
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            audio.terminate()
            self.logger.log_panel("VAD capture stopped.", "ACTION", "magenta3")

    def _load_device_info(self, audio) -> None:
        try:
            if self.config.input_device_index is None:
                info = audio.get_default_input_device_info()
            else:
                info = audio.get_device_info_by_index(self.config.input_device_index)
        except Exception:
            self._device_name = "默认输入设备"
            self._source_type = "unknown"
            return
        self._device_name = str(info.get("name", "默认输入设备"))
        self._source_type = classify_input_source(self._device_name)

    def _update_noise_floor(self, frame: bytes) -> None:
        current_dbfs = rms_to_dbfs(pcm16_rms(frame))
        if current_dbfs <= -90:
            return
        if self._noise_dbfs is None:
            self._noise_dbfs = current_dbfs
        else:
            self._noise_dbfs = self._noise_dbfs * 0.85 + current_dbfs * 0.15

    def _log_audio_metrics(self, metrics: AudioMetrics) -> None:
        now = time.monotonic()
        if now - self._last_metrics_at < 0.2:
            return
        self._last_metrics_at = now
        log_audio_metrics = getattr(self.logger, "log_audio_metrics", None)
        if callable(log_audio_metrics):
            log_audio_metrics(metrics)

    def _handle_segment(self, segment: AudioSegment) -> None:
        path = self._write_wav(segment.data)
        try:
            self.on_segment(path)
        except Exception as error:  # pragma: no cover - runtime safety
            path.unlink(missing_ok=True)
            self.logger.log_exception(error)

    def _write_wav(self, pcm_data: bytes) -> Path:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as buffer:
            path = Path(buffer.name)
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(self.channels)
            handle.setsampwidth(self.sample_width)
            handle.setframerate(self.sample_rate)
            handle.writeframes(pcm_data)
        return path
