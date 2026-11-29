"""Routes du Bid Assistant, partie analyse : dossiers, documents, exigences, matrice."""

from __future__ import annotations

import uuid
from collections import Counter
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import bid_schemas as bs
from backend.app import bid_service as svc
from backend.app.auth import AuthContext, audit
from backend.app.deps import current_auth, get_session, writer_auth
from backend.app.schemas import TenderSummary
from storage import private_files
from storage.database.models import Application, Tender

_PROBLEM = {"content": {"application/problem+json": {}}}
router = APIRouter(
    prefix="/api/v1",
    tags=["bid-assistant"],
    responses={401: _PROBLEM, 403: _PROBLEM, 404: _PROBLEM, 409: _PROBLEM, 422: _PROBLEM},
)
MAX_FILES_PER_UPLOAD = 50


def _app(db: Session, auth: AuthContext, application_id: uuid.UUID) -> Application:
    try:
        return svc.get(db, auth.organization_id, application_id)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


def _out(db: Session, app: Application) -> bs.ApplicationOut:
    tender = db.get(Tender, app.tender_id)
    return bs.ApplicationOut(
        id=app.id,
        status=app.status,
        tender=TenderSummary.model_validate(tender),
        analyzed_at=app.analyzed_at,
        analysis_method=app.analysis_method,
        created_at=app.created_at,
        updated_at=app.updated_at,
        **svc.counts(db, app),
    )


