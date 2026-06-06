from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class LanguageOption:
    code: str
    display_name: str
    prompt_name: str
    asr_code: str = ""


LANGUAGES: dict[str, LanguageOption] = {
    "auto": LanguageOption("auto", "自动识别", "the detected source language", ""),
    "en": LanguageOption("en", "英语", "English", "en"),
    "ja": LanguageOption("ja", "日语", "Japanese", "ja"),
    "ko": LanguageOption("ko", "韩语", "Korean", "ko"),
    "fr": LanguageOption("fr", "法语", "French", "fr"),
    "es": LanguageOption("es", "西班牙语", "Spanish", "es"),
    "de": LanguageOption("de", "德语", "German", "de"),
    "zh": LanguageOption("zh", "中文", "Chinese", "zh"),
}

INPUT_LANGUAGE_CODES: tuple[str, ...] = ("auto", "en", "ja", "ko", "fr", "es", "de")
TARGET_LANGUAGE_CODES: tuple[str, ...] = ("zh", "en", "ja", "ko", "fr", "es", "de")

_ALIASES: dict[str, str] = {
    "automatic": "auto",
    "auto detect": "auto",
    "autodetect": "auto",
    "detect": "auto",
    "自动": "auto",
    "自动识别": "auto",
    "english": "en",
    "英语": "en",
    "japanese": "ja",
    "日语": "ja",
    "korean": "ko",
    "韩语": "ko",
    "french": "fr",
    "法语": "fr",
    "spanish": "es",
    "西班牙语": "es",
    "german": "de",
    "德语": "de",
    "chinese": "zh",
    "中文": "zh",
    "zh-cn": "zh",
    "zh_cn": "zh",
}


def normalize_language_code(value: str | None, *, default: str = "en") -> str:
    raw = str(value or "").strip()
    if not raw:
        return default
    if "(" in raw and ")" in raw:
        raw = raw[raw.rfind("(") + 1 : raw.rfind(")")].strip()
    key = raw.casefold()
    if key in LANGUAGES:
        return key
    if key in _ALIASES:
        return _ALIASES[key]
    for code, option in LANGUAGES.items():
        if key == option.display_name.casefold() or key == option.prompt_name.casefold():
            return code
    return default


def language_label(code: str | None) -> str:
    option = LANGUAGES.get(normalize_language_code(code, default="auto"))
    return option.display_name if option is not None else str(code or "").strip()


def language_prompt_name(code: str | None) -> str:
    option = LANGUAGES.get(normalize_language_code(code, default="auto"))
    return option.prompt_name if option is not None else str(code or "").strip()


def language_selection_label(code: str | None) -> str:
    normalized = normalize_language_code(code, default="auto")
    option = LANGUAGES[normalized]
    return f"{option.display_name} ({option.code})"


def language_selection_labels(codes: Iterable[str]) -> list[str]:
    return [language_selection_label(code) for code in codes]


def asr_language_code(code: str | None) -> str:
    normalized = normalize_language_code(code, default="auto")
    return LANGUAGES[normalized].asr_code
