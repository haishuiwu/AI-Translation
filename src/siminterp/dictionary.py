from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterable, Mapping, Optional


def load_dictionary(path: Optional[Path]) -> Dict[str, str]:
    """Load domain specific terminology mappings from ``term=translation`` lines."""

    if path is None:
        return {}

    custom: Dict[str, str] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if "=" not in line:
                continue
            term, translation = line.split("=", 1)
            term = term.strip()
            translation = translation.strip()
            if term:
                custom[term] = translation
    return custom


def preprocess_text(text: str, mapping: Mapping[str, str]) -> str:
    """Replace occurrences of dictionary keys with the mapped translation."""

    if not mapping:
        return text

    processed = text
    for term, translation in mapping.items():
        processed = processed.replace(term, translation)
    return processed


def source_terms(mapping: Mapping[str, str], limit: int = 40) -> list[str]:
    """Return source-language terms suitable for ASR prompts."""

    terms: list[str] = []
    seen: set[str] = set()
    for term in mapping:
        normalized = " ".join(term.strip().split())
        if not normalized:
            continue
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        terms.append(normalized)
        if len(terms) >= limit:
            break
    return terms


def build_asr_initial_prompt(
    *,
    user_prompt: str = "",
    topic: str = "",
    terms: Iterable[str] = (),
    max_chars: int = 600,
) -> str:
    """Build a compact prompt that helps Whisper recognise domain terms."""

    max_chars = max(0, int(max_chars))
    if max_chars == 0:
        return ""

    parts: list[str] = []
    user_prompt = user_prompt.strip()
    topic = topic.strip()
    if user_prompt:
        parts.append(user_prompt)
    if topic:
        parts.append(f"Context: {topic}.")

    cleaned_terms = []
    seen: set[str] = set()
    for term in terms:
        normalized = " ".join(str(term).strip().split())
        if not normalized:
            continue
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned_terms.append(normalized)

    if cleaned_terms:
        parts.append("Expected terminology: " + ", ".join(cleaned_terms) + ".")

    prompt = " ".join(parts).strip()
    if len(prompt) <= max_chars:
        return prompt
    return prompt[:max_chars].rstrip(" ,.;")
