"""Tokenisation française simple, partagée par BM25 et la recherche de termes communs."""

from __future__ import annotations

import re
import unicodedata

# Mots grammaticaux et termes génériques des avis, sans valeur discriminante
_STOPWORDS_TEXT = """
les des une un du de la le et en au aux pour par sur dans avec sans sous
est sont ou que qui quoi dont leur leurs ces cet cette son ses sa
plus moins tout tous toute toutes non pas ne lot lots marche marches
accord cadre accords prestation prestations relatif relative relatifs relatives
objet consultation mise oeuvre ainsi entre etre fait faire afin dite
comme peut peuvent doit doivent sera seront ete avoir ceux celle celles
chaque notamment selon lequel laquelle lesquels lesquelles cela ceci
"""
STOPWORDS = frozenset(_STOPWORDS_TEXT.split())

_TOKEN = re.compile(r"[a-z0-9]{3,}")


def strip_accents(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def stem(token: str) -> str:
    """Racinisation légère (pluriels, féminins courants) : suffisante pour un BM25 de base."""
    for suffix in ("ements", "ement", "ations", "ation", "ites", "ite", "es", "s", "e"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def tokenize(text: str | None) -> list[str]:
    if not text:
        return []
    words = _TOKEN.findall(strip_accents(text.lower()))
    return [stem(w) for w in words if w not in STOPWORDS]
