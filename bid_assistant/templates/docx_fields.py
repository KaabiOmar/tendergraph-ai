"""Remplissage fidèle d'un modèle Word imposé (mode 1, §9.12.1 et §9.12.2).

- `extract_fields` (FieldExtractor) : zones à remplir du fichier d'origine :
  cellule vide à droite d'un libellé, pointillés après un libellé, paragraphe vide
  après un libellé terminé par « : », contrôle de contenu Word, espace réservé
  « [...] » ou « {{...}} ».
- `map_fields` (FieldMapper) : libellé -> donnée vérifiée (profil, avis) avec sa
  source. Signature, date, lieu, qualité du signataire et prix ne sont **jamais**
  remplis automatiquement ; une donnée connue du libellé mais absente du profil
  devient « [À COMPLÉTER : ...] ».
- `fill` (TemplateFiller) : écrit dans une **copie**, seulement dans les zones.
- `check_fidelity` (FidelityValidator) : compare l'original et la copie remplie ;
  tout écart hors des zones est un échec.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from bid_assistant.analysis.text import fold

LEADER = re.compile(r"(\.{4,}|…{2,}|_{4,}|(?:\.\s){4,}\.?)")
# Pas de « … » : ce sont souvent des citations du texte juridique (« l'acheteur »)
PLACEHOLDER = re.compile(r"(\{\{[^}]{1,80}\}\}|\[[^\]]{2,80}\])")
MARKER = "[À COMPLÉTER : {}]"
# Rubriques qui décrivent une AUTRE entreprise : ses zones ne reçoivent jamais le
# profil de l'utilisateur (sous-traitant d'un DC4, membres et mandataire d'un DC1)
OTHER_PARTY = re.compile(r"sous-traitant|membres du groupement|mandataire")
SECTION = re.compile(r"^[A-Z]\s*[-\u2013]\s*(?P<title>\S.{2,120})$")  # tiret ou demi-cadratin

# Donnée -> motifs du libellé (formes repliées : minuscules, sans accents)
SYNONYMS: tuple[tuple[str, str], ...] = (
    # Réglé sur les formulaires officiels DC1 (2019), DC2 (2023) et DC4 (2023) :
    # un mot générique (« acheteur », « adresse », « lieu ») vise souvent autre chose
    ("never", r"signature|signataire|^date\b|\bdate et\b|fait a|\blieu et date|cachet|"
              r"representant (de l'acheteur|du pouvoir adjudicateur)"),
    # Montants et chiffres d'affaires : jamais remplis par l'outil, à saisir par
    # l'entreprise (comptent comme restants)
    ("price", r"prix|montant|tarif|\bht\b|\bttc\b|chiffre d'affaires"),
    ("tender.title", r"objet (du marche|de la consultation|de l'accord.cadre|du contrat|de la procedure)"),
    ("tender.buyer", r"(identification|designation|nom) de l'acheteur|^(l')?acheteur\s*:?$|^pouvoir adjudicateur|^entite adjudicatrice"),
    ("tender.reference", r"reference (de la consultation|du marche|de l'avis|de la procedure)|numero de (la consultation|reference|l'avis)"),
    ("company.siret", r"siret"),
    ("company.siren", r"\bsiren\b"),
    ("company.naf_code", r"code (naf|ape)"),
    ("company.legal_form", r"forme juridique|statut juridique"),
    ("company.website", r"site (internet|web)"),
    ("company.headcount", r"effectif"),
    ("company.email", r"courriel|adresse electronique|e-?mail"),
    ("company.phone", r"telephone|\btel\b|telecopie|fax"),
    # « Adresse internet » d'un formulaire DC : lien vers les justificatifs, pas une adresse
    ("company.address", r"adresses? (postales?|du siege|de l'etablissement)|siege social"),
    ("company.name", r"denomination|raison sociale|nom commercial|nom du candidat|nom de l'entreprise"),
)  # fmt: skip
LABELS = {
    "tender.title": "objet du marché",
    "tender.buyer": "acheteur",
    "tender.reference": "référence de la consultation",
    "company.siret": "SIRET",
    "company.siren": "SIREN",
    "company.naf_code": "code NAF",
    "company.legal_form": "forme juridique",
    "company.website": "site internet",
    "company.headcount": "effectif",
    "company.email": "adresse électronique",
    "company.phone": "téléphone",
    "company.address": "adresse",
    "company.name": "dénomination",
}


@dataclass
class Field:
    id: str
    kind: str  # cell | leader | next_paragraph | content_control | placeholder
    label: str
    key: str | None = None  # donnée associée
    value: str | None = None
    source: str | None = None
    status: str = "unmapped"  # filled | missing | manual | never | unmapped
    original: str = ""
    section: str | None = None  # rubrique du formulaire (« E - Identification du sous-traitant »)


@dataclass
class FillResult:
    data: bytes
    fields: list[Field]
    written: set[str] = field(default_factory=set)  # zones réellement écrites


def _paragraphs(doc) -> list[tuple[str, Paragraph]]:
    """Tous les paragraphes avec un identifiant stable : corps, tableaux (y compris
    imbriqués), en-têtes et pieds de page."""
    out: list[tuple[str, Paragraph]] = []

    def walk_table(table: Table, prefix: str) -> None:
        for r, row in enumerate(table.rows):
            seen = set()
            for c, cell in enumerate(row.cells):
                if id(cell._tc) in seen:  # cellules fusionnées répétées par python-docx
                    continue
                seen.add(id(cell._tc))
                for p, paragraph in enumerate(cell.paragraphs):
                    out.append((f"{prefix}r{r}c{c}p{p}", paragraph))
                for t, inner in enumerate(cell.tables):
                    walk_table(inner, f"{prefix}r{r}c{c}t{t}")

    body = doc.element.body
    p_index = t_index = 0
    for element in body.iterchildren():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "p":
            out.append((f"p{p_index}", Paragraph(element, doc)))
            p_index += 1
        elif tag == "tbl":
            walk_table(Table(element, doc), f"t{t_index}")
            t_index += 1
    for s, section in enumerate(doc.sections):
        for part_name, part in (("h", section.header), ("f", section.footer)):
            for p, paragraph in enumerate(part.paragraphs):
                out.append((f"s{s}{part_name}{p}", paragraph))
    return out


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_label(text: str) -> bool:
    t = _clean(text)
    return 2 <= len(t) <= 160 and (t.endswith(":") or bool(map_key(t)))


def map_key(label: str) -> str | None:
    folded = fold(label)
    for key, pattern in SYNONYMS:
        if re.search(pattern, folded):
            return key
    return None


def extract_fields(data: bytes) -> list[Field]:
    doc = Document(io.BytesIO(data))
    fields: list[Field] = []
    used: set[str] = set()

    # 1. Tableaux : cellule vide à droite d'une cellule-libellé
    def walk(table: Table, prefix: str) -> None:
        for r, row in enumerate(table.rows):
            cells = row.cells
            for c in range(len(cells) - 1):
                left, right = cells[c], cells[c + 1]
                if left._tc is right._tc:
                    continue
                if _is_label(left.text) and not _clean(right.text) and not right.tables:
                    fid = f"{prefix}r{r}c{c + 1}p0"
                    if fid not in used:
                        used.add(fid)
                        fields.append(Field(fid, "cell", _clean(left.text)))
            for c, cell in enumerate(cells):
                for t, inner in enumerate(cell.tables):
                    walk(inner, f"{prefix}r{r}c{c}t{t}")

    t_index = 0
    for element in doc.element.body.iterchildren():
        if element.tag.rsplit("}", 1)[-1] == "tbl":
            walk(Table(element, doc), f"t{t_index}")
            t_index += 1

    # 2. Paragraphes : pointillés, espaces réservés, paragraphe vide après « libellé : »
    paragraphs = _paragraphs(doc)
    for i, (pid, paragraph) in enumerate(paragraphs):
        if pid in used:
            continue
        text = paragraph.text
        leader = LEADER.search(text)
        if leader and _clean(text[: leader.start()]):
            used.add(pid)
            fields.append(
                Field(pid, "leader", _clean(text[: leader.start()]).rstrip(" :"), original=text)
            )
            continue
        holder = PLACEHOLDER.search(text)
        if holder and not text.strip().startswith("[À COMPLÉTER"):
            used.add(pid)
            label = holder.group(0).strip("{}[]«» ")
            fields.append(Field(pid, "placeholder", label, original=holder.group(0)))
            continue
        if _clean(text).endswith(":") and _is_label(text) and i + 1 < len(paragraphs):
            nid, nxt = paragraphs[i + 1]
            same_container = nid.rsplit("p", 1)[0] == pid.rsplit("p", 1)[0]
            if same_container and not _clean(nxt.text) and nid not in used:
                used.add(nid)
                fields.append(Field(nid, "next_paragraph", _clean(text).rstrip(" :")))

    # 2 bis. Formulaires DC : titre de rubrique (« A - Identification de l'acheteur »),
    # consigne entre parenthèses, puis lignes vides. Retenu seulement si le titre
    # désigne une donnée connue : les autres rubriques ont leurs propres zones.
    for i, (_pid, paragraph) in enumerate(paragraphs):
        heading = _clean(paragraph.text)
        match = SECTION.match(heading)
        if not match or i + 2 >= len(paragraphs):
            continue
        key = map_key(match.group("title"))
        if key in (None, "never", "price"):
            continue
        _, consigne = paragraphs[i + 1]
        nid, empty = paragraphs[i + 2]
        if _clean(consigne.text).startswith("(") and not _clean(empty.text) and nid not in used:
            used.add(nid)
            fields.append(Field(nid, "next_paragraph", match.group("title")))

    # Rubrique de chaque zone : dernier titre « X - … » rencontré dans l'ordre du document
    current: str | None = None
    section_of: dict[str, str | None] = {}
    for pid, paragraph in paragraphs:
        heading = SECTION.match(_clean(paragraph.text))
        if heading:
            current = _clean(paragraph.text)
        section_of[pid] = current
    for f in fields:
        f.section = section_of.get(f.id)

    # 3. Contrôles de contenu (w:sdt) avec un titre ou une balise
    for n, sdt in enumerate(doc.element.body.iter(qn("w:sdt"))):
        pr = sdt.find(qn("w:sdtPr"))
        alias = pr.find(qn("w:alias")) if pr is not None else None
        tag = pr.find(qn("w:tag")) if pr is not None else None
        label = (alias.get(qn("w:val")) if alias is not None else None) or (
            tag.get(qn("w:val")) if tag is not None else None
        )
        if label:
            fields.append(Field(f"sdt{n}", "content_control", label))
    return fields


def map_fields(
    fields: list[Field], facts: dict[str, Any], overrides: dict[str, str | None]
) -> None:
    """Associe chaque zone à une donnée vérifiée ; `overrides` : saisies de l'utilisateur."""
    for f in fields:
        if f.id in overrides:
            value = overrides[f.id]
            f.value, f.source = value, "Saisi par l'utilisateur"
            f.status = "manual" if value else "unmapped"
            f.key = f.key or map_key(f.label)
            continue
        f.key = map_key(f.label)
        if f.key is None:
            f.status = "unmapped"
            continue
        if f.key.startswith("company.") and f.section and OTHER_PARTY.search(fold(f.section)):
            # Zone d'une autre entreprise : laissée à saisir, jamais remplie avec ce profil
            f.status, f.value, f.source = "unmapped", None, "Autre entreprise : à saisir"
            continue
        if f.key == "never":
            f.status, f.value = "never", None
            continue
        if f.key == "price":
            f.status, f.value, f.source = "missing", None, None
            continue
        value, source = facts.get(f.key, (None, None))
        if value:
            f.value, f.source, f.status = str(value), source, "filled"
        else:
            f.value, f.source, f.status = MARKER.format(LABELS[f.key]), None, "missing"


