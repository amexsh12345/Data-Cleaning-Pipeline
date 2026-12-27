"""Interpretable text features; scores are screening aids, not quality ground truth."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import re
import unicodedata

PII = {
    "email": re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
    "phone": re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)"),
    "identity_number": re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)"),
}


@lru_cache(maxsize=1)
def _language_model():
    from langid.langid import LanguageIdentifier, model

    return LanguageIdentifier.from_modelstring(model, norm_probs=True)


def language(text: str, backend: str = "heuristic") -> tuple[str, float]:
    if not text.strip():
        return "und", 0.0
    if backend == "langid":
        lang, confidence = _language_model().classify(text)
        return lang, float(confidence)
    han = sum("\u4e00" <= c <= "\u9fff" for c in text)
    latin = sum(c.isascii() and c.isalpha() for c in text)
    total = sum(c.isalpha() for c in text)
    if total == 0:
        return "und", 0.0
    if han / total > 0.3:
        return "zh", han / total
    # This cheap fallback detects Latin script, not English or other Latin languages.
    return ("latin", latin / total) if latin / total > 0.8 else ("und", 0.0)


def features(text: str, backend: str = "heuristic") -> dict:
    n = max(len(text), 1)
    effective = sum(c.isalnum() for c in text) / n
    special = sum(not c.isalnum() and not c.isspace() for c in text) / n
    paragraphs = [p.strip() for p in text.splitlines() if p.strip()]
    counts = Counter(paragraphs)
    repeated = sum((count - 1) * len(p) for p, count in counts.items()) / n
    max_run = max((len(m.group()) for m in re.finditer(r"(.)\1*", text, re.DOTALL)), default=0)
    garbled = sum(c == "\ufffd" or unicodedata.category(c) == "Cs" for c in text) / n
    lang, confidence = language(text, backend)
    score = max(0.0, min(1.0, effective * (1 - repeated) * (1 - garbled)))
    return {
        "length": len(text),
        "effective_ratio": effective,
        "special_ratio": special,
        "repetition_ratio": repeated,
        "max_char_run": max_run,
        "garbled_ratio": garbled,
        "language": lang,
        "language_confidence": confidence,
        "score": score,
        "pii": [name for name, pattern in PII.items() if pattern.search(text)],
    }
