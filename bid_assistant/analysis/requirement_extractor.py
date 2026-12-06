"""Extraction des exigences d'un DCE par règles (§9.4), chacune liée à sa source.

Quatre familles :
- **pièces demandées** (DC1, DC2, Kbis, attestations, mémoire technique, BPU...),
  avec un identifiant stable (`expected_document`) qui sert à la matrice ;
- **contraintes de présentation** (pages, format, langue, signature, taille,
  nommage, modalités de dépôt) ;
- **plan imposé** du mémoire technique (titres dans l'ordre) ;
- **critères de jugement**, pondération seulement si le texte la donne.

Chaque exigence garde l'extrait exact (sous-chaîne du texte du document), la page
ou la section : l'utilisateur vérifie et valide. Le contenu du DCE est une
donnée : rien de ce qu'il contient n'est exécuté ni interprété comme consigne
pour l'outil.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from bid_assistant.analysis.text import fold, segments
from bid_assistant.interfaces import ParsedBlock, ParsedDocument

METHOD = "rules-v1"


@dataclass(frozen=True)
class Piece:
    key: str
    label: str
    category: str  # administrative | technical | financial
    pattern: str
    expected_format: str | None = None


PIECES: tuple[Piece, ...] = (
    Piece("dc1", "Lettre de candidature (DC1)", "administrative", r"\bdc ?1\b|lettre de candidature"),
    Piece("dc2", "Déclaration du candidat (DC2)", "administrative", r"\bdc ?2\b|declaration du candidat"),
    Piece("dc4", "Déclaration de sous-traitance (DC4)", "administrative", r"\bdc ?4\b|declaration de sous-traitance"),
    Piece("dume", "Document unique de marché européen (DUME)", "administrative", r"\bdume\b|document unique de marche europeen"),
    Piece("kbis", "Extrait Kbis", "administrative", r"k ?-?bis|extrait (du registre|d'immatriculation)"),
    Piece("attestation_fiscale", "Attestation de régularité fiscale", "administrative", r"attestations? (de regularite )?fiscales?|regularite fiscale"),
    Piece("attestation_sociale", "Attestation de vigilance (URSSAF)", "administrative", r"attestations? de vigilance|attestations? (urssaf|sociales?)"),
    Piece("assurance", "Attestation d'assurance", "administrative", r"attestations? d'assurance|assurances? (de )?responsabilite"),
    Piece("references", "Références de prestations similaires", "technical", r"(liste|presentation|indication) des (principales )?(references|prestations|services|travaux|livraisons)|references (similaires|de moins de|datees)"),
    Piece("chiffre_affaires", "Chiffre d'affaires", "administrative", r"chiffre d'affaires"),
    Piece("effectifs", "Effectifs", "administrative", r"effectifs? (moyens? )?(annuels?|du candidat)|effectifs? du candidat"),
    Piece("certifications", "Certifications ou qualifications", "administrative", r"(certificats?|certifications?|qualifications?) (professionnelles?|iso|qualibat|opqibi|opqcm)|\biso ?\d{4,5}\b"),
    Piece("pouvoir", "Pouvoir du signataire", "administrative", r"pouvoir (de|habilitant)|habilitation (du|de la|des) signataires?|delegation de signature"),
    Piece("rib", "Relevé d'identité bancaire", "financial", r"\brib\b|releve d'identite bancaire"),
    Piece("acte_engagement", "Acte d'engagement", "financial", r"acte d'engagement|\battri ?1\b"),
    Piece("memoire_technique", "Mémoire technique", "technical", r"memoire (technique|justificatif)|note methodologique|cadre de reponse technique", "DOCX"),
    Piece("bpu", "Bordereau des prix unitaires (BPU)", "financial", r"bordereau des prix unitaires|\bbpu\b", "XLSX"),
    Piece("dpgf", "Décomposition du prix global et forfaitaire (DPGF)", "financial", r"decomposition du prix global|\bdpgf\b", "XLSX"),
    Piece("dqe", "Détail quantitatif estimatif (DQE)", "financial", r"detail quantitatif estimatif|\bdqe\b", "XLSX"),
    Piece("planning", "Planning d'exécution", "technical", r"planning (previsionnel|d'execution|detaille)|calendrier (previsionnel|d'execution)"),
)  # fmt: skip

_REQUEST = re.compile(
    r"(fournir|produire|joindre|remettre|transmettre|comprendr|comporter|contenir|"
    r"pieces? (a fournir|exigees?|demandees?|constitutives)|dossier de candidature|"
    r"contenu (de l'offre|du pli|des plis)|devra|doit|doivent|devront|accompagne)"
)
_MANDATORY = re.compile(
    r"(obligatoire|imperati|sous peine|a peine d|exige|\bdoit\b|\bdoivent\b|devra|devront|"
    r"irrecevab|elimin|rejet)"
)
_OPTIONAL = re.compile(
    r"(facultati|le cas echeant|eventuellement|si besoin|\bpeut\b|pourra|s'il y a lieu)"
)

CONSTRAINTS: tuple[tuple[str, str, str], ...] = (
    (
        "page_limit",
        r"(ne (devra|doit|pourra|doivent|devront) (pas )?(depasser|exceder)|limitee?s? a|"
        r"maximum( de)?|au plus|n'excedant pas|ne depassant pas) (?P<n>\d{1,3}) pages",
        "Limite de pages",
    ),
    ("format", r"(au|sous|en) format (?P<f>pdf|word|docx|excel|xlsx|ods|odt)", "Format de fichier"),
    (
        "language",
        r"(redige|redigee|redigees|redigés|en) (en )?langue francaise|en francais",
        "Langue",
    ),
    (
        "signature",
        r"signature electronique|signee?s? electroniquement|certificat de signature",
        "Signature électronique",
    ),
    ("file_size", r"(taille|poids|volume)[^.]{0,60}?(?P<n>\d+) ?(?P<u>mo|go)\b", "Taille maximale"),
    (
        "naming",
        # Formulations explicites seulement : « intitulé » seul vise souvent autre chose
        r"\bnommage\b|nomenclature des fichiers|nom (du|des) fichiers?|"
        r"fichiers? (seront|doivent etre|devront etre) (nommes|intitules|denommes|renommes)",
        "Nommage des fichiers",
    ),
    (
        "submission",
        r"profil d'acheteur|plateforme de dematerialisation|depot (electronique|des plis|des offres)|"
        r"remise des plis",
        "Modalités de dépôt",
    ),
)

_PLAN_ANCHOR = re.compile(
    r"(memoire|cadre de reponse|offre technique|note methodologique)[^.\n]{0,100}"
    r"(comprendra|comportera|contiendra|devra (comporter|contenir|comprendre|etre structure|"
    r"respecter|suivre)|sera structure|structure (comme suit|suivant)|plan (suivant|ci-(apres|dessous)|"
    r"impose))"
)
_ITEM = re.compile(
    r"^\s*(?P<num>(\d+(\.\d+)*[.)\-]?|[a-z][.)]|[ivx]+[.)]|[-•–*>]|chapitre \d+|partie \d+))"
    r"\s+(?P<title>\S.{1,200})$",
    re.IGNORECASE,
)
_CRITERIA_ANCHOR = re.compile(
    r"criteres? (de jugement|d'attribution|de selection des offres|de choix)|jugement des offres|"
    r"(les )?offres (seront|sont) (jugees|classees|evaluees)"
)
_WEIGHT = re.compile(
    r"(?P<name>[A-Za-zÀ-ÿ'’ ()\-/]{3,120}?)\s*(?:[:=\-–(]\s*)?"
    r"(?P<w>\d{1,3}(?:[.,]\d+)?)\s*(?P<u>%|points?|pts)",
)


@dataclass
class Extracted:
    kind: str  # piece | constraint | plan | criterion
    category: str
    description: str
    mandatory: bool
    confidence: float
    document_id: str
    document_name: str
    page: int | None
    section: str | None
    excerpt: str
    expected_document: str | None = None
    expected_format: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


def _mandatory(sentence: str) -> tuple[bool, float]:
    folded = fold(sentence)
    if _OPTIONAL.search(folded) and not _MANDATORY.search(folded):
        return False, 0.0
    return True, 0.1 if _MANDATORY.search(folded) else 0.0


def _source(doc: ParsedDocument, block: ParsedBlock, text: str) -> dict[str, Any]:
    return {
        "document_id": doc.document_id,
        "document_name": doc.file_name,
        "page": block.page,
        "section": block.section,
        "excerpt": text.strip()[:2000],
    }


def _pieces(doc: ParsedDocument) -> list[Extracted]:
    out = []
    for block in doc.blocks:
        section = fold(block.section or "")
        for start, end in segments(block.text):
            sentence = block.text[start:end]
            folded = fold(sentence)
            requested = bool(_REQUEST.search(folded) or _REQUEST.search(section))
            for piece in PIECES:
                if not re.search(piece.pattern, folded):
                    continue
                mandatory, bonus = _mandatory(sentence)
                out.append(
                    Extracted(
                        kind="piece",
                        category=piece.category,
                        description=f"Fournir : {piece.label}",
                        mandatory=mandatory,
                        confidence=round(min(0.5 + (0.25 if requested else 0) + bonus, 0.9), 2),
                        expected_document=piece.key,
                        expected_format=piece.expected_format,
                        **_source(doc, block, sentence),
                    )
                )
    return out


def _constraints(doc: ParsedDocument) -> list[Extracted]:
    out = []
    for block in doc.blocks:
        for start, end in segments(block.text):
            sentence = block.text[start:end]
            folded = fold(sentence)
            for kind, pattern, label in CONSTRAINTS:
                match = re.search(pattern, folded)
                if not match:
                    continue
                data: dict[str, Any] = {"constraint": kind}
                description = label
                groups = match.groupdict()
                if kind == "page_limit":
                    data["max_pages"] = int(groups["n"])
                    description = f"{label} : {groups['n']} pages au maximum"
                    if "memoire" in folded or "offre technique" in folded:
                        data["applies_to"] = "memoire_technique"
                elif kind == "format":
                    data["format"] = groups["f"].upper()
                    description = f"{label} : {data['format']}"
                elif kind == "file_size":
                    data["max_size"] = f"{groups['n']} {groups['u'].upper()}"
                    description = f"{label} : {data['max_size']}"
                mandatory, bonus = _mandatory(sentence)
                out.append(
                    Extracted(
                        kind="constraint",
                        category="presentation",
                        description=description,
                        mandatory=mandatory,
                        confidence=round(0.6 + bonus, 2),
                        data=data,
                        **_source(doc, block, sentence),
                    )
                )
    return out


def _lines(doc: ParsedDocument) -> list[tuple[ParsedBlock, str]]:
    return [(block, line) for block in doc.blocks for line in block.text.split("\n")]


def _plans(doc: ParsedDocument) -> list[Extracted]:
    lines = _lines(doc)
    out = []
    i = 0
    while i < len(lines):
        block, line = lines[i]
        if not _PLAN_ANCHOR.search(fold(line)):
            i += 1
            continue
        items: list[tuple[str, str]] = []
        j = i + 1
        while j < len(lines) and len(items) < 25:
            match = _ITEM.match(lines[j][1])
            if not match:
                if items:
                    break
                if j > i + 2:  # pas de liste juste après l'annonce : ce n'est pas un plan
                    break
                j += 1
                continue
            items.append((match.group("num").strip(), match.group("title").strip()))
            j += 1
        if len(items) >= 2:
            excerpt = "\n".join([line] + [lines[k][1] for k in range(i + 1, j)])
            mandatory, bonus = _mandatory(line)
            out.append(
                Extracted(
                    kind="plan",
                    category="presentation",
                    description=f"Plan imposé du mémoire technique ({len(items)} parties)",
                    mandatory=mandatory,
                    confidence=round(0.65 + bonus, 2),
                    expected_document="memoire_technique",
                    data={"sections": [{"number": n, "title": t} for n, t in items]},
                    **_source(doc, block, excerpt),
                )
            )
            i = j
        else:
            i += 1
    return out


def _criteria(doc: ParsedDocument) -> list[Extracted]:
    lines = _lines(doc)
    out = []
    for i, (_block, line) in enumerate(lines):
        if not _CRITERIA_ANCHOR.search(fold(line)):
            continue
        for block, candidate in lines[i : i + 40]:
            for match in _WEIGHT.finditer(candidate):
                name = match.group("name").strip(" :-–(").strip()
                if len(name) < 3 or not re.search(r"[A-Za-zÀ-ÿ]{3}", name):
                    continue
                weight = float(match.group("w").replace(",", "."))
                unit = "%" if match.group("u") == "%" else "points"
                if unit == "%" and weight > 100:
                    continue
                out.append(
                    Extracted(
                        kind="criterion",
                        category="evaluation",
                        description=f"Critère : {name}",
                        mandatory=True,
                        confidence=0.7,
                        data={"name": name, "weight": weight, "unit": unit},
                        **_source(doc, block, candidate),
                    )
                )
        break  # une seule section de critères par document
    return out


def extract(documents: Sequence[ParsedDocument]) -> list[Extracted]:
    """Toutes les exigences, dédoublonnées (une pièce, une contrainte, un critère une fois)."""
    found: list[Extracted] = []
    for doc in documents:
        if not doc.readable:
            continue
        found += _plans(doc) + _criteria(doc) + _pieces(doc) + _constraints(doc)
    best: dict[tuple, Extracted] = {}
    for item in found:
        if item.kind == "piece":
            key = ("piece", item.expected_document)
        elif item.kind == "constraint":
            key = ("constraint", tuple(sorted(item.data.items())))
        elif item.kind == "criterion":
            key = ("criterion", fold(item.data["name"]))
        else:
            key = ("plan", tuple(s["title"] for s in item.data["sections"]))
        if key not in best or item.confidence > best[key].confidence:
            best[key] = item
    order = {"piece": 0, "plan": 1, "constraint": 2, "criterion": 3}
    return sorted(best.values(), key=lambda e: (order[e.kind], e.category, e.description))
