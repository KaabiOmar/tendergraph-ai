"""Choix du mode de génération, pièce par pièce (§9.12.1).

Ordre de priorité, jamais contourné :
1. **fichier imposé** : un modèle fourni (DCE ou formulaire officiel importé) est
   rempli tel quel ;
2. **plan imposé** : le règlement fixe les parties du mémoire, on les suit à la lettre ;
3. **trame TenderGraph** : seulement si rien n'est imposé, et seulement pour le
   mémoire technique.

Une pièce est **bloquée** si un modèle obligatoire est annoncé mais absent, si le
modèle est un PDF non modifiable, ou s'il s'agit d'un formulaire officiel (DC1,
DC2, DC4) ou d'un document de l'acheteur (acte d'engagement, bordereau de prix)
qu'il serait trompeur de recréer : on demande alors d'importer le fichier.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from bid_assistant.analysis.text import fold
from bid_assistant.templates import registry

# Pièces que l'assistant prépare (les autres viennent de la base documentaire)
GENERATED_PIECES = {
    "memoire_technique": "Mémoire technique",
    "dc1": "Lettre de candidature (DC1)",
    "dc2": "Déclaration du candidat (DC2)",
    "dc4": "Déclaration de sous-traitance (DC4)",
    "acte_engagement": "Acte d'engagement",
    "bpu": "Bordereau des prix unitaires (BPU)",
    "dpgf": "Décomposition du prix global et forfaitaire (DPGF)",
    "dqe": "Détail quantitatif estimatif (DQE)",
}
# Fichier imposé : types de pièce du DCE et mots du nom de fichier qui le désignent
_FILE_MATCH: dict[str, tuple[set[str], str]] = {
    "memoire_technique": (
        {"modele_reponse"},
        r"memoire|cadre.?de.?reponse|questionnaire|\bcdr\b|trame",
    ),
    "dc1": ({"modele_reponse", "autre", "annexe"}, r"dc ?1|lettre.?de.?candidature"),
    "dc2": ({"modele_reponse", "autre", "annexe"}, r"dc ?2|declaration.?du.?candidat"),
    "dc4": ({"modele_reponse", "autre", "annexe"}, r"dc ?4|sous.?traitance"),
    "acte_engagement": ({"acte_engagement"}, r""),
    "bpu": ({"bpu"}, r""),
    "dpgf": ({"dpgf"}, r""),
    "dqe": ({"dqe"}, r""),
}
# Pièces qu'il serait trompeur de recréer sans le fichier d'origine
_FILE_REQUIRED = {
    "dc1": "formulaire officiel DC1 (economie.gouv.fr) ou celui joint au DCE",
    "dc2": "formulaire officiel DC2 (economie.gouv.fr) ou celui joint au DCE",
    "dc4": "formulaire officiel DC4 (economie.gouv.fr) ou celui joint au DCE",
    "acte_engagement": "acte d'engagement du DCE",
    "bpu": "bordereau des prix du DCE (tableur)",
    "dpgf": "DPGF du DCE (tableur)",
    "dqe": "DQE du DCE (tableur)",
}
_MANDATORY_MODEL = re.compile(
    r"(cadre de reponse|modele|formulaire|trame|bordereau|annexe)[^.]{0,80}"
    r"(obligatoire|impose|joint|fourni|a utiliser|devra etre (utilise|complete|renseigne)|"
    r"doit etre (utilise|complete|renseigne))"
)
_EDITABLE = {"DOCX", "DOC", "XLSX"}  # DOC : rempli après conversion en DOCX


@dataclass
class Resolution:
    piece: str
    label: str
    mode: str  # imposed_file | imposed_plan | template | blocked
    file_id: str | None = None
    file_name: str | None = None
    plan: list[dict[str, Any]] = field(default_factory=list)
    template_code: str | None = None
    obligation: str | None = None  # code et extrait de l'exigence qui impose la pièce
    reason: str = ""
    max_pages: int | None = None


def _match_file(piece: str, files: list[Any]) -> Any | None:
    types, pattern = _FILE_MATCH[piece]
    candidates = [f for f in files if f.doc_type in types]
    if pattern:
        candidates = [f for f in candidates if re.search(pattern, fold(f.filename))]
    # Préférer un fichier modifiable, puis la confiance la plus haute
    candidates.sort(key=lambda f: (f.format not in _EDITABLE, -f.doc_type_confidence))
    return candidates[0] if candidates else None


def resolve(
    piece: str,
    requirements: list[Any],
    files: list[Any],
    *,
    chosen_template: str | None = None,
    contract_types: list[str] | None = None,
) -> Resolution:
    label = GENERATED_PIECES.get(piece, piece)
    active = [r for r in requirements if not getattr(r, "rejected", False)]
    piece_reqs = [r for r in active if r.kind == "piece" and r.expected_document == piece]
    obligation = (
        f"{piece_reqs[0].code} : « {(piece_reqs[0].excerpt or piece_reqs[0].description)[:300]} »"
        if piece_reqs
        else None
    )
    max_pages = next(
        (
            r.data.get("max_pages")
            for r in active
            if r.kind == "constraint"
            and r.data.get("constraint") == "page_limit"
            and r.data.get("applies_to", piece) == piece
        ),
        None,
    )
    found = _match_file(piece, files)
    if found is not None:
        if found.format not in _EDITABLE:
            return Resolution(
                piece,
                label,
                "blocked",
                file_id=str(found.id),
                file_name=found.filename,
                obligation=obligation,
                reason=f"Le modèle « {found.filename} » n'est pas modifiable ({found.format}) : "
                "demander à l'acheteur une version Word ou Excel, ou le remplir à la main.",
            )
        return Resolution(
            piece,
            label,
            "imposed_file",
            file_id=str(found.id),
            file_name=found.filename,
            obligation=obligation,
            max_pages=max_pages,
            reason=f"Modèle imposé : « {found.filename} », rempli tel quel.",
        )
    announced = any(_MANDATORY_MODEL.search(fold(r.excerpt or "")) for r in piece_reqs)
    if piece in _FILE_REQUIRED or announced:
        what = _FILE_REQUIRED.get(piece, "modèle annoncé comme obligatoire dans le DCE")
        return Resolution(
            piece,
            label,
            "blocked",
            obligation=obligation,
            reason=f"Importer le {what} : il ne sera pas recréé par l'assistant.",
        )
    if piece != "memoire_technique":
        return Resolution(piece, label, "blocked", obligation=obligation, reason="Pièce non gérée.")
    plans = [r for r in active if r.kind == "plan" and r.expected_document == piece]
    if plans:
        plan = plans[0]
        return Resolution(
            piece,
            label,
            "imposed_plan",
            plan=list(plan.data.get("sections", [])),
            obligation=f"{plan.code} : « {(plan.excerpt or '')[:300]} »",
            max_pages=max_pages,
            reason="Plan imposé par le règlement de consultation, suivi à la lettre.",
        )
    template = (
        registry.get(chosen_template)
        if chosen_template
        else registry.default_for(contract_types or [])
    )
    return Resolution(
        piece,
        label,
        "template",
        template_code=template.code,
        obligation=obligation,
        max_pages=max_pages,
        reason="Aucun modèle ni plan imposé : trame TenderGraph (modifiable).",
    )
