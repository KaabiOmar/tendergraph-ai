"""Construction d'un document Word modifiable (modes « plan imposé » et « trame »).

Les titres des parties sont repris **à l'identique** (numérotation comprise) ;
les champs « [À COMPLÉTER : ...] » sont surlignés pour ne pas passer inaperçus.
Le nombre de pages est mesuré sur la conversion PDF (LibreOffice), seule façon
fiable de vérifier une limite de pages.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

MARKER_PREFIX = "[À COMPLÉTER"


@dataclass
class Cover:
    document_title: str
    tender_title: str
    buyer: str | None
    reference: str | None
    company: str


@dataclass
class RenderSection:
    number: str | None
    title: str
    content: str


def _page_number_footer(doc) -> None:
    paragraph = doc.sections[0].footer.paragraphs[0]
    paragraph.text = "Page "
    run = paragraph.add_run()
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind:
            element = OxmlElement("w:fldChar")
            element.set(qn("w:fldCharType"), kind)
        else:
            element = OxmlElement("w:instrText")
            element.set(qn("xml:space"), "preserve")
            element.text = text
        run._r.append(element)


def _write_line(doc, line: str) -> None:
    if line.startswith("• "):
        paragraph = doc.add_paragraph(style="List Bullet")
        line = line[2:]
    else:
        paragraph = doc.add_paragraph()
    rest = line
    while MARKER_PREFIX in rest:
        before, _, after = rest.partition(MARKER_PREFIX)
        if before:
            paragraph.add_run(before)
        end = after.find("]")
        marker = MARKER_PREFIX + (after[: end + 1] if end >= 0 else after)
        run = paragraph.add_run(marker)
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        run.bold = True
        rest = after[end + 1 :] if end >= 0 else ""
    if rest:
        paragraph.add_run(rest)


def render(cover: Cover, sections: list[RenderSection]) -> bytes:
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(cover.document_title, level=0)
    doc.add_paragraph(cover.tender_title).runs[0].bold = True
    details = [f"Candidat : {cover.company}"]
    if cover.buyer:
        details.append(f"Acheteur : {cover.buyer}")
    if cover.reference:
        details.append(f"Référence de l'avis : {cover.reference}")
    for line in details:
        doc.add_paragraph(line)
    doc.add_page_break()
    for section in sections:
        heading = f"{section.number} {section.title}".strip() if section.number else section.title
        doc.add_heading(heading, level=1)
        for line in section.content.splitlines():
            if line.strip():
                _write_line(doc, line)
    _page_number_footer(doc)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def soffice() -> str | None:
    return os.getenv("SOFFICE_BIN") or shutil.which("soffice") or shutil.which("libreoffice")


def convert(data: bytes, suffix: str, target: str, timeout: int = 90) -> bytes | None:
    """Conversion par LibreOffice sans interface (`target` : pdf, docx...). None si
    LibreOffice est absent ou si la conversion ne produit rien."""
    binary = soffice()
    if binary is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / f"document{suffix}"
        source.write_bytes(data)
        profile = Path(tmp) / "profile"  # profil isolé : pas d'interférence avec une session
        subprocess.run(  # noqa: S603 — binaire LibreOffice, arguments fixes
            [
                binary,
                f"-env:UserInstallation=file://{profile}",
                "--headless",
                "--convert-to",
                target,
                "--outdir",
                tmp,
                str(source),
            ],
            check=True,
            capture_output=True,
            timeout=timeout,
        )
        produced = source.with_suffix(f".{target.split(':')[0]}")
        return produced.read_bytes() if produced.exists() else None


def to_pdf(data: bytes, suffix: str = ".docx", timeout: int = 90) -> bytes | None:
    return convert(data, suffix, "pdf", timeout)


def doc_to_docx(data: bytes) -> bytes | None:
    """Word 97-2003 -> DOCX (copie de travail ; l'original .doc reste conservé)."""
    return convert(data, ".doc", "docx:MS Word 2007 XML")


def page_count(data: bytes, suffix: str = ".docx") -> int | None:
    from pypdf import PdfReader

    pdf = to_pdf(data, suffix)
    return len(PdfReader(io.BytesIO(pdf)).pages) if pdf else None
