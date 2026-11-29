"""Contrôles avant export (§9.16) : jamais de garantie absolue de conformité.

Chaque contrôle a l'un des quatre résultats :
- `passed` : vérifié automatiquement ;
- `failed` : vérifié automatiquement, non conforme ;
- `not_verifiable` : impossible à vérifier ici (outil absent, information manquante) ;
- `needs_human` : relève d'une validation humaine (signature, déclarations...).

Un échec sur une exigence obligatoire bloque l'export « prêt au dépôt » ; un
export « brouillon », clairement identifié, reste possible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from bid_assistant.compliance.compliance_matrix import LIBRARY_KIND
from bid_assistant.templates.resolver import GENERATED_PIECES

MARKER = "[À COMPLÉTER"


@dataclass
class CheckResult:
    id: str
    label: str
    outcome: str
    detail: str = ""
    blocking: bool = False
    requirement: str | None = None


@dataclass
class Inputs:
    requirements: list[Any]
    documents: dict[str, Any]  # pièce -> document produit
    library: list[Any]  # documents de la base documentaire (kind, title, expires_on)
    tender_changed_after_analysis: bool = False
    pdf_available: bool = True  # LibreOffice présent : versions PDF et nombre de pages
    today: date = field(default_factory=date.today)


def _markers(doc: Any) -> int:
    count = sum(str(s.get("content", "")).count(MARKER) for s in doc.sections or [])
    count += sum(1 for m in doc.mapping or [] if str(m.get("value") or "").startswith(MARKER))
    count += sum(
        1
        for m in doc.mapping or []
        if (m.get("kind") == "price" or m.get("key") == "price")
        and not str(m.get("value") or "").strip()
    )
    # Zone d'un formulaire que l'outil n'a pas su associer et que personne n'a remplie :
    # elle resterait vide dans le document déposé (« Sans objet » si elle ne s'applique pas)
    count += sum(
        1
        for m in doc.mapping or []
        if m.get("status") == "unmapped" and not str(m.get("value") or "").strip()
    )
    return count


def run(inp: Inputs) -> list[CheckResult]:
    out: list[CheckResult] = []
    active = [r for r in inp.requirements if not r.rejected]

    # 1. Présence de chaque pièce demandée (y compris une pièce exigée par son seul plan)
    pieces = [r for r in active if r.kind == "piece"]
    covered = {r.expected_document for r in pieces}
    for req in active:
        if req.kind == "plan" and req.expected_document and req.expected_document not in covered:
            pieces.append(req)
            covered.add(req.expected_document)
    for req in pieces:
        piece = req.expected_document
        label = f"{req.code} · {req.description}"
        if piece in GENERATED_PIECES:
            doc = inp.documents.get(piece)
            if doc is None:
                out.append(CheckResult(f"presence:{piece}", label, "failed", "Pièce non préparée.",
                                       req.mandatory, req.code))  # fmt: skip
            elif doc.status != "validated":
                out.append(CheckResult(f"presence:{piece}", label, "failed",
                                       "Pièce préparée mais pas encore validée par vous.",
                                       req.mandatory, req.code))  # fmt: skip
            else:
                out.append(CheckResult(f"presence:{piece}", label, "passed", "Pièce validée.",
                                       False, req.code))  # fmt: skip
        elif piece in LIBRARY_KIND:
            docs = [d for d in inp.library if d.kind == LIBRARY_KIND[piece]]
            valid = [d for d in docs if d.expires_on is None or d.expires_on >= inp.today]
            if valid:
                out.append(CheckResult(f"presence:{piece}", label, "passed",
                                       f"Base documentaire : « {valid[0].title} ».", False, req.code))  # fmt: skip
            elif docs:
                out.append(CheckResult(f"presence:{piece}", label, "failed",
                                       f"« {docs[0].title} » est expiré.", req.mandatory, req.code))  # fmt: skip
            else:
                out.append(CheckResult(f"presence:{piece}", label, "failed",
                                       "Absent de la base documentaire.", req.mandatory, req.code))  # fmt: skip
        else:
            out.append(CheckResult(f"presence:{piece}", label, "needs_human",
                                   "Pièce à fournir par vos soins (non gérée par l'assistant).",
                                   False, req.code))  # fmt: skip

    # 2. Champs encore à compléter et fidélité aux modèles imposés
    for piece, doc in inp.documents.items():
        name = GENERATED_PIECES.get(piece, piece)
        remaining = _markers(doc)
        out.append(
            CheckResult(
                f"complete:{piece}",
                f"{name} : aucun champ « À COMPLÉTER »",
                "passed" if remaining == 0 else "failed",
                "" if remaining == 0 else f"{remaining} champ(s) restant(s).",
                remaining > 0,
            )
        )
        for check in doc.fidelity or []:
            out.append(
                CheckResult(
                    f"fidelity:{piece}:{check['id']}",
                    f"{name} : {check['label']}",
                    check["outcome"],
                    check.get("detail", ""),
                    check["outcome"] == "failed",
                )
            )

    # 3. Contraintes de présentation
    for req in [r for r in active if r.kind == "constraint"]:
        kind = req.data.get("constraint")
        label = f"{req.code} · {req.description}"
        if kind == "page_limit":
            target = req.data.get("applies_to")
            doc = inp.documents.get(target) if target else None
            limit = req.data.get("max_pages")
            if doc is None or doc.page_count is None:
                # Jamais supposée respectée : une limite obligatoire non mesurée bloque le dépôt
                out.append(CheckResult(f"pages:{req.code}", label, "not_verifiable",
                                       "Nombre de pages inconnu (pièce non produite ou conversion PDF indisponible) : "
                                       "à vérifier sur le PDF avant le dépôt.",
                                       req.mandatory, req.code))  # fmt: skip
            else:
                ok = doc.page_count <= limit
                out.append(CheckResult(f"pages:{req.code}", label, "passed" if ok else "failed",
                                       f"{doc.page_count} page(s) pour {limit} au maximum.",
                                       not ok and req.mandatory, req.code))  # fmt: skip
        elif kind == "format":
            wanted = req.data.get("format")
            produced = {d.format for d in inp.documents.values()}
            if wanted == "PDF" and inp.pdf_available:
                out.append(CheckResult(f"format:{req.code}", label, "passed",
                                       "Une version PDF de chaque pièce Word est jointe à l'export "
                                       "(l'export est refusé si une conversion échoue).",
                                       False, req.code))  # fmt: skip
            elif wanted == "PDF":
                out.append(CheckResult(f"format:{req.code}", label, "failed",
                                       "Conversion PDF indisponible (LibreOffice absent) : aucune version PDF ne sera jointe.",
                                       req.mandatory, req.code))  # fmt: skip
            else:
                out.append(CheckResult(f"format:{req.code}", label, "needs_human",
                                       f"Formats produits : {', '.join(sorted(produced)) or 'aucun'}.",
                                       False, req.code))  # fmt: skip
        else:
            out.append(CheckResult(f"constraint:{req.code}", label, "needs_human",
                                   "À vérifier par vous avant le dépôt.", False, req.code))  # fmt: skip

    # 4. Ce qui relève toujours d'une validation humaine
    out.append(CheckResult("signatures", "Signatures et déclarations sur l'honneur", "needs_human",
                           "Jamais apposées par l'assistant : à signer par une personne habilitée."))  # fmt: skip
    out.append(CheckResult("prices", "Prix proposés", "needs_human",
                           "Saisis par vous uniquement ; à relire avant le dépôt."))  # fmt: skip
    if inp.tender_changed_after_analysis:
        out.append(CheckResult("rectificatif", "Avis modifié depuis l'analyse du DCE", "needs_human",
                               "Un avis rectificatif a pu changer les exigences : vérifier le DCE à jour.",
                               False))  # fmt: skip
    return out


def summary(checks: list[CheckResult]) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "not_verifiable": 0, "needs_human": 0}
    for c in checks:
        counts[c.outcome] = counts.get(c.outcome, 0) + 1
    counts["blocking"] = sum(1 for c in checks if c.blocking)
    return counts
