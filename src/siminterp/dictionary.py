from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Mapping, Optional


@dataclass(slots=True)
class TranslationTerminology:
    mappings: Dict[str, str] = field(default_factory=dict)
    preserve_terms: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.mappings and not self.preserve_terms


@dataclass(frozen=True, slots=True)
class TerminologyHit:
    term: str
    translation: str = ""
    matched_text: str = ""
    location: str = "source"


def load_dictionary(path: Optional[Path]) -> Dict[str, str]:
    """Load domain specific terminology mappings from ``term=translation`` lines."""

    return load_terminology(path).mappings


def load_terminology(path: Optional[Path]) -> TranslationTerminology:
    """Load translation mappings and preserve-only terms from a terminology file.

    Supported line formats:
    - ``source=target``: translate source term using target.
    - ``source=`` or ``source``: preserve the source term as written.
    - Lines starting with ``#`` are ignored.
    """

    if path is None:
        return TranslationTerminology()

    custom: Dict[str, str] = {}
    preserve_terms: list[str] = []
    seen_preserve: set[str] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                term = line.strip()
                if term and term.lower() not in seen_preserve:
                    preserve_terms.append(term)
                    seen_preserve.add(term.lower())
                continue
            term, translation = line.split("=", 1)
            term = term.strip()
            translation = translation.strip()
            if not term:
                continue
            if translation:
                custom[term] = translation
            elif term.lower() not in seen_preserve:
                preserve_terms.append(term)
                seen_preserve.add(term.lower())
    return TranslationTerminology(mappings=custom, preserve_terms=preserve_terms)


def append_terminology_entry(path: Path, term: str, translation: str = "") -> bool:
    """Append one terminology entry and return whether the file changed."""

    normalized_term = " ".join(str(term).strip().split())
    normalized_translation = " ".join(str(translation).strip().split())
    if not normalized_term:
        raise ValueError("Terminology term cannot be empty.")

    existing_terms: set[str] = set()
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                raw = line.strip()
                if not raw or raw.startswith("#"):
                    continue
                source = raw.split("=", 1)[0].strip() if "=" in raw else raw
                if source:
                    existing_terms.add(source.casefold())
    if normalized_term.casefold() in existing_terms:
        return False

    path.parent.mkdir(parents=True, exist_ok=True)
    line = f"{normalized_term}={normalized_translation}" if normalized_translation else normalized_term
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    return True


def detect_terminology_hits(
    source_text: str,
    translated_text: str,
    terminology: TranslationTerminology,
    *,
    limit: int = 20,
) -> list[TerminologyHit]:
    """Detect terminology occurrences without changing transcript or translation text."""

    if terminology.is_empty():
        return []

    hits: list[TerminologyHit] = []
    seen: set[str] = set()
    for term, translation in _terminology_pairs(terminology):
        key = term.casefold()
        if key in seen:
            continue
        source_match = _find_term_match(source_text, term)
        translated_match = _find_term_match(translated_text, term)
        translation_match = _find_term_match(translated_text, translation) if translation else None
        if source_match:
            hits.append(TerminologyHit(term=term, translation=translation, matched_text=source_match, location="source"))
        elif translated_match:
            hits.append(
                TerminologyHit(
                    term=term,
                    translation=translation,
                    matched_text=translated_match,
                    location="translation",
                )
            )
        elif translation_match:
            hits.append(
                TerminologyHit(
                    term=term,
                    translation=translation,
                    matched_text=translation_match,
                    location="translation",
                )
            )
        else:
            continue
        seen.add(key)
        if len(hits) >= limit:
            break
    return hits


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


def terminology_source_terms(terminology: TranslationTerminology, limit: int = 40) -> list[str]:
    terms = list(terminology.mappings)
    terms.extend(terminology.preserve_terms)
    return _dedupe_terms(terms, limit=limit)


def format_terminology_for_prompt(terminology: TranslationTerminology, limit: int = 40) -> str:
    """Format terminology rules for translation and correction prompts."""

    if terminology.is_empty():
        return "None"

    lines: list[str] = []
    used = 0
    seen: set[str] = set()
    for term, translation in terminology.mappings.items():
        normalized = " ".join(term.strip().split())
        translated = " ".join(str(translation).strip().split())
        if not normalized or not translated:
            continue
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"- {normalized} => {translated}")
        used += 1
        if used >= limit:
            break

    if used < limit:
        for term in terminology.preserve_terms:
            normalized = " ".join(str(term).strip().split())
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            lines.append(f"- Preserve: {normalized}")
            used += 1
            if used >= limit:
                break

    return "\n".join(lines) if lines else "None"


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

    cleaned_terms = _dedupe_terms(terms)

    if cleaned_terms:
        parts.append("Expected terminology: " + ", ".join(cleaned_terms) + ".")

    prompt = " ".join(parts).strip()
    if len(prompt) <= max_chars:
        return prompt
    return prompt[:max_chars].rstrip(" ,.;")


def _dedupe_terms(terms: Iterable[str], limit: int = 40) -> list[str]:
    cleaned_terms: list[str] = []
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
        if len(cleaned_terms) >= limit:
            break
    return cleaned_terms


def _terminology_pairs(terminology: TranslationTerminology) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for term, translation in terminology.mappings.items():
        normalized = " ".join(str(term).strip().split())
        translated = " ".join(str(translation).strip().split())
        if normalized:
            pairs.append((normalized, translated))
    for term in terminology.preserve_terms:
        normalized = " ".join(str(term).strip().split())
        if normalized:
            pairs.append((normalized, ""))
    return pairs


def _find_term_match(text: str, term: str) -> str | None:
    text = str(text or "")
    term = " ".join(str(term or "").strip().split())
    if not text or not term:
        return None
    if _is_ascii_wordish(term):
        pattern = r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])"
        match = re.search(pattern, text, flags=re.IGNORECASE)
        return match.group(0) if match else None
    index = text.casefold().find(term.casefold())
    if index < 0:
        return None
    return text[index : index + len(term)]


def _is_ascii_wordish(term: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_\-+. /#]*[A-Za-z0-9_]", term))
