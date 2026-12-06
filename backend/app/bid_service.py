"""Bid Assistant, partie analyse (§9.2 à §9.6) : dossier, import du DCE, exigences, matrice.

Toutes les lectures et écritures sont filtrées par organisation. Les fichiers
d'origine sont conservés tels quels (empreinte SHA-256) dans le stockage privé.
"""

from __future__ import annotations

import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from bid_assistant.analysis import document_classifier, requirement_extractor
from bid_assistant.compliance import compliance_matrix as cm
from bid_assistant.ingestion import archive_handler, parsers
from bid_assistant.interfaces import ParsedBlock, ParsedDocument
from bid_assistant.schemas.application import ApplicationStatus as S
from bid_assistant.schemas.application import can_transition
from bid_assistant.schemas.common import FileFormat
from storage import private_files
from storage.database.models import (
    Application,
    ApplicationFile,
    Company,
    CompanyDocument,
    DocumentBlock,
    GeneratedDocument,
    SavedOpportunity,
    Tender,
    TenderRequirement,
)

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
NAMESPACE = "tender-documents"


class BidError(ValueError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def move(app: Application, target: S) -> None:
    """Transition du workflow si elle est permise depuis l'état courant (sinon inchangé)."""
    if app.status != target and can_transition(S(app.status), target):
        app.status = target.value


# --- dossier -----------------------------------------------------------------------------


def get(session: Session, org: uuid.UUID, application_id: uuid.UUID) -> Application:
    app = session.scalar(
        select(Application).where(
            Application.id == application_id, Application.organization_id == org
        )
    )
    if app is None:
        raise BidError(404, "dossier introuvable")
    return app


def create(
    session: Session, org: uuid.UUID, user_id: uuid.UUID, tender_id: uuid.UUID
) -> tuple[Application, bool]:
    """Un dossier par appel d'offres et par organisation (idempotent)."""
    existing = session.scalar(
        select(Application).where(
            Application.organization_id == org, Application.tender_id == tender_id
        )
    )
    if existing is not None:
        return existing, False
    if session.get(Tender, tender_id) is None:
        raise BidError(404, "appel d'offres introuvable")
    company = session.scalar(
        select(Company).where(Company.organization_id == org).order_by(Company.created_at)
    )
    if company is None:
        raise BidError(409, "aucune entreprise pour cette organisation")
    app = Application(
        organization_id=org,
        company_id=company.id,
        tender_id=tender_id,
        status=S.CREATED.value,
        created_by=user_id,
    )
    session.add(app)
    # Le pipeline commercial suit : l'opportunité passe « candidature en préparation »
    stmt = insert(SavedOpportunity).values(
        organization_id=org, tender_id=tender_id, status="preparing"
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["organization_id", "tender_id"], set_={"status": "preparing"}
        )
    )
    session.flush()
    return app, True


# --- import ------------------------------------------------------------------------------


@dataclass
class ImportResult:
    files: list[ApplicationFile] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _safe_name(name: str) -> str:
    base = private_files.safe_display_name(name)
    return re.sub(r"[\x00-\x1f]", "", base)[:255] or "document"


def import_files(
    session: Session,
    app: Application,
    user_id: uuid.UUID,
    uploads: list[tuple[str, bytes]],
) -> ImportResult:
    result = ImportResult()
    expanded: list[tuple[str, str | None, bytes]] = []
    for filename, data in uploads:
        if len(data) > MAX_UPLOAD_BYTES:
            result.skipped.append(f"{filename} (plus de {MAX_UPLOAD_BYTES // 2**20} Mo)")
            continue
        if parsers.sniff_format(data, filename) is FileFormat.ZIP:
            try:
                report = archive_handler.extract(data)
            except archive_handler.UnsafeArchiveError as exc:
                result.skipped.append(f"{filename} : archive refusée ({exc})")
                continue
            result.skipped += [f"{filename}/{s}" for s in report.skipped]
            expanded += [
                (f.path.rsplit("/", 1)[-1], f"{filename}/{f.path}", f.data) for f in report.files
            ]
        else:
            expanded.append((filename, None, data))

    for filename, archive_path, data in expanded:
        if not data:
            result.skipped.append(f"{filename} (vide)")
            continue
        name = _safe_name(filename)
        try:
            key, digest = private_files.store(
                data,
                app.organization_id,
                app.id,
                namespace=NAMESPACE,
                max_bytes=MAX_UPLOAD_BYTES,
            )
        except private_files.RejectedFileError as exc:
            result.skipped.append(f"{name} ({exc})")
            continue
        if session.scalar(
            select(ApplicationFile.id).where(
                ApplicationFile.application_id == app.id, ApplicationFile.sha256 == digest
            )
        ):
            result.duplicates.append(name)
            continue
        file_id = uuid.uuid4()
        parsed = parsers.parse(data, str(file_id), name)
        classification = document_classifier.classify(parsed)
        row = ApplicationFile(
            id=file_id,
            organization_id=app.organization_id,
            application_id=app.id,
            filename=name,
            archive_path=archive_path,
            format=parsed.format.value,
            content_type=parsers.content_type(parsed.format),
            size_bytes=len(data),
            sha256=digest,
            storage_key=key,
            readable=parsed.readable,
            issues=list(parsed.issues),
            doc_type=classification.document_type.value,
            doc_type_confidence=classification.confidence,
            doc_type_method=classification.method,
            blocks_count=len(parsed.blocks),
            uploaded_by=user_id,
        )
        session.add(row)
        session.flush()
        for position, block in enumerate(parsed.blocks):
            session.add(
                DocumentBlock(
                    organization_id=app.organization_id,
                    file_id=file_id,
                    position=position,
                    page=block.page,
                    section=block.section,
                    is_table=block.is_table,
                    text=block.text,
                )
            )
        result.files.append(row)
    if result.files:
        # Nouveaux documents (y compris après une analyse) : le dossier repasse par l'analyse
        move(app, S.DOCUMENTS_IMPORTED)
    session.flush()
    return result


