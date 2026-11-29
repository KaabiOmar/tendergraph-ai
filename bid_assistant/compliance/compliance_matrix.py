"""Matrice de conformité (§9.6) : chaque exigence, son statut et ce qui le justifie.

Le statut proposé est calculé à partir de données vérifiables ; une décision de
l'utilisateur (exigence validée avec un statut choisi) l'emporte toujours.

- pièce administrative : document de la base documentaire de l'entreprise du
  bon type, non expiré -> « information disponible » ; expiré -> « à vérifier » ;
  absent -> « document manquant » ;
- pièce à rédiger ou à remplir (mémoire, formulaires, bordereaux) -> « à compléter »
  tant qu'elle n'est pas préparée (étape de génération) ;
- contrainte de présentation -> « à vérifier » (contrôlée avant l'export) ;
- critère de jugement -> « identifiée ».
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

# Pièce attendue -> type de document de la base documentaire (onboarding)
LIBRARY_KIND = {
    "kbis": "kbis",
    "attestation_fiscale": "attestation_fiscale",
    "attestation_sociale": "attestation_sociale",
    "assurance": "assurance",
    "certifications": "certification",
}
# Pièces à préparer dans le dossier (rédaction ou remplissage)
TO_PREPARE = {
    "dc1",
    "dc2",
    "dc4",
    "dume",
    "acte_engagement",
    "memoire_technique",
    "bpu",
    "dpgf",
    "dqe",
    "planning",
    "references",
    "chiffre_affaires",
    "effectifs",
    "pouvoir",
    "rib",
}

STATUS_LABELS = {
    "identified": "Identifiée",
    "information_available": "Information disponible",
    "to_complete": "À compléter",
    "missing_document": "Document manquant",
    "to_verify": "À vérifier",
    "prepared": "Préparée",
    "validated": "Validée",
}


@dataclass(frozen=True)
class LibraryDocument:
    kind: str
    title: str
    expires_on: date | None


@dataclass
class MatrixRow:
    status: str
    suggested_status: str
    evidence: str
    requirement: Any


def suggest(
    kind: str,
    expected_document: str | None,
    library: list[LibraryDocument],
    prepared: set[str],
    today: date | None = None,
) -> tuple[str, str]:
    """(statut proposé, justification lisible)."""
    today = today or date.today()
    if kind == "criterion":
        return "identified", "Critère de jugement : sert à orienter la rédaction."
    if kind in ("constraint", "plan"):
        return "to_verify", "Contrôlée avant l'export du dossier."
    if expected_document in prepared:
        return "prepared", "Pièce préparée dans le dossier."
    library_kind = LIBRARY_KIND.get(expected_document or "")
    if library_kind:
        matches = [d for d in library if d.kind == library_kind]
        valid = [d for d in matches if d.expires_on is None or d.expires_on >= today]
        if valid:
            doc = valid[0]
            until = f", valable jusqu'au {doc.expires_on:%d/%m/%Y}" if doc.expires_on else ""
            return "information_available", f"Base documentaire : « {doc.title} »{until}."
        if matches:
            doc = matches[0]
            return (
                "to_verify",
                f"« {doc.title} » a expiré le {doc.expires_on:%d/%m/%Y} : en fournir une à jour.",
            )
        return "missing_document", "Aucun document de ce type dans la base documentaire."
    if expected_document in TO_PREPARE:
        return "to_complete", "Pièce à préparer (rédaction ou formulaire)."
    return "identified", "À examiner."


def build(
    requirements: list[Any],
    library: list[LibraryDocument],
    prepared: set[str] | None = None,
    today: date | None = None,
) -> list[MatrixRow]:
    rows = []
    for req in requirements:
        if getattr(req, "rejected", False):
            continue
        suggested, evidence = suggest(
            req.kind, req.expected_document, library, prepared or set(), today
        )
        # Choix explicite de l'utilisateur : prioritaire sur la proposition
        status = req.status if req.validated and req.status != "identified" else suggested
        rows.append(MatrixRow(status, suggested, evidence, req))
    return rows
