"""Extraction du texte des documents de consultation, avec page et section.

Chaque bloc garde sa position (page pour un PDF, titre de section pour un DOCX,
feuille pour un XLSX) : c'est ce qui permet de citer la source d'une exigence.
Le contenu est une donnée non fiable : il n'est jamais interprété comme une
instruction. Un document illisible, protégé ou scanné est signalé, jamais ignoré
en silence.
"""

from __future__ import annotations

import io
import re
import zipfile

from bid_assistant.interfaces import ParsedBlock, ParsedDocument
from bid_assistant.schemas.common import FileFormat

MIN_CHARS_PER_PAGE = 40  # en dessous : probablement scanné (OCR requis)
_SPACES = re.compile("[ \t\u00a0\u202f]+")  # espaces, insécables comprises
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def sniff_format(data: bytes, filename: str) -> FileFormat:
    """Format lu dans les octets ; l'extension ne sert qu'à départager les ZIP Office."""
    if data.startswith(b"%PDF-"):
        return FileFormat.PDF
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and filename.lower().endswith(".doc"):
        return FileFormat.DOC  # conteneur OLE (Word 97-2003)
    if data.startswith(b"PK\x03\x04") or data.startswith(b"PK\x05\x06"):
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except zipfile.BadZipFile:
            return FileFormat.OTHER
        if "word/document.xml" in names:
            return FileFormat.DOCX
        if "xl/workbook.xml" in names:
            return FileFormat.XLSX
        return FileFormat.ZIP
    if filename.lower().endswith((".txt", ".csv", ".md")):
        try:
            data[:4096].decode("utf-8")
            return FileFormat.TXT
        except UnicodeDecodeError:
            return FileFormat.TXT if b"\x00" not in data[:4096] else FileFormat.OTHER
    return FileFormat.OTHER


def content_type(fmt: FileFormat) -> str:
    return {
        FileFormat.PDF: "application/pdf",
        FileFormat.DOCX: _DOCX_MIME,
        FileFormat.DOC: "application/msword",
        FileFormat.XLSX: _XLSX_MIME,
        FileFormat.TXT: "text/plain; charset=utf-8",
        FileFormat.ZIP: "application/zip",
    }.get(fmt, "application/octet-stream")


def _clean(text: str) -> str:
    lines = [_SPACES.sub(" ", line).strip() for line in text.replace("\r", "\n").split("\n")]
    return "\n".join(line for line in lines if line)


def parse_pdf(data: bytes, document_id: str, file_name: str) -> ParsedDocument:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    issues: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            return ParsedDocument(
                document_id=document_id,
                file_name=file_name,
                format=FileFormat.PDF,
                readable=False,
                issues=["PDF protégé par mot de passe : contenu non exploitable"],
            )
        blocks = []
        for number, page in enumerate(reader.pages, start=1):
            try:
                text = _clean(page.extract_text() or "")
            except Exception:  # page corrompue : signalée, les autres sont gardées
                issues.append(f"page {number} illisible")
                continue
            if text:
                blocks.append(ParsedBlock(text=text, page=number))
        pages = len(reader.pages)
    except PdfReadError as exc:
        return ParsedDocument(
            document_id=document_id,
            file_name=file_name,
            format=FileFormat.PDF,
            readable=False,
            issues=[f"PDF illisible : {exc}"],
        )
    chars = sum(len(b.text) for b in blocks)
    if pages and chars < MIN_CHARS_PER_PAGE * pages:
        issues.append(
            "PDF probablement scanné (peu ou pas de texte) : OCR requis, non disponible sur "
            "cette installation (ADR-0009, Tesseract absent)"
        )
    return ParsedDocument(
        document_id=document_id,
        file_name=file_name,
        format=FileFormat.PDF,
        blocks=blocks,
        readable=chars >= MIN_CHARS_PER_PAGE * max(pages, 1),
        issues=issues,
    )