def files(session: Session, app: Application) -> list[ApplicationFile]:
    return list(
        session.scalars(
            select(ApplicationFile)
            .where(
                ApplicationFile.application_id == app.id,
                ApplicationFile.organization_id == app.organization_id,
            )
            .order_by(ApplicationFile.created_at, ApplicationFile.filename)
        )
    )


def file(session: Session, app: Application, file_id: uuid.UUID) -> ApplicationFile:
    row = session.scalar(
        select(ApplicationFile).where(
            ApplicationFile.id == file_id,
            ApplicationFile.application_id == app.id,
            ApplicationFile.organization_id == app.organization_id,
        )
    )
    if row is None:
        raise BidError(404, "document introuvable")
    return row


# --- analyse -----------------------------------------------------------------------------


TEMPLATE_DOC_TYPES = {"modele_reponse", "bpu", "dpgf", "dqe", "acte_engagement"}


def parsed_documents(session: Session, app: Application) -> list[ParsedDocument]:
    docs = []
    for f in files(session, app):
        blocks = session.scalars(
            select(DocumentBlock)
            .where(
                DocumentBlock.file_id == f.id, DocumentBlock.organization_id == app.organization_id
            )
            .order_by(DocumentBlock.position)
        ).all()
        docs.append(
            ParsedDocument(
                document_id=str(f.id),
                file_name=f.filename,
                format=FileFormat(f.format),
                readable=f.readable,
                issues=list(f.issues or []),
                blocks=[
                    ParsedBlock(text=b.text, page=b.page, section=b.section, is_table=b.is_table)
                    for b in blocks
                ],
            )
        )
    return docs


def analyze(session: Session, app: Application) -> dict:
    """Extrait les exigences. Les exigences validées, modifiées ou saisies à la main
    sont conservées ; les autres extractions sont remplacées."""
    if not files(session, app):
        raise BidError(409, "importer d'abord les documents de la consultation")
    move(app, S.ANALYZING)
    # Formulaires et bordereaux à remplir : modèles, pas règles de la consultation ;
    # leur texte (« intitulé du lot », « montant HT »…) produirait de fausses exigences
    templates = {str(f.id) for f in files(session, app) if f.doc_type in TEMPLATE_DOC_TYPES}
    found = requirement_extractor.extract(
        [d for d in parsed_documents(session, app) if d.document_id not in templates]
    )
    kept = session.scalars(
        select(TenderRequirement).where(
            TenderRequirement.application_id == app.id,
            TenderRequirement.organization_id == app.organization_id,
            (TenderRequirement.validated | TenderRequirement.edited)
            | (TenderRequirement.method == "human"),
        )
    ).all()
    session.execute(
        delete(TenderRequirement).where(
            TenderRequirement.application_id == app.id,
            TenderRequirement.organization_id == app.organization_id,
            ~TenderRequirement.validated,
            ~TenderRequirement.edited,
            TenderRequirement.method != "human",
        )
    )
    kept_keys = {_key(r.kind, r.expected_document, r.data) for r in kept}
    number = _next_number(session, app)
    added = 0
    for item in found:
        if _key(item.kind, item.expected_document, item.data) in kept_keys:
            continue  # déjà traitée par l'utilisateur
        session.add(
            TenderRequirement(
                organization_id=app.organization_id,
                application_id=app.id,
                code=f"REQ-{number:03d}",
                kind=item.kind,
                category=item.category,
                description=item.description,
                mandatory=item.mandatory,
                expected_document=item.expected_document,
                expected_format=item.expected_format,
                data=item.data,
                source_file_id=uuid.UUID(item.document_id),
                source_name=item.document_name,
                source_page=item.page,
                source_section=item.section,
                excerpt=item.excerpt,
                confidence=item.confidence,
                method=requirement_extractor.METHOD,
                status="identified",
            )
        )
        number += 1
        added += 1
    app.analyzed_at = datetime.now(UTC)
    app.analysis_method = requirement_extractor.METHOD
    move(app, S.REQUIREMENTS_EXTRACTED)
    session.flush()
    return {"extracted": added, "kept": len(kept)}


