"""Construit un dossier de consultation (DCE) FICTIF pour tester le Bid Assistant.

    uv run python -m scripts.build_demo_dce

Écrit `docs/demo/dce-exemple/` : règlement de consultation, CCTP, bordereau de prix,
formulaire officiel DC1 (copie du jeu de test), et l'archive `DCE_exemple.zip` à
importer d'un coup. Tout est inventé (acheteur, référence, montants) : le dossier
sert seulement à voir chaque mécanisme fonctionner (pièces demandées, plan imposé,
limite de pages, critères, remplissage du formulaire, saisie des prix).
"""

from __future__ import annotations

import io
import shutil
import sys
import zipfile
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Font

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/demo/dce-exemple"
FORMS = ROOT / "tests/fixtures/recorded/forms"

RC = [
    ("h", "Règlement de la consultation"),
    ("p", "DOCUMENT FICTIF, créé pour tester TenderGraph AI."),
    ("h2", "Article 1 - Objet de la consultation"),
    (
        "p",
        "La présente consultation porte sur la refonte du site internet de la Ville de Démo-sur-Loire, "
        "son hébergement et sa maintenance pendant trois ans.",
    ),
    ("p", "Acheteur : Ville de Démo-sur-Loire. Référence de la consultation : DEMO-2026-WEB-01."),
    ("h2", "Article 2 - Contenu du dossier de candidature"),
    (
        "p",
        "Le candidat devra fournir la lettre de candidature (DC1) et la déclaration du candidat (DC2).",
    ),
    (
        "p",
        "Le candidat joindra un extrait Kbis de moins de trois mois et une attestation d'assurance "
        "de responsabilité civile professionnelle en cours de validité.",
    ),
    (
        "p",
        "Le candidat présentera la liste des principales références de prestations similaires "
        "réalisées au cours des trois dernières années.",
    ),
    ("h2", "Article 3 - Contenu de l'offre"),
    (
        "p",
        "L'offre comprendra le bordereau des prix unitaires (BPU) complété et un mémoire technique.",
    ),
    (
        "p",
        "Le mémoire technique ne devra pas dépasser 20 pages et comprendra les parties suivantes :",
    ),
    ("p", "1. Compréhension du besoin"),
    ("p", "2. Méthodologie et organisation du projet"),
    ("p", "3. Équipe proposée"),
    ("p", "4. Planning de réalisation"),
    ("p", "Les documents seront remis au format PDF."),
    ("h2", "Article 4 - Jugement des offres"),
    ("p", "Les offres seront jugées selon les critères suivants :"),
    ("p", "Valeur technique : 60 %"),
    ("p", "Prix : 40 %"),
    ("h2", "Article 5 - Date limite"),
    (
        "p",
        "Les offres doivent être déposées sur le profil d'acheteur avant le 15 janvier 2027 à 12 h 00.",
    ),
]

CCTP = [
    ("h", "Cahier des clauses techniques particulières (CCTP)"),
    ("p", "DOCUMENT FICTIF, créé pour tester TenderGraph AI."),
    ("h2", "1. Contexte"),
    (
        "p",
        "Le site actuel de la Ville de Démo-sur-Loire date de 2015. Il n'est ni accessible (RGAA) ni "
        "adapté aux mobiles, et son outil de gestion de contenu n'est plus maintenu.",
    ),
    ("h2", "2. Prestations attendues"),
    (
        "p",
        "Conception graphique et ergonomique conforme au RGAA 4.1, développement sur un CMS libre, "
        "reprise des contenus existants (environ 800 pages), formation de 10 agents.",
    ),
    (
        "p",
        "Hébergement en France, sauvegardes quotidiennes, maintenance corrective et évolutive pendant 36 mois.",
    ),
    ("h2", "3. Exigences techniques"),
    (
        "p",
        "Le site devra atteindre un niveau de conformité RGAA d'au moins 75 % à la mise en ligne. "
        "Le titulaire fournira une déclaration d'accessibilité.",
    ),
]

PRICES = [
    (1, "Conception graphique et ergonomique", "forfait", 1),
    (2, "Développement et paramétrage du CMS", "forfait", 1),
    (3, "Reprise des contenus (par lot de 100 pages)", "lot", 8),
    (4, "Formation des agents (par jour)", "jour", 3),
    (5, "Hébergement et maintenance (par mois)", "mois", 36),
]


def docx(parts: list[tuple[str, str]]) -> bytes:
    doc = Document()
    for kind, text in parts:
        if kind == "h":
            doc.add_heading(text, 0)
        elif kind == "h2":
            doc.add_heading(text, 1)
        else:
            doc.add_paragraph(text)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def bpu() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "BPU"
    ws.append(["Bordereau des prix unitaires - DEMO-2026-WEB-01 (FICTIF)"])
    ws["A1"].font = Font(bold=True)
    ws.append([])
    ws.append(["N°", "Désignation", "Unité", "Quantité", "Prix unitaire HT", "Total HT"])
    for cell in ws[3]:
        cell.font = Font(bold=True)
    for i, (n, label, unit, qty) in enumerate(PRICES, start=4):
        ws.append([n, label, unit, qty, None, f"=D{i}*E{i}"])
    last = 3 + len(PRICES)
    ws.append([None, "Total HT", None, None, None, f"=SUM(F4:F{last})"])
    ws.column_dimensions["B"].width = 48
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        "RC_Reglement_de_consultation.docx": docx(RC),
        "CCTP.docx": docx(CCTP),
        "BPU.xlsx": bpu(),
        "DC1_lettre_de_candidature.doc": (FORMS / "DC1-2019.doc").read_bytes(),
    }
    for name, data in files.items():
        (OUT / name).write_bytes(data)
    archive = OUT / "DCE_exemple.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(f"DCE_DEMO-2026-WEB-01/{name}", data)
    shutil.copyfile(archive, Path.home() / "Desktop" / "DCE_exemple_TenderGraph.zip")
    print(f"écrit : {OUT} (+ copie sur le Bureau)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
