"""Remplissage fidèle d'un bordereau de prix imposé (BPU, DPGF, DQE) (§9.10).

Les prix ne sont **jamais** inventés : seules les cellules de prix vides des lignes
du bordereau sont proposées, et seules les valeurs saisies par l'entreprise y
sont écrites. Formules, feuilles, cellules fusionnées, validations et
protections sont vérifiées identiques après remplissage. Le recalcul des totaux
se fait à l'ouverture dans un tableur (openpyxl ne calcule pas) : c'est un
contrôle à faire par l'utilisateur, signalé comme tel.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from bid_assistant.analysis.text import fold
from bid_assistant.templates.docx_fields import Check, FidelityReport

PRICE_HEADER = re.compile(
    r"prix unitaire|\bp\.? ?u\.?\b|prix (ht|forfaitaire)|montant unitaire|prix"
)
TOTAL_HEADER = re.compile(r"total|montant (total|ht|ttc)|sous-total")
DESIGNATION_HEADER = re.compile(
    r"designation|libelle|article|prestation|intitule|description|poste"
)
HEADER_ROWS = 20


@dataclass
class PriceSlot:
    id: str  # « Feuille!C5 »
    sheet: str
    cell: str
    designation: str
    quantity: str | None = None
    value: float | None = None
    status: str = "missing"  # missing | manual


@dataclass
class PriceGrid:
    slots: list[PriceSlot] = field(default_factory=list)
    formulas: int = 0
    issues: list[str] = field(default_factory=list)


def _formula(value) -> bool:
    return isinstance(value, str) and value.startswith("=")


def extract_slots(data: bytes) -> PriceGrid:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=False)
    grid = PriceGrid()
    for ws in wb.worksheets:
        header = None
        for row in ws.iter_rows(min_row=1, max_row=min(HEADER_ROWS, ws.max_row)):
            texts = {c.column_letter: fold(str(c.value)) for c in row if isinstance(c.value, str)}
            designation = [col for col, t in texts.items() if DESIGNATION_HEADER.search(t)]
            prices = [
                col
                for col, t in texts.items()
                if PRICE_HEADER.search(t) and not TOTAL_HEADER.search(t)
            ]
            if designation and prices:
                quantity = next(
                    (col for col, t in texts.items() if re.search(r"quantit|\bqte\b", t)), None
                )
                header = (row[0].row, designation[0], prices, quantity)
                break
        if header is None:
            continue
        header_row, designation_col, price_cols, quantity_col = header
        for r in range(header_row + 1, ws.max_row + 1):
            label = ws[f"{designation_col}{r}"].value
            if label is None or _formula(label) or not str(label).strip():
                continue
            if TOTAL_HEADER.search(fold(str(label))):  # ligne de total : calculée, pas saisie
                continue
            for col in price_cols:
                cell = ws[f"{col}{r}"]
                if cell.value is None:
                    qty = ws[f"{quantity_col}{r}"].value if quantity_col else None
                    grid.slots.append(
                        PriceSlot(
                            id=f"{ws.title}!{col}{r}",
                            sheet=ws.title,
                            cell=f"{col}{r}",
                            designation=str(label).strip()[:300],
                            quantity=None if qty is None else str(qty),
                        )
                    )
        grid.formulas += sum(1 for row in ws.iter_rows() for c in row if _formula(c.value))
    if not grid.slots:
        grid.issues.append(
            "aucune cellule de prix à renseigner reconnue : à remplir dans le tableur"
        )
    return grid


def fill(data: bytes, prices: dict[str, float]) -> bytes:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=False)
    for slot_id, value in prices.items():
        sheet, cell = slot_id.split("!", 1)
        target = wb[sheet][cell]
        if target.value is not None:  # jamais écraser une valeur ou une formule du modèle
            raise ValueError(f"la cellule {slot_id} n'est pas une zone de prix vide")
        target.value = float(value)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _snapshot(data: bytes) -> dict:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=False)
    cells, merged, validations, protection, formats = {}, {}, {}, {}, {}
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None:
                    cells[f"{ws.title}!{c.coordinate}"] = c.value
                formats[f"{ws.title}!{c.coordinate}"] = c.number_format
        merged[ws.title] = sorted(str(r) for r in ws.merged_cells.ranges)
        validations[ws.title] = len(ws.data_validations.dataValidation)
        protection[ws.title] = bool(ws.protection.sheet)
    return {
        "sheets": wb.sheetnames,
        "cells": cells,
        "merged": merged,
        "validations": validations,
        "protection": protection,
        "formats": formats,
    }


def check_fidelity(original: bytes, filled: bytes, written: set[str]) -> FidelityReport:
    a, b = _snapshot(original), _snapshot(filled)
    report = FidelityReport()

    def add(check_id: str, label: str, ok: bool, detail: str = "") -> None:
        report.checks.append(Check(check_id, label, "passed" if ok else "failed", detail))

    add("sheets", "Feuilles identiques (noms et ordre)", a["sheets"] == b["sheets"])
    formulas_a = {k: v for k, v in a["cells"].items() if _formula(v)}
    formulas_b = {k: v for k, v in b["cells"].items() if _formula(v)}
    add(
        "formulas",
        f"Formules conservées ({len(formulas_a)})",
        formulas_a == formulas_b,
        ", ".join(sorted(set(formulas_a) ^ set(formulas_b))[:10]),
    )
    changed = {
        k for k in set(a["cells"]) | set(b["cells"]) if a["cells"].get(k) != b["cells"].get(k)
    }
    outside = sorted(changed - written)
    add(
        "cells",
        "Aucune cellule modifiée hors des prix saisis",
        not outside,
        ", ".join(outside[:10]),
    )
    add("merged", "Cellules fusionnées conservées", a["merged"] == b["merged"])
    add("validations", "Contraintes de saisie conservées", a["validations"] == b["validations"])
    add("protection", "Protections conservées", a["protection"] == b["protection"])
    add("formats", "Formats de nombre conservés", a["formats"] == b["formats"])
    report.checks.append(
        Check(
            "recalculation",
            "Totaux recalculés",
            "needs_human",
            "Ouvrir le fichier dans un tableur pour recalculer et vérifier les totaux.",
        )
    )
    return report