@router.post("/applications", response_model=bs.ApplicationOut, status_code=201)
def create_application(
    body: bs.ApplicationCreate,
    response: Response,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.ApplicationOut:
    """Crée le dossier de candidature d'un appel d'offres (un seul par organisation :
    `200` et le dossier existant s'il y en a déjà un)."""
    try:
        app, created = svc.create(db, auth.organization_id, auth.user_id, body.tender_id)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    if not created:
        response.status_code = 200
    else:
        audit(db, "application.create", organization_id=auth.organization_id,
              user_id=auth.user_id, target=str(app.id))  # fmt: skip
    db.flush()
    db.refresh(app)
    return _out(db, app)


@router.get("/applications", response_model=bs.ApplicationPage)
def list_applications(
    auth: AuthContext = Depends(current_auth), db: Session = Depends(get_session)
) -> bs.ApplicationPage:
    apps = db.scalars(
        select(Application)
        .where(Application.organization_id == auth.organization_id)
        .order_by(Application.updated_at.desc())
    ).all()
    return bs.ApplicationPage(items=[_out(db, a) for a in apps])


@router.get("/applications/{application_id}", response_model=bs.ApplicationOut)
def get_application(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> bs.ApplicationOut:
    return _out(db, _app(db, auth, application_id))


# --- documents de la consultation --------------------------------------------------------


@router.post(
    "/applications/{application_id}/documents", response_model=bs.ImportOut, status_code=201
)
async def upload_documents(
    application_id: uuid.UUID,
    files: list[UploadFile] = File(...),
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.ImportOut:
    """Importe des fichiers du DCE (PDF, DOCX, XLSX, TXT) ou une archive ZIP ; chaque
    fichier est conservé tel quel, lu, et classé (type proposé, à confirmer)."""
    app = _app(db, auth, application_id)
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(status_code=422, detail=f"{MAX_FILES_PER_UPLOAD} fichiers au plus")
    uploads = []
    for upload in files:
        data = await upload.read(svc.MAX_UPLOAD_BYTES + 1)
        uploads.append((upload.filename or "document", data))
    result = svc.import_files(db, app, auth.user_id, uploads)
    audit(
        db,
        "application.import",
        organization_id=auth.organization_id,
        user_id=auth.user_id,
        target=str(app.id),
        details={"files": len(result.files), "skipped": len(result.skipped)},
    )
    return bs.ImportOut(
        files=[bs.FileOut.model_validate(f) for f in result.files],
        duplicates=result.duplicates,
        skipped=result.skipped,
    )


@router.get("/applications/{application_id}/documents", response_model=list[bs.FileOut])
def list_documents(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> list[bs.FileOut]:
    app = _app(db, auth, application_id)
    return [bs.FileOut.model_validate(f) for f in svc.files(db, app)]


@router.patch("/applications/{application_id}/documents/{file_id}", response_model=bs.FileOut)
def classify_document(
    application_id: uuid.UUID,
    file_id: uuid.UUID,
    body: bs.FilePatch,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.FileOut:
    """Correction du type de pièce par l'utilisateur (méthode « human », confiance 1)."""
    app = _app(db, auth, application_id)
    try:
        row = svc.file(db, app, file_id)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    row.doc_type, row.doc_type_confidence, row.doc_type_method = body.doc_type, 1.0, "human"
    db.flush()
    return bs.FileOut.model_validate(row)


@router.get("/applications/{application_id}/documents/{file_id}/content")
def download_document(
    application_id: uuid.UUID,
    file_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> Response:
    app = _app(db, auth, application_id)
    try:
        row = svc.file(db, app, file_id)
        content = private_files.read(row.storage_key)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="fichier introuvable") from exc
    return Response(
        content=content,
        media_type=row.content_type,
        headers={
            "Content-Disposition": private_files.content_disposition(row.filename),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/applications/{application_id}/documents/{file_id}", status_code=204)
def delete_document(
    application_id: uuid.UUID,
    file_id: uuid.UUID,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> Response:
    app = _app(db, auth, application_id)
    try:
        row = svc.file(db, app, file_id)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    key = row.storage_key
    db.delete(row)
    db.commit()  # le fichier n'est supprimé qu'une fois la ligne supprimée
    private_files.delete(key)
    return Response(status_code=204)


# --- exigences ---------------------------------------------------------------------------


@router.post("/applications/{application_id}/analyze", response_model=bs.AnalyzeOut)
def analyze(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.AnalyzeOut:
    """Extrait les exigences (règles). Ce qui a été validé ou modifié à la main est gardé."""
    app = _app(db, auth, application_id)
    try:
        result = svc.analyze(db, app)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    audit(db, "application.analyze", organization_id=auth.organization_id,
          user_id=auth.user_id, target=str(app.id), details=result)  # fmt: skip
    return bs.AnalyzeOut(status=app.status, **result)


@router.get("/applications/{application_id}/requirements", response_model=list[bs.RequirementOut])
def list_requirements(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> list[bs.RequirementOut]:
    app = _app(db, auth, application_id)
    return [bs.RequirementOut.model_validate(r) for r in svc.requirements(db, app)]


@router.post(
    "/applications/{application_id}/requirements",
    response_model=bs.RequirementOut,
    status_code=201,
)
def create_requirement(
    application_id: uuid.UUID,
    body: bs.RequirementCreate,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.RequirementOut:
    """Exigence saisie par l'utilisateur (oubliée par l'extraction automatique)."""
    app = _app(db, auth, application_id)
    row = svc.add_manual(db, app, **body.model_dump())
    return bs.RequirementOut.model_validate(row)


@router.patch(
    "/applications/{application_id}/requirements/{requirement_id}",
    response_model=bs.RequirementOut,
)
def update_requirement(
    application_id: uuid.UUID,
    requirement_id: uuid.UUID,
    body: bs.RequirementPatch,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.RequirementOut:
    """Validation, correction, rejet ou changement de statut par l'utilisateur."""
    app = _app(db, auth, application_id)
    try:
        row = svc.requirement(db, app, requirement_id)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    changes = body.model_dump(exclude_unset=True)
    if "description" in changes or "mandatory" in changes:
        row.edited = True
    for key, value in changes.items():
        setattr(row, key, value)
    db.flush()
    return bs.RequirementOut.model_validate(row)


# --- matrice de conformité ---------------------------------------------------------------


def _matrix(db: Session, app: Application) -> bs.MatrixOut:
    rows = svc.matrix(db, app)
    summary = Counter(r.status for r in rows)
    blocking = sum(
        1
        for r in rows
        if r.requirement.mandatory
        and r.status in ("missing_document", "to_complete")
        and r.requirement.kind == "piece"
    )
    return bs.MatrixOut(
        rows=[
            bs.MatrixRowOut(
                requirement=bs.RequirementOut.model_validate(r.requirement),
                status=r.status,  # type: ignore[arg-type]
                suggested_status=r.suggested_status,  # type: ignore[arg-type]
                evidence=r.evidence,
            )
            for r in rows
        ],
        summary=dict(summary),
        blocking=blocking,
    )


@router.get("/applications/{application_id}/compliance", response_model=bs.MatrixOut)
def compliance(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> bs.MatrixOut:
    return _matrix(db, _app(db, auth, application_id))


@router.get("/applications/{application_id}/compliance.xlsx")
def compliance_xlsx(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> Response:
    app = _app(db, auth, application_id)
    tender = db.get(Tender, app.tender_id)
    content = svc.matrix_xlsx(svc.matrix(db, app), tender.title if tender else "")
    name = f"matrice_conformite_{(tender.source_id if tender else app.id)}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{quote(name)}"',
            "Cache-Control": "private, no-store",
        },
    )
