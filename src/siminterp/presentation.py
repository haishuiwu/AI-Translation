from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class PresentationMode(str, Enum):
    SUBTITLE_ONLY = "subtitle_only"
    VOICE_ONLY = "voice_only"
    SUBTITLE_VOICE = "subtitle_voice"


PRESENTATION_MODE_VALUES: tuple[str, ...] = tuple(mode.value for mode in PresentationMode)


@dataclass(frozen=True, slots=True)
class PresentationDecision:
    mode: PresentationMode
    show_subtitle: bool
    create_tts_worker: bool
    enqueue_tts: bool
    speak_revision: bool
    open_subtitle_window: bool


@dataclass(frozen=True, slots=True)
class PresentationCoordinator:
    mode: PresentationMode = PresentationMode.SUBTITLE_ONLY
    tts_speak_revisions: bool = False

    @classmethod
    def from_config(cls, config) -> "PresentationCoordinator":
        mode_value = getattr(config, "presentation_mode", None)
        if mode_value is None:
            mode = mode_from_flags(
                enable_subtitle=bool(getattr(config, "enable_subtitle", True)),
                enable_tts=bool(getattr(config, "enable_tts", False)),
            )
        else:
            mode = normalize_presentation_mode(mode_value)
        return cls(
            mode=mode,
            tts_speak_revisions=bool(getattr(config, "tts_speak_revisions", False)),
        )

    @classmethod
    def from_mode(
        cls,
        mode: str | PresentationMode | None,
        *,
        tts_speak_revisions: bool = False,
    ) -> "PresentationCoordinator":
        return cls(
            mode=normalize_presentation_mode(mode),
            tts_speak_revisions=bool(tts_speak_revisions),
        )

    def decision_for(self, status: str = "final", *, segment_started: bool = False) -> PresentationDecision:
        normalized_status = str(status or "final").strip().casefold()
        create_tts_worker = self.should_create_tts_worker()
        speak_revision = (
            create_tts_worker
            and normalized_status == "revised"
            and (not segment_started or self.tts_speak_revisions)
        )
        enqueue_tts = create_tts_worker and normalized_status != "partial"
        if normalized_status == "revised":
            enqueue_tts = speak_revision
        return PresentationDecision(
            mode=self.mode,
            show_subtitle=self.should_show_subtitle(),
            create_tts_worker=create_tts_worker,
            enqueue_tts=enqueue_tts,
            speak_revision=speak_revision,
            open_subtitle_window=self.should_open_subtitle_window(),
        )

    def should_show_subtitle(self) -> bool:
        return self.mode != PresentationMode.VOICE_ONLY

    def should_create_tts_worker(self) -> bool:
        return self.mode in {PresentationMode.VOICE_ONLY, PresentationMode.SUBTITLE_VOICE}

    def should_open_subtitle_window(self) -> bool:
        return self.should_show_subtitle()

    def should_enqueue_tts(self, status: str = "final", *, segment_started: bool = False) -> bool:
        return self.decision_for(status=status, segment_started=segment_started).enqueue_tts


def normalize_presentation_mode(
    value: str | PresentationMode | None,
    *,
    default: str | PresentationMode = PresentationMode.SUBTITLE_ONLY,
) -> PresentationMode:
    if isinstance(value, PresentationMode):
        return value
    default_mode = _coerce_mode(default, PresentationMode.SUBTITLE_ONLY)
    raw = str(value or "").strip()
    if not raw:
        return default_mode
    if "(" in raw and ")" in raw:
        raw = raw[raw.rfind("(") + 1 : raw.rfind(")")].strip()
    normalized = raw.replace("-", "_").replace(" ", "_").casefold()
    aliases = {
        "subtitle": PresentationMode.SUBTITLE_ONLY,
        "subtitles": PresentationMode.SUBTITLE_ONLY,
        "subtitle_only": PresentationMode.SUBTITLE_ONLY,
        "text": PresentationMode.SUBTITLE_ONLY,
        "仅字幕": PresentationMode.SUBTITLE_ONLY,
        "字幕": PresentationMode.SUBTITLE_ONLY,
        "voice": PresentationMode.VOICE_ONLY,
        "voice_only": PresentationMode.VOICE_ONLY,
        "audio": PresentationMode.VOICE_ONLY,
        "speech": PresentationMode.VOICE_ONLY,
        "仅语音": PresentationMode.VOICE_ONLY,
        "语音": PresentationMode.VOICE_ONLY,
        "subtitle_voice": PresentationMode.SUBTITLE_VOICE,
        "subtitles_voice": PresentationMode.SUBTITLE_VOICE,
        "subtitle_and_voice": PresentationMode.SUBTITLE_VOICE,
        "voice_subtitle": PresentationMode.SUBTITLE_VOICE,
        "字幕语音": PresentationMode.SUBTITLE_VOICE,
        "字幕+语音": PresentationMode.SUBTITLE_VOICE,
    }
    return aliases.get(normalized, default_mode)


def presentation_flags(mode: str | PresentationMode) -> tuple[bool, bool]:
    coordinator = PresentationCoordinator.from_mode(mode)
    return coordinator.should_show_subtitle(), coordinator.should_create_tts_worker()


def mode_from_flags(*, enable_subtitle: bool, enable_tts: bool) -> PresentationMode:
    if enable_tts and not enable_subtitle:
        return PresentationMode.VOICE_ONLY
    if enable_tts:
        return PresentationMode.SUBTITLE_VOICE
    return PresentationMode.SUBTITLE_ONLY


def _coerce_mode(value: str | PresentationMode, fallback: PresentationMode) -> PresentationMode:
    if isinstance(value, PresentationMode):
        return value
    try:
        return PresentationMode(str(value))
    except ValueError:
        return fallback
