from __future__ import annotations

import asyncio
import base64
import json
import queue
import threading
import time
import uuid
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Callable, Optional, Protocol

from openai import OpenAI

from ..config import AppConfig
from ..events import ASRStreamEvent, STABILITY_STABILIZING, STABILITY_UNSTABLE, STATUS_FINAL, STATUS_PARTIAL
from ..languages import asr_language_code
from ..stability import ASRProviderError, ProviderHealth, friendly_error_message
from .engines import FasterWhisperTranscriber, Transcriber, WhisperCppTranscriber


ASREvent = ASRStreamEvent


@dataclass(frozen=True, slots=True)
class StreamingCallbacks:
    on_partial: Callable[[ASREvent], None]
    on_final: Callable[[ASREvent], None]
    on_error: Callable[[Exception], None]
    on_health: Optional[Callable[[ProviderHealth], None]] = None


class StreamingTranscriber(Protocol):
    def start_stream(self, callbacks: StreamingCallbacks) -> None:
        """Start a provider-managed streaming ASR session."""

    def push_audio(self, pcm_frame: bytes) -> None:
        """Push one PCM audio frame into the streaming ASR session."""

    def stop_stream(self) -> None:
        """Stop the streaming ASR session and release resources."""


class CloudOpenAITranscriber:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: Optional[str],
        model: str,
        initial_prompt: str = "",
        client: Optional[Any] = None,
    ) -> None:
        api_key = (api_key or "").strip()
        if not api_key:
            raise ValueError(
                "Cloud ASR provider requires CLOUD_ASR_API_KEY or --cloud-asr-api-key. "
                "It will not reuse OPENAI_API_KEY automatically."
            )
        self.client = client or OpenAI(api_key=api_key, base_url=base_url or None)
        self.model = model.strip() or "whisper-1"
        self.initial_prompt = initial_prompt.strip()

    def transcribe_file(self, audio_path: Path, language: str) -> str:
        with audio_path.open("rb") as handle:
            kwargs: dict[str, Any] = {"model": self.model, "file": handle}
            language_code = asr_language_code(language)
            if language_code:
                kwargs["language"] = language_code
            if self.initial_prompt:
                kwargs["prompt"] = self.initial_prompt
            response = self.client.audio.transcriptions.create(**kwargs)
        return _extract_transcription_text(response)


class FallbackTranscriber:
    def __init__(
        self,
        primary: Transcriber,
        fallback_factory: Callable[[Exception], Transcriber],
        *,
        provider_name: str,
    ) -> None:
        self.primary = primary
        self.fallback_factory = fallback_factory
        self.provider_name = provider_name
        self._fallback: Optional[Transcriber] = None
        self.last_fallback_error: Optional[Exception] = None

    def transcribe_file(self, audio_path: Path, language: str) -> str:
        if self._fallback is not None:
            return self._fallback.transcribe_file(audio_path, language)
        try:
            return self.primary.transcribe_file(audio_path, language)
        except Exception as error:
            self.last_fallback_error = error
            self._fallback = self.fallback_factory(error)
            return self._fallback.transcribe_file(audio_path, language)


