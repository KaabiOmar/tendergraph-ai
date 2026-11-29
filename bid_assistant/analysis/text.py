"""Normalisation du texte français pour les règles d'analyse."""

from __future__ import annotations

import re
import unicodedata

_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "`": "'", "\u00b4": "'"})


def fold(text: str) -> str:
    """Minuscules, sans accents, apostrophes unifiées : pour comparer, jamais pour citer."""
    text = unicodedata.normalize("NFKD", text.translate(_APOSTROPHES))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


_SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+(?=[A-ZÀ-ÖØ-Ý0-9\u2022\-\u2013])|\n+")


def segments(text: str) -> list[tuple[int, int]]:
    """Positions (début, fin) des phrases ou lignes d'un bloc, dans le texte d'origine."""
    out, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        end = match.start()
        if text[start:end].strip():
            out.append((start, end))
        start = match.end()
    if text[start:].strip():
        out.append((start, len(text)))
    return out
