"""Explications sourcées d'une recommandation.

Tout ce qui est affiché vient de données réelles :
- **passages** : extraits exacts de l'avis (positions vérifiées contre le texte
  courant), avec la référence de l'entreprise (marché remporté) dont ils sont
  le plus proches. Un passage n'est cité que s'il est sémantiquement proche
  (seuil) **et** partage au moins un terme discriminant avec les références :
  mesuré sur nos données, la similarité e5-small seule ne sépare pas les avis
  informatiques des autres (médianes 0,887 contre 0,885) ;
- **termes communs** : mots présents à la fois dans l'avis et dans les
  références, avec leur position dans l'avis ;
- **compétences reconnues** : descripteurs BOAMP / codes CPV partagés avec les
  marchés remportés, avec leur justification ;
- **à vérifier** : ce que le système n'a pas pu établir. Aucune phrase générée.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from ai.matching.text import STOPWORDS, stem, strip_accents, tokenize

# Similarité cosinus minimale (e5-small, passage <-> référence) pour citer un passage.
PASSAGE_THRESHOLD = 0.86
MAX_PASSAGES = 3
MAX_TERMS = 8

_WORD = re.compile(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9'-]{2,}")


@dataclass(frozen=True)
class ChunkRow:
    field: str
    char_start: int
    char_end: int
    text: str
    embedding: np.ndarray


@dataclass(frozen=True)
class ReferenceRow:
    id: str
    title: str
    buyer_name: str | None
    awarded_on: str | None
    source_url: str | None
    descriptors: list[str]
    cpv_codes: list[str]
    embedding: np.ndarray
    # reference (marché remporté) | declared_reference | service | declared_profile
    kind: str = "reference"


def verified_passages(
    chunks: Sequence[ChunkRow],
    references: Sequence[ReferenceRow],
    sources: dict[str, str | None],
    threshold: float = PASSAGE_THRESHOLD,
    required_stems: set[str] | None = None,
) -> list[dict[str, Any]]:
    if not chunks or not references:
        return []
    chunk_matrix = np.vstack([c.embedding for c in chunks])
    ref_matrix = np.vstack([r.embedding for r in references])
    sims = chunk_matrix @ ref_matrix.T
    best_ref = sims.argmax(axis=1)
    best_sim = sims.max(axis=1)
    out = []
    for index in np.argsort(-best_sim):
        if best_sim[index] < threshold or len(out) >= MAX_PASSAGES:
            break
        chunk = chunks[index]
        if required_stems is not None and not set(tokenize(chunk.text)) & required_stems:
            continue
        source = sources.get(chunk.field) or ""
        # Vérification de citation : le passage doit être exactement dans le texte courant
        if source[chunk.char_start : chunk.char_end] != chunk.text:
            continue
        ref = references[best_ref[index]]
        out.append(
            {
                "text": chunk.text,
                "field": chunk.field,
                "char_start": chunk.char_start,
                "char_end": chunk.char_end,
                "similarity": round(float(best_sim[index]), 4),
                "reference": {
                    "id": ref.id,
                    "title": ref.title,
                    "buyer_name": ref.buyer_name,
                    "awarded_on": ref.awarded_on,
                    "source_url": ref.source_url,
                    "kind": ref.kind,
                },
            }
        )
    return out


def common_terms(
    tender_text: str, reference_stems: set[str], idf: dict[str, float]
) -> list[dict[str, Any]]:
    """Mots de l'avis dont la racine apparaît dans les références, triés par rareté (idf)."""
    found: dict[str, dict[str, Any]] = {}
    for match in _WORD.finditer(tender_text):
        word = match.group(0)
        normalized = strip_accents(word.lower())
        if normalized in STOPWORDS or len(normalized) < 3:
            continue
        root = stem(normalized)
        if root in reference_stems and root not in found:
            found[root] = {
                "term": word,
                "char_start": match.start(),
                "char_end": match.end(),
                "weight": round(idf.get(root, 0.0), 3),
            }
    return sorted(found.values(), key=lambda t: -t["weight"])[:MAX_TERMS]


def shared_skills(
    tender_descriptors: Sequence[str],
    tender_cpv: Sequence[str],
    skills: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    tender_labels = set(tender_descriptors) | set(tender_cpv)
    return [
        {"label": s["label"], "kind": s["kind"], "source": s["source"]}
        for s in skills
        if s["label"] in tender_labels
    ]


EXTRACTED = "Extrait de l'avis"


def _criteria_line(criteria: list[dict[str, Any]]) -> str:
    parts = []
    for c in criteria:
        weight = c.get("weight")
        unit = " %" if c.get("unit") == "%" else " pts" if c.get("unit") == "points" else ""
        parts.append(f"{c['label']} {weight:g}{unit}" if weight is not None else c["label"])
    return " · ".join(parts)


def to_verify(
    deadline_known: bool,
    amount_known: bool,
    departments_known: bool,
    terms: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Points à vérifier avant de candidater. Ce que l'avis dit (critères, pièces,
    marché réservé, visite) est repris tel quel ; le règlement de consultation reste
    la référence, l'interface le rappelle."""
    terms = terms or {}
    items: list[dict[str, str]] = []
    criteria = terms.get("award_criteria") or []
    if criteria:
        detail = _criteria_line(criteria)
        if terms.get("criteria_vary_by_lot"):
            detail += " (premier lot ; les critères varient selon les lots)"
        items.append({"topic": "Critères d'attribution", "status": EXTRACTED, "detail": detail})
    elif terms.get("award_basis"):
        items.append(
            {
                "topic": "Critères d'attribution",
                "status": EXTRACTED,
                "detail": terms["award_basis"][:300],
            }
        )
    else:
        items.append(
            {
                "topic": "Critères d'attribution",
                "status": "À vérifier",
                "detail": "Non précisés dans l'avis : consulter le règlement de consultation.",
            }
        )
    documents = terms.get("documents") or []
    if documents:
        items.append(
            {
                "topic": "Pièces citées dans l'avis",
                "status": EXTRACTED,
                "detail": ", ".join(documents)
                + " — liste complète dans le règlement de consultation.",
            }
        )
    else:
        items.append(
            {
                "topic": "Critères d'éligibilité et pièces exigées",
                "status": "À vérifier",
                "detail": "Non détaillés dans l'avis : consulter le règlement de consultation.",
            }
        )
    if terms.get("reserved"):
        items.append(
            {
                "topic": "Marché réservé",
                "status": "À vérifier",
                "detail": "Réservé à certains opérateurs (structures d'insertion, "
                "entreprises adaptées…) : vérifier votre éligibilité.",
            }
        )
    if terms.get("site_visit") == "mandatory":
        items.append(
            {
                "topic": "Visite obligatoire",
                "status": "À vérifier",
                "detail": "Une visite des lieux est exigée avant de remettre une offre.",
            }
        )
    if not deadline_known:
        items.append({"topic": "Date limite de réponse", "status": "Non renseigné", "detail": ""})
    if not amount_known:
        items.append({"topic": "Montant estimé", "status": "Non renseigné", "detail": ""})
    if not departments_known:
        items.append({"topic": "Lieu d'exécution", "status": "Non renseigné", "detail": ""})
    return items