class DashScopeRealtimeTranscriber:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        language: str = "en",
        sample_rate: int = 16000,
        silence_duration_ms: int = 900,
        max_reconnect_attempts: int = 3,
        reconnect_base_delay: float = 0.8,
    ) -> None:
        api_key = (api_key or "").strip()
        if not api_key:
            raise ValueError(
                "DashScope realtime ASR requires DASHSCOPE_ASR_API_KEY or --dashscope-asr-api-key."
            )
        self.api_key = api_key
        self.base_url = (base_url or "wss://dashscope.aliyuncs.com/api-ws/v1/realtime").strip()
        self.model = (model or "qwen3-asr-flash-realtime").strip()
        self.language = asr_language_code(language)
        self.sample_rate = int(sample_rate)
        self.silence_duration_ms = max(100, int(silence_duration_ms))
        self.max_reconnect_attempts = max(0, int(max_reconnect_attempts))
        self.reconnect_base_delay = max(0.2, float(reconnect_base_delay))
        self._callbacks: Optional[StreamingCallbacks] = None
        self._frames: "queue.Queue[bytes | None]" = queue.Queue(maxsize=200)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def transcribe_file(self, audio_path: Path, language: str) -> str:
        raise RuntimeError("dashscope_realtime is a streaming ASR provider and does not support file transcription.")

    def start_stream(self, callbacks: StreamingCallbacks) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._callbacks = callbacks
        self._stop_event.clear()
        self._frames = queue.Queue(maxsize=200)
        self._thread = threading.Thread(target=self._run_thread, daemon=True)
        self._thread.start()

    def push_audio(self, pcm_frame: bytes) -> None:
        if self._stop_event.is_set() or not pcm_frame:
            return
        try:
            self._frames.put_nowait(bytes(pcm_frame))
        except queue.Full:
            try:
                self._frames.get_nowait()
                self._frames.task_done()
            except queue.Empty:
                pass
            try:
                self._frames.put_nowait(bytes(pcm_frame))
            except queue.Full:
                pass

    def stop_stream(self) -> None:
        self._stop_event.set()
        try:
            self._frames.put_nowait(None)
        except queue.Full:
            pass
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _run_thread(self) -> None:
        try:
            asyncio.run(self._run_with_reconnect())
        except Exception as error:  # pragma: no cover - runtime network resilience
            self._emit_error(error)

    async def _run_with_reconnect(self) -> None:
        attempts = 0
        while not self._stop_event.is_set():
            try:
                self._emit_health("connecting", "正在连接 DashScope 实时 ASR。", attempts)
                await self._run_once()
                if not self._stop_event.is_set():
                    raise ASRProviderError(
                        "DashScope realtime ASR connection closed unexpectedly.",
                        provider="DashScope ASR",
                        code="stream_closed",
                        recoverable=True,
                    )
                return
            except Exception as error:
                if self._stop_event.is_set():
                    return
                attempts += 1
                if attempts > self.max_reconnect_attempts:
                    if isinstance(error, ASRProviderError):
                        final_error = error
                    else:
                        final_error = ASRProviderError(
                            str(error),
                            provider="DashScope ASR",
                            code="stream_error",
                            recoverable=True,
                        )
                    self._emit_health(
                        "error",
                        final_error.user_message,
                        attempts,
                        last_error=str(error),
                    )
                    self._emit_error(final_error)
                    return
                delay = min(8.0, self.reconnect_base_delay * attempts)
                self._emit_health(
                    "reconnecting",
                    f"DashScope 实时 ASR 断开，正在第 {attempts} 次重连。",
                    attempts,
                    last_error=str(error),
                )
                await asyncio.sleep(delay)

    async def _run_once(self) -> None:
        try:
            import websockets
        except ImportError as error:  # pragma: no cover - environment guard
            raise ASRProviderError(
                str(error),
                provider="DashScope ASR",
                code="missing_dependency",
                recoverable=False,
            ) from error

        uri = self._build_uri()
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "OpenAI-Beta": "realtime=v1",
        }

        try:
            async with websockets.connect(
                uri,
                additional_headers=headers,
                ping_interval=20,
                ping_timeout=20,
                max_size=8 * 1024 * 1024,
            ) as websocket:
                await self._send_session_update(websocket)
                self._emit_health("connected", "DashScope 实时 ASR 已连接。")
                receiver = asyncio.create_task(self._receive_events(websocket))
                sender = asyncio.create_task(self._send_audio(websocket))
                done, pending = await asyncio.wait(
                    {receiver, sender},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                for task in done:
                    error = task.exception()
                    if error:
                        raise error
        except TypeError:
            async with websockets.connect(
                uri,
                extra_headers=headers,
                ping_interval=20,
                ping_timeout=20,
                max_size=8 * 1024 * 1024,
            ) as websocket:
                await self._send_session_update(websocket)
                self._emit_health("connected", "DashScope 实时 ASR 已连接。")
                receiver = asyncio.create_task(self._receive_events(websocket))
                sender = asyncio.create_task(self._send_audio(websocket))
                done, pending = await asyncio.wait(
                    {receiver, sender},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                for task in done:
                    error = task.exception()
                    if error:
                        raise error

    def _build_uri(self) -> str:
        separator = "&" if "?" in self.base_url else "?"
        return f"{self.base_url}{separator}model={self.model}"

    async def _send_session_update(self, websocket: Any) -> None:
        transcription: dict[str, Any] = {}
        if self.language:
            transcription["language"] = self.language
        event = {
            "event_id": self._event_id(),
            "type": "session.update",
            "session": {
                "input_audio_format": "pcm",
                "sample_rate": self.sample_rate,
                "input_audio_transcription": transcription,
                "turn_detection": {
                    "type": "server_vad",
                    "silence_duration_ms": self.silence_duration_ms,
                },
            },
        }
        await websocket.send(json.dumps(event, ensure_ascii=False))

    async def _send_audio(self, websocket: Any) -> None:
        while not self._stop_event.is_set():
            try:
                frame = await asyncio.to_thread(self._frames.get, True, 0.1)
            except queue.Empty:
                continue
            try:
                if frame is None:
                    break
                event = {
                    "event_id": self._event_id(),
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(frame).decode("ascii"),
                }
                await websocket.send(json.dumps(event))
            finally:
                self._frames.task_done()
        try:
            await websocket.send(json.dumps({"event_id": self._event_id(), "type": "session.finish"}))
        except Exception:
            pass

    async def _receive_events(self, websocket: Any) -> None:
        started_at: dict[str, float] = {}
        async for message in websocket:
            if self._stop_event.is_set():
                break
            try:
                event = json.loads(message)
            except json.JSONDecodeError:
                continue
            event_type = str(event.get("type", ""))
            if event_type == "error":
                raise ASRProviderError(
                    str(event.get("error", event)),
                    provider="DashScope ASR",
                    code="provider_error",
                    recoverable=True,
                )
            item_id = str(event.get("item_id") or event.get("id") or event.get("event_id") or "").strip()
            if event_type.endswith("speech_started"):
                if item_id:
                    started_at[item_id] = time.monotonic()
                continue
            if "input_audio_transcription.delta" in event_type or "audio_transcription.delta" in event_type:
                text = self._partial_text(event)
                if text:
                    self._emit_transcript(
                        text=text,
                        status=STATUS_PARTIAL,
                        segment_id=item_id,
                        received_at=started_at.get(item_id, time.monotonic()),
                    )
                continue
            if "input_audio_transcription.completed" in event_type or "audio_transcription.completed" in event_type:
                text = str(event.get("transcript") or event.get("text") or "").strip()
                if text:
                    self._emit_transcript(
                        text=text,
                        status=STATUS_FINAL,
                        segment_id=item_id,
                        received_at=started_at.pop(item_id, time.monotonic()),
                    )

    def _partial_text(self, event: dict[str, Any]) -> str:
        text = str(event.get("text") or event.get("transcript") or "").strip()
        delta = str(event.get("delta") or "").strip()
        stash = str(event.get("stash") or "").strip()
        parts = [part for part in (text, delta, stash) if part]
        return " ".join(parts).strip()

    def _emit_transcript(self, *, text: str, status: str, segment_id: str, received_at: float) -> None:
        if self._callbacks is None:
            return
        received_at = received_at or time.monotonic()
        event = ASREvent(
            segment_id=segment_id or self._event_id("dashscope"),
            text=text.strip(),
            status=status,
            stability=STABILITY_STABILIZING if status == STATUS_FINAL else STABILITY_UNSTABLE,
            provider="dashscope_realtime",
            language=self.language,
            received_at=received_at,
            asr_ms=(time.monotonic() - received_at) * 1000.0,
        )
        if status == STATUS_PARTIAL:
            self._callbacks.on_partial(event)
        else:
            self._callbacks.on_final(event)

    def _emit_error(self, error: Exception) -> None:
        if self._callbacks is not None:
            self._callbacks.on_error(error)

    def _emit_health(
        self,
        status: str,
        message: str,
        reconnect_attempts: int = 0,
        *,
        last_error: str = "",
    ) -> None:
        if self._callbacks is None or self._callbacks.on_health is None:
            return
        self._callbacks.on_health(
            ProviderHealth(
                name="asr",
                status=status,
                message=message,
                last_error=last_error,
                reconnect_attempts=reconnect_attempts,
            )
        )

    def _event_id(self, prefix: str = "event") -> str:
        return f"{prefix}_{uuid.uuid4().hex}"


def create_transcriber_from_config(config: AppConfig) -> Transcriber:
    provider = getattr(config, "asr_provider", "local_faster_whisper")
    if provider == "cloud_openai":
        try:
            primary = CloudOpenAITranscriber(
                api_key=getattr(config, "cloud_asr_api_key", "") or "",
                base_url=getattr(config, "cloud_asr_base_url", None),
                model=getattr(config, "cloud_asr_model", "whisper-1"),
                initial_prompt=getattr(config, "whisper_initial_prompt", ""),
            )
        except Exception as error:
            if bool(getattr(config, "asr_fallback_enabled", False)):
                return _fallback_to_local_transcriber(config, error)
            raise
        if bool(getattr(config, "asr_fallback_enabled", False)):
            return FallbackTranscriber(
                primary,
                lambda error: _fallback_to_local_transcriber(config, error),
                provider_name="cloud_openai",
            )
        return primary
    if provider == "dashscope_realtime":
        try:
            return DashScopeRealtimeTranscriber(
                api_key=getattr(config, "dashscope_asr_api_key", None) or "",
                base_url=getattr(config, "dashscope_asr_base_url", "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"),
                model=getattr(config, "dashscope_asr_model", "qwen3-asr-flash-realtime"),
                language=getattr(config, "input_language", "en"),
                silence_duration_ms=getattr(config, "vad_end_silence_ms", 900),
                max_reconnect_attempts=getattr(config, "dashscope_reconnect_attempts", 3),
            )
        except Exception as error:
            if bool(getattr(config, "asr_fallback_enabled", False)):
                return _fallback_to_local_transcriber(config, error)
            raise

    if provider != "local_faster_whisper":
        raise ValueError(f"Unsupported ASR provider: {provider}")

    return _create_local_transcriber(config)


def _fallback_to_local_transcriber(config: AppConfig, error: Exception) -> Transcriber:
    try:
        config.asr_provider = "local_faster_whisper"
        config.audio_capture_mode = "vad"
        config.vad_enabled = True
        config.streaming_asr_enabled = True
    except Exception:
        pass
    transcriber = _create_local_transcriber(config)
    setattr(
        transcriber,
        "fallback_reason",
        friendly_error_message(error, context="ASR"),
    )
    return transcriber


def _create_local_transcriber(config: AppConfig) -> Transcriber:
    if config.transcriber == "whispercpp":
        return WhisperCppTranscriber(config.whisper_model, config.whisper_threads)
    return FasterWhisperTranscriber(
        config.whisper_model,
        config.whisper_threads,
        device=config.whisper_device,
        beam_size=config.whisper_beam_size,
        best_of=config.whisper_best_of,
        temperature=config.whisper_temperature,
        condition_on_previous_text=config.whisper_condition_on_previous_text,
        internal_vad=getattr(config, "whisper_internal_vad", True),
        initial_prompt=config.whisper_initial_prompt,
    )


def _extract_transcription_text(response: Any) -> str:
    text = getattr(response, "text", None)
    if isinstance(text, str):
        return text.strip()

    if isinstance(response, dict):
        text = response.get("text")
        if isinstance(text, str):
            return text.strip()

    if hasattr(response, "model_dump"):
        data = response.model_dump()
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            return data["text"].strip()

    return str(response).strip()