def _key(kind: str, expected_document: str | None, data: dict | None) -> tuple:
    data = data or {}
    if kind == "piece":
        return ("piece", expected_document)
    if kind == "criterion":
        return ("criterion", (data.get("name") or "").lower())
    if kind == "plan":
        return ("plan", tuple(s.get("title") for s in data.get("sections", [])))
    return ("constraint", data.get("constraint"), str(sorted(data.items())))


def _next_number(session: Session, app: Application) -> int:
    codes = session.scalars(
        select(TenderRequirement.code).where(TenderRequirement.application_id == app.id)
    ).all()
    numbers = [int(c.split("-")[1]) for c in codes if c.startswith("REQ-")]
    return (max(numbers) + 1) if numbers else 1


def requirements(session: Session, app: Application) -> list[TenderRequirement]:
    return list(
        session.scalars(
            select(TenderRequirement)
            .where(
                TenderRequirement.application_id == app.id,
                TenderRequirement.organization_id == app.organization_id,
            )
            .order_by(TenderRequirement.code)
        )
    )


def requirement(session: Session, app: Application, req_id: uuid.UUID) -> TenderRequirement:
    row = session.scalar(
        select(TenderRequirement).where(
            TenderRequirement.id == req_id,
            TenderRequirement.application_id == app.id,
            TenderRequirement.organization_id == app.organization_id,
        )
    )
    if row is None:
        raise BidError(404, "exigence introuvable")
    return row


def add_manual(session: Session, app: Application, **fields) -> TenderRequirement:
    row = TenderRequirement(
        organization_id=app.organization_id,
        application_id=app.id,
        code=f"REQ-{_next_number(session, app):03d}",
        method="human",
        confidence=1.0,
        validated=True,
        status=fields.pop("status", None) or "identified",
        data={},
        **fields,
    )
    session.add(row)
    session.flush()
    return row


# --- matrice -----------------------------------------------------------------------------


def library(session: Session, app: Application) -> list[cm.LibraryDocument]:
    rows = session.scalars(
        select(CompanyDocument).where(
            CompanyDocument.company_id == app.company_id,
            CompanyDocument.organization_id == app.organization_id,
        )
    ).all()
    return [cm.LibraryDocument(d.kind, d.title or d.filename, d.expires_on) for d in rows]


def matrix(session: Session, app: Application, today: date | None = None) -> list[cm.MatrixRow]:
    # Une pièce produite ne compte comme « préparée » qu'une fois validée par l'utilisateur
    prepared = set(
        session.scalars(
            select(GeneratedDocument.piece).where(
                GeneratedDocument.application_id == app.id,
                GeneratedDocument.status == "validated",
            )
        )
    )
    return cm.build(requirements(session, app), library(session, app), prepared, today)


def matrix_xlsx(rows: list[cm.MatrixRow], title: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Matrice de conformité"
    ws.append([f"Matrice de conformité : {title}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(
        [
            "Code",
            "Catégorie",
            "Exigence",
            "Obligatoire",
            "Statut",
            "Justification",
            "Source",
            "Page",
            "Extrait",
            "Validée par l'utilisateur",
        ]
    )
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for row in rows:
        r = row.requirement
        ws.append(
            [
                r.code,
                r.category,
                r.description,
                "Oui" if r.mandatory else "Non",
                cm.STATUS_LABELS.get(row.status, row.status),
                row.evidence,
                r.source_name or "Saisie manuelle",
                r.source_page,
                (r.excerpt or "")[:1000],
                "Oui" if r.validated else "Non",
            ]
        )
    for column, width in zip("ABCDEFGHIJ", (10, 14, 50, 11, 22, 50, 28, 7, 80, 12), strict=True):
        ws.column_dimensions[column].width = width
    for row in ws.iter_rows(min_row=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A3"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def counts(session: Session, app: Application) -> dict[str, int]:
    return {
        "files": session.scalar(
            select(func.count())
            .select_from(ApplicationFile)
            .where(ApplicationFile.application_id == app.id)
        )
        or 0,
        "requirements": session.scalar(
            select(func.count())
            .select_from(TenderRequirement)
            .where(TenderRequirement.application_id == app.id, ~TenderRequirement.rejected)
        )
        or 0,
        "validated": session.scalar(
            select(func.count())
            .select_from(TenderRequirement)
            .where(
                TenderRequirement.application_id == app.id,
                TenderRequirement.validated,
                ~TenderRequirement.rejected,
            )
        )
        or 0,
    }