def _set_paragraph(paragraph: Paragraph, text: str) -> None:
    """Remplace le texte en gardant la mise en forme du premier segment."""
    runs = paragraph.runs
    if runs:
        runs[0].text = text
        for run in runs[1:]:
            run._r.getparent().remove(run._r)
    else:
        paragraph.add_run(text)


def fill(data: bytes, fields: list[Field]) -> FillResult:
    doc = Document(io.BytesIO(data))
    by_id = dict(_paragraphs(doc))
    sdts = list(doc.element.body.iter(qn("w:sdt")))
    written: set[str] = set()
    for f in fields:
        if f.status not in ("filled", "missing", "manual") or not f.value:
            continue
        if f.kind == "content_control":
            sdt = sdts[int(f.id[3:])]
            texts = list(sdt.iter(qn("w:t")))
            if texts:
                texts[0].text = f.value
                for t in texts[1:]:
                    t.text = ""
                written.add(f.id)
            continue
        paragraph = by_id.get(f.id)
        if paragraph is None:
            continue
        if f.kind in ("cell", "next_paragraph"):
            _set_paragraph(paragraph, f.value)
        elif f.kind == "leader":
            text = paragraph.text
            match = LEADER.search(text)
            if match is None:
                continue
            _set_paragraph(paragraph, text[: match.start()] + f.value + text[match.end() :])
        elif f.kind == "placeholder":
            if f.original not in paragraph.text:
                continue
            _set_paragraph(paragraph, paragraph.text.replace(f.original, f.value, 1))
        written.add(f.id)
    out = io.BytesIO()
    doc.save(out)
    return FillResult(out.getvalue(), fields, written)


