from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    name: str
    status: str
    message: str = ""
    last_error: str = ""
    reconnect_attempts: int = 0
    updated_at: datetime = field(default_factory=datetime.now)

    @property
    def ok(self) -> bool:
        return self.status in {"ready", "healthy", "running", "connected", "fallback", "degraded"}


class ASRProviderError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        provider: str = "asr",
        code: str = "provider_error",
        recoverable: bool = True,
        user_message: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.code = code
        self.recoverable = recoverable
        self.user_message = user_message or friendly_error_message(message, context=provider)


def friendly_error_message(error: Exception | str, *, context: str = "") -> str:
    text = str(error).strip()
    lowered = text.lower()
    prefix = f"{context}：" if context else ""
    if not text:
        return f"{prefix}发生未知错误。"
    if any(token in lowered for token in ("api key", "apikey", "unauthorized", "401", "forbidden", "403", "key")):
        return f"{prefix}API Key 无效或未配置，请检查设置页中的密钥。"
    if any(token in lowered for token in ("timeout", "timed out", "ping", "connection", "network", "websocket", "dns")):
        return f"{prefix}网络连接异常，系统会尽量重试或降级。"
    if any(token in lowered for token in ("rate limit", "429", "too many requests")):
        return f"{prefix}接口请求过快或额度受限，请稍后再试。"
    if any(token in lowered for token in ("microphone", "input device", "pyaudio", "host error", "麦克风")):
        return f"{prefix}音频输入设备不可用，请检查麦克风或虚拟音频设备。"
    if any(token in lowered for token in ("model", "download", "faster-whisper", "cuda")):
        return f"{prefix}识别模型加载失败，请检查模型、网络或计算设备设置。"
    return f"{prefix}{text}"