def parse_docx(data: bytes, document_id: str, file_name: str) -> ParsedDocument:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    blocks: list[ParsedBlock] = []
    section: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            blocks.append(ParsedBlock(text="\n".join(buffer), section=section))
            buffer.clear()

    for element in doc.element.body.iterchildren():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(element, doc)
            text = _clean(paragraph.text)
            if not text:
                continue
            style = (paragraph.style.name or "").lower() if paragraph.style is not None else ""
            if style.startswith(("heading", "titre")) or style == "title":
                flush()
                section = text[:200]
            buffer.append(text)
        elif tag == "tbl":
            flush()
            rows = []
            for row in Table(element, doc).rows:
                cells = []
                for cell in row.cells:
                    value = _clean(cell.text)
                    if value and (not cells or cells[-1] != value):  # cellules fusionnées
                        cells.append(value)
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append(ParsedBlock(text="\n".join(rows), section=section, is_table=True))
    flush()
    return ParsedDocument(
        document_id=document_id,
        file_name=file_name,
        format=FileFormat.DOCX,
        blocks=blocks,
        readable=bool(blocks),
        issues=[] if blocks else ["document Word sans texte"],
    )


def parse_xlsx(data: bytes, document_id: str, file_name: str) -> ParsedDocument:
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), data_only=False, read_only=True)
    blocks: list[ParsedBlock] = []
    formulas = 0
    for sheet in workbook.worksheets:
        rows = []
        for row in sheet.iter_rows(values_only=True):
            values = []
            for value in row:
                if value is None:
                    continue
                if isinstance(value, str) and value.startswith("="):
                    formulas += 1
                    continue
                values.append(_SPACES.sub(" ", str(value)).strip())
            if values:
                rows.append(" | ".join(values))
        if rows:
            blocks.append(ParsedBlock(text="\n".join(rows), section=sheet.title, is_table=True))
    workbook.close()
    issues = [f"{formulas} formule(s) présente(s) : à préserver"] if formulas else []
    return ParsedDocument(
        document_id=document_id,
        file_name=file_name,
        format=FileFormat.XLSX,
        blocks=blocks,
        readable=bool(blocks),
        issues=issues,
    )


def parse_txt(data: bytes, document_id: str, file_name: str) -> ParsedDocument:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    text = _clean(text)
    return ParsedDocument(
        document_id=document_id,
        file_name=file_name,
        format=FileFormat.TXT,
        blocks=[ParsedBlock(text=text)] if text else [],
        readable=bool(text),
    )


def parse_doc(data: bytes, document_id: str, file_name: str) -> ParsedDocument:
    from bid_assistant.rendering.docx_renderer import doc_to_docx

    converted = doc_to_docx(data)
    if converted is None:
        return ParsedDocument(
            document_id=document_id,
            file_name=file_name,
            format=FileFormat.DOC,
            readable=False,
            issues=["document Word 97-2003 : LibreOffice requis pour le lire"],
        )
    parsed = parse_docx(converted, document_id, file_name)
    return parsed.model_copy(
        update={
            "format": FileFormat.DOC,
            "issues": [*parsed.issues, "lu après conversion .doc -> .docx (LibreOffice)"],
        }
    )


def parse(data: bytes, document_id: str, file_name: str) -> ParsedDocument:
    fmt = sniff_format(data, file_name)
    parser = {
        FileFormat.PDF: parse_pdf,
        FileFormat.DOCX: parse_docx,
        FileFormat.DOC: parse_doc,
        FileFormat.XLSX: parse_xlsx,
        FileFormat.TXT: parse_txt,
    }.get(fmt)
    if parser is None:
        return ParsedDocument(
            document_id=document_id,
            file_name=file_name,
            format=fmt,
            readable=False,
            issues=["format non pris en charge (PDF, DOCX, DOC, XLSX, TXT, ZIP)"],
        )
    try:
        return parser(data, document_id, file_name)
    except Exception as exc:  # fichier corrompu : signalé, jamais une erreur 500
        return ParsedDocument(
            document_id=document_id,
            file_name=file_name,
            format=fmt,
            readable=False,
            issues=[f"fichier illisible : {type(exc).__name__}"],
        )