@dataclass
class Check:
    id: str
    label: str
    outcome: str  # passed | failed | not_verifiable | needs_human
    detail: str = ""


@dataclass
class FidelityReport:
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.outcome != "failed" for c in self.checks)


def _structure(doc) -> dict[str, Any]:
    body = doc.element.body
    return {
        "paragraphs": len(list(body.iter(qn("w:p")))),
        "tables": len(list(body.iter(qn("w:tbl")))),
        "rows": len(list(body.iter(qn("w:tr")))),
        "cells": len(list(body.iter(qn("w:tc")))),
        "images": len(list(body.iter(qn("w:drawing")))) + len(list(body.iter(qn("w:pict")))),
        "sections": len(doc.sections),
        "numbering": len(list(body.iter(qn("w:numPr")))),
        "checkboxes": len(list(body.iter(qn("w14:checkbox")))) if "w14" in body.nsmap else 0,
    }


def _sdt_texts(doc) -> list[str]:
    return [
        "".join(t.text or "" for t in sdt.iter(qn("w:t")))
        for sdt in doc.element.body.iter(qn("w:sdt"))
    ]


def check_fidelity(
    original: bytes, filled: bytes, fields: list[Field], written: set[str] | None = None
) -> FidelityReport:
    """`written` : zones que `fill` dit avoir écrites ; une zone à remplir absente de
    cet ensemble fait échouer le contrôle (jamais « rempli » sans écriture)."""
    a, b = Document(io.BytesIO(original)), Document(io.BytesIO(filled))
    report = FidelityReport()
    sa, sb = _structure(a), _structure(b)
    report.checks.append(
        Check(
            "structure",
            "Structure conservée (paragraphes, tableaux, lignes, cellules, images, sections)",
            "passed" if sa == sb else "failed",
            "" if sa == sb else f"original {sa} / rempli {sb}",
        )
    )
    pa, pb = _paragraphs(a), _paragraphs(b)
    targets = {f.id for f in fields if f.status in ("filled", "missing", "manual") and f.value}
    style_diff, text_diff = [], []
    for (ida, para_a), (_idb, para_b) in zip(pa, pb, strict=False):
        style_a = para_a.style.name if para_a.style is not None else None
        style_b = para_b.style.name if para_b.style is not None else None
        if style_a != style_b:
            style_diff.append(ida)
        if ida not in targets and para_a.text != para_b.text:
            text_diff.append(ida)
    # Contrôles de contenu : leur texte n'est pas parcouru par _paragraphs
    sdt_a, sdt_b = _sdt_texts(a), _sdt_texts(b)
    for n, (ta, tb) in enumerate(zip(sdt_a, sdt_b, strict=False)):
        if f"sdt{n}" not in targets and ta != tb:
            text_diff.append(f"sdt{n}")
    if len(sdt_a) != len(sdt_b):
        text_diff.append("contrôles de contenu")
    report.checks.append(
        Check(
            "styles",
            "Styles de paragraphe inchangés",
            "passed" if not style_diff and len(pa) == len(pb) else "failed",
            ", ".join(style_diff[:10]),
        )
    )
    report.checks.append(
        Check(
            "untouched_text",
            "Aucun texte modifié en dehors des zones à remplir",
            "passed" if not text_diff else "failed",
            ", ".join(text_diff[:10]),
        )
    )
    # En-têtes et pieds de page (identifiants s<n>h<p> / s<n>f<p>), hors zones à remplir
    header_ids = re.compile(r"^s\d+[hf]\d+$")
    headers_a = [(i, p.text) for i, p in pa if header_ids.match(i) and i not in targets]
    headers_b = [(i, p.text) for i, p in pb if header_ids.match(i) and i not in targets]
    report.checks.append(
        Check(
            "headers",
            "En-têtes et pieds de page inchangés (hors zones à remplir)",
            "passed" if headers_a == headers_b else "failed",
        )
    )
    filled_ids = {f.id: f for f in fields if f.id in targets}
    by_b = dict(pb)
    sdt_b_by_id = {f"sdt{n}": t for n, t in enumerate(sdt_b)}
    missing_writes = []
    for fid, f in filled_ids.items():
        if written is not None and fid not in written:
            missing_writes.append(fid)
        elif f.kind == "content_control":
            if f.value not in sdt_b_by_id.get(fid, ""):
                missing_writes.append(fid)
        elif fid not in by_b or f.value not in by_b[fid].text:
            missing_writes.append(fid)
    report.checks.append(
        Check(
            "writes",
            "Chaque valeur est écrite dans sa zone",
            "passed" if not missing_writes else "failed",
            ", ".join(missing_writes[:10]),
        )
    )
    report.checks.append(
        Check(
            "visual",
            "Rendu visuel identique à l'original (polices, sauts de page)",
            "needs_human",
            "Comparer l'aperçu PDF de l'original et du document rempli.",
        )
    )
    return report
