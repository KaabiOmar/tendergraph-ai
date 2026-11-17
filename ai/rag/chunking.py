"""Découpage du texte d'un avis en passages citables.

Chaque passage garde son champ d'origine et ses positions exactes
(`text[char_start:char_end] == passage`) : une explication ne cite jamais
autre chose qu'un extrait réel de l'avis. Aucun texte n'est perdu.

- coupures fortes (jamais fusionnées) : retour à la ligne, début de lot ;
- coupures faibles : fin de phrase, puce ; les phrases d'un même bloc sont
  regroupées jusqu'à MAX_CHARS ;
- une phrase plus longue que MAX_CHARS est coupée aux espaces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS = 400

_HARD = re.compile(r"\n+|\s+(?=LOT\s*\d)", re.IGNORECASE)
_SOFT = re.compile(r"(?<=[.;:!?])\s+|\s+(?=-\s)")


@dataclass(frozen=True)
class Passage:
    field: str
    char_start: int
    char_end: int
    text: str


def _spans(pattern: re.Pattern[str], text: str, start: int, end: int) -> list[tuple[int, int]]:
    spans, cursor = [], start
    for match in pattern.finditer(text, start, end):
        spans.append((cursor, match.start()))
        cursor = match.end()
    spans.append((cursor, end))
    return [(s, e) for s, e in spans if text[s:e].strip()]


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _cut_long(text: str, start: int, end: int) -> list[tuple[int, int]]:
    out = []
    while end - start > MAX_CHARS:
        cut = text.rfind(" ", start + 1, start + MAX_CHARS)
        cut = cut if cut > start else start + MAX_CHARS
        out.append((start, cut))
        start = cut
    out.append((start, end))
    return out


def split_field(field: str, text: str | None) -> list[Passage]:
    if not text:
        return []
    spans: list[tuple[int, int]] = []
    for block_start, block_end in _spans(_HARD, text, 0, len(text)):
        current: tuple[int, int] | None = None
        for sentence in _spans(_SOFT, text, block_start, block_end):
            for piece in _cut_long(text, *sentence):
                if current is not None and piece[1] - current[0] <= MAX_CHARS:
                    current = (current[0], piece[1])
                    continue
                if current is not None:
                    spans.append(current)
                current = piece
        if current is not None:
            spans.append(current)
    passages = []
    for start, end in spans:
        start, end = _trim(text, start, end)
        if end > start:
            passages.append(Passage(field, start, end, text[start:end]))
    return passages


def chunk_tender(title: str, description: str | None) -> list[Passage]:
    return split_field("title", title) + split_field("description", description)
