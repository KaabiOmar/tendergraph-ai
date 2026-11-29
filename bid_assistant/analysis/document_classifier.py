"""Classement des pièces d'un DCE par règles (nom de fichier + titre + contenu).

Renvoie un type, une confiance et la méthode ; l'utilisateur peut corriger
(méthode « human »). Les règles sont lisibles et testées ; un classifieur appris
pourra les remplacer derrière la même interface (`DocumentClassifier`).
"""

from __future__ import annotations

import re

from bid_assistant.analysis.text import fold
from bid_assistant.interfaces import ParsedDocument
from bid_assistant.schemas.common import FileFormat
from bid_assistant.schemas.requirements import ConsultationDocumentType as T
from bid_assistant.schemas.requirements import DocumentClassification

# (type, motifs du nom de fichier, motifs du titre ou du contenu)
RULES: tuple[tuple[T, str, str], ...] = (
    (T.RC, r"(^|[^a-z])(rc|reglement)([^a-z]|$)", r"reglement (de (la )?)?consultation"),
    (T.CCTP, r"cctp", r"cahier des clauses techniques particulieres"),
    (T.CCAP, r"ccap", r"cahier des clauses administratives particulieres"),
    (T.AE, r"(^|[^a-z])(ae|attri1|acte.?d.?engagement)([^a-z]|$)", r"acte d'engagement"),
    (T.BPU, r"bpu", r"bordereau des prix unitaires"),
    (T.DPGF, r"dpgf", r"decomposition du prix global (et )?forfaitaire"),
    (T.DQE, r"dqe", r"detail quantitatif estimatif"),
    (
        T.RESPONSE_TEMPLATE,
        r"(cadre.?de.?reponse|cdr|questionnaire|memoire|dc1|dc2|dc4|trame|modele)",
        r"(cadre de reponse|questionnaire technique|lettre de candidature|declaration du "
        r"candidat|a completer par le candidat|trame de memoire)",
    ),
    (T.ANNEX, r"annexe", r"^annexe"),
)
TITLE_CHARS = 1500


def classify(document: ParsedDocument) -> DocumentClassification:
    name = fold(document.file_name)
    head = fold(" ".join(b.text for b in document.blocks)[:TITLE_CHARS])
    body = fold(" ".join(b.text for b in document.blocks)[:20000])
    best: tuple[float, T] = (0.0, T.OTHER)
    for doc_type, name_rx, text_rx in RULES:
        score = 0.0
        if re.search(name_rx, name):
            score += 0.55
        if re.search(text_rx, head, re.MULTILINE):
            score += 0.4
        elif re.search(text_rx, body, re.MULTILINE):
            score += 0.15
        # Un tableur ne peut pas être un règlement ; un BPU / DPGF / DQE est souvent un tableur
        if document.format is FileFormat.XLSX and doc_type in (T.BPU, T.DPGF, T.DQE):
            score += 0.05
        if score > best[0]:
            best = (score, doc_type)
    score, doc_type = best
    if score < 0.15:
        return DocumentClassification(
            document_id=document.document_id,
            document_type=T.OTHER,
            confidence=0.2 if document.blocks else 0.0,
            method="rules",
        )
    return DocumentClassification(
        document_id=document.document_id,
        document_type=doc_type,
        confidence=round(min(score, 0.95), 2),
        method="rules",
    )
