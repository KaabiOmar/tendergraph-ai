"""Routes du Bid Assistant, partie analyse : dossiers, documents, exigences, matrice."""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import bid_generation as gen
from backend.app import bid_schemas as bs
from backend.app import bid_service as svc
from backend.app.auth import AuthContext, audit
from backend.app.deps import current_auth, get_session, writer_auth
from backend.app.schemas import TenderSummary
from bid_assistant.templates import registry as template_registry
from bid_assistant.validation import validation_engine as ve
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


# --- production des pièces ---------------------------------------------------------------


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except svc.BidError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="fichier introuvable") from exc


def _generated_out(db: Session, doc) -> bs.GeneratedOut:
    return bs.GeneratedOut(
        id=doc.id,
        piece=doc.piece,
        name=doc.name,
        mode=doc.mode,
        template_ref=doc.template_ref,
        format=doc.format,
        status=doc.status,
        current_version=doc.current_version,
        page_count=doc.page_count,
        sections=[bs.SectionOut(**s) for s in doc.sections],
        mapping=doc.mapping,
        fidelity=[bs.FidelityCheckOut(**c) for c in doc.fidelity],
        remaining=ve._markers(doc),
        versions=[bs.VersionOut.model_validate(v) for v in gen.versions(db, doc)],
        validated_at=doc.validated_at,
    )


@router.get("/applications/{application_id}/templates", response_model=bs.TemplatesOut)
def templates(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> bs.TemplatesOut:
    """Pour chaque pièce à produire : mode retenu (fichier imposé, plan imposé, trame,
    bloqué), source de l'obligation, et bibliothèque des trames TenderGraph."""
    app = _app(db, auth, application_id)
    docs = gen.documents(db, app)
    pieces = []
    for r in gen.resolutions(db, app):
        doc = docs.get(r.piece)
        pieces.append(
            bs.PieceOut(
                piece=r.piece,
                label=r.label,
                mode=r.mode,  # type: ignore[arg-type]
                reason=r.reason,
                obligation=r.obligation,
                file_id=r.file_id,
                file_name=r.file_name,
                plan=r.plan,
                template_code=r.template_code,
                max_pages=r.max_pages,
                document_id=doc.id if doc else None,
                document_status=doc.status if doc else None,
                document_version=doc.current_version if doc else None,
            )
        )
    library = [
        bs.TemplateInfo(
            code=t.code,
            version=t.version,
            title=t.title,
            description=t.description,
            sections=[s.title for s in t.sections],
        )
        for t in template_registry.TEMPLATES.values()
    ]
    return bs.TemplatesOut(pieces=pieces, library=library)


@router.post("/applications/{application_id}/generate", response_model=bs.GeneratedOut)
def generate(
    application_id: uuid.UUID,
    body: bs.GenerateRequest,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.GeneratedOut:
    """Produit (ou met à jour) une pièce. Les sections corrigées à la main sont gardées
    sauf `overwrite_human`. `409` si la pièce est bloquée (modèle obligatoire absent)."""
    app = _app(db, auth, application_id)
    doc = _call(
        gen.generate,
        db,
        app,
        body.piece,
        auth.user_id,
        template_code=body.template_code,
        overwrite_human=body.overwrite_human,
    )
    audit(db, "application.generate", organization_id=auth.organization_id,
          user_id=auth.user_id, target=str(doc.id), details={"piece": body.piece, "mode": doc.mode})  # fmt: skip
    return _generated_out(db, doc)


@router.get("/applications/{application_id}/generation-status")
def generation_status(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    app = _app(db, auth, application_id)
    return {
        "status": app.status,
        "documents": {
            piece: {"status": d.status, "version": d.current_version, "mode": d.mode}
            for piece, d in gen.documents(db, app).items()
        },
    }


@router.get(
    "/applications/{application_id}/generated-documents",
    response_model=list[bs.GeneratedOut],
)
def generated_documents(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> list[bs.GeneratedOut]:
    app = _app(db, auth, application_id)
    return [_generated_out(db, d) for d in gen.documents(db, app).values()]


@router.patch(
    "/applications/{application_id}/generated-documents/{document_id}",
    response_model=bs.GeneratedOut,
)
def update_generated(
    application_id: uuid.UUID,
    document_id: uuid.UUID,
    body: bs.GeneratedPatch,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.GeneratedOut:
    """Corrections (sections ; zones et prix d'un fichier imposé) -> nouvelle version ;
    `status: validated` : validation humaine (refusée s'il reste des champs à compléter
    ou si un contrôle de fidélité échoue)."""
    app = _app(db, auth, application_id)
    doc = _call(gen.document, db, app, document_id)
    if body.sections or body.values is not None:
        doc = _call(
            gen.edit,
            db,
            app,
            doc,
            auth.user_id,
            sections=[s.model_dump() for s in body.sections or []],
            values=body.values,
        )
    if body.status == "validated":
        doc = _call(gen.validate_document, db, app, doc, auth.user_id)
        audit(db, "application.validate_document", organization_id=auth.organization_id,
              user_id=auth.user_id, target=str(doc.id))  # fmt: skip
    elif body.status == "draft":
        doc.status, doc.validated_at = "draft", None
    db.flush()
    return _generated_out(db, doc)


@router.patch(
    "/applications/{application_id}/templates/{document_id}/mapping",
    response_model=bs.GeneratedOut,
)
def update_mapping(
    application_id: uuid.UUID,
    document_id: uuid.UUID,
    values: dict[str, str | float | None],
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.GeneratedOut:
    """Correction des valeurs des zones d'un fichier imposé (alias de la route précédente)."""
    app = _app(db, auth, application_id)
    doc = _call(gen.document, db, app, document_id)
    return _generated_out(db, _call(gen.edit, db, app, doc, auth.user_id, values=values))


@router.get("/applications/{application_id}/generated-documents/{document_id}/content")
def generated_content(
    application_id: uuid.UUID,
    document_id: uuid.UUID,
    version: int | None = None,
    pdf: bool = False,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> Response:
    """Fichier produit (version courante ou `version`), ou son aperçu PDF (`pdf=true`)."""
    from bid_assistant.rendering.docx_renderer import to_pdf

    app = _app(db, auth, application_id)
    doc = _call(gen.document, db, app, document_id)
    data = _call(gen.content, db, doc, version)
    ext = doc.format.lower()
    media = gen.DOCX if ext == "docx" else gen.XLSX
    if pdf:
        try:
            converted = to_pdf(data, f".{ext}")
        except gen.CONVERSION_ERRORS as exc:
            gen.log.warning(
                "aperçu PDF impossible : %s %s", exc, (getattr(exc, "stderr", b"") or b"")[:500]
            )
            raise HTTPException(
                status_code=502, detail="conversion PDF en échec (LibreOffice)"
            ) from exc
        if converted is None:
            raise HTTPException(
                status_code=501, detail="aperçu PDF indisponible (LibreOffice absent)"
            )
        data, ext, media = converted, "pdf", "application/pdf"
    name = f"{doc.piece}_v{version or doc.current_version}.{ext}"
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": private_files.content_disposition(name),
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/applications/{application_id}/validate", response_model=bs.ChecksOut)
def validate_application(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> bs.ChecksOut:
    """Contrôles avant export : réussis, échoués, non vérifiables, à valider par vous."""
    app = _app(db, auth, application_id)
    results = gen.checks(db, app)
    summary = ve.summary(results)
    return bs.ChecksOut(
        checks=[bs.CheckOut(**c.__dict__) for c in results],
        summary=summary,
        ready=summary["blocking"] == 0,
    )


def _export_out(export, user_id: uuid.UUID, application_id: uuid.UUID) -> bs.ExportOut:
    token = gen.sign(export.id, user_id)
    return bs.ExportOut(
        id=export.id,
        kind=export.kind,
        draft=export.draft,
        filename=export.filename,
        size_bytes=export.size_bytes,
        sha256=export.sha256,
        manifest=export.manifest,
        checks=export.checks,
        created_at=export.created_at,
        download_url=f"/api/v1/applications/{application_id}/download/{export.id}?token={token}",
    )


@router.post("/applications/{application_id}/export", response_model=bs.ExportOut, status_code=201)
def export(
    application_id: uuid.UUID,
    body: bs.ExportRequest,
    auth: AuthContext = Depends(writer_auth),
    db: Session = Depends(get_session),
) -> bs.ExportOut:
    """Archive ZIP : `submission` (pièces à déposer, validées) ou `internal` (pièces,
    DCE, matrice, contrôles, sources, historique). `409` si un contrôle bloque un
    export « prêt au dépôt » ; `draft: true` produit un brouillon identifié."""
    app = _app(db, auth, application_id)
    row = _call(gen.export, db, app, body.kind, body.draft, auth.user_id)
    audit(db, "application.export", organization_id=auth.organization_id,
          user_id=auth.user_id, target=str(row.id), details={"kind": body.kind, "draft": row.draft})  # fmt: skip
    db.flush()
    db.refresh(row)
    return _export_out(row, auth.user_id, app.id)


@router.get("/applications/{application_id}/exports", response_model=list[bs.ExportOut])
def list_exports(
    application_id: uuid.UUID,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> list[bs.ExportOut]:
    app = _app(db, auth, application_id)
    return [_export_out(e, auth.user_id, app.id) for e in gen.exports(db, app)]


@router.get("/applications/{application_id}/download/{export_id}")
def download(
    application_id: uuid.UUID,
    export_id: uuid.UUID,
    token: str,
    auth: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
) -> Response:
    """Téléchargement d'un export : session de l'organisation ET lien signé non expiré."""
    app = _app(db, auth, application_id)
    row = next((e for e in gen.exports(db, app) if e.id == export_id), None)
    if row is None:
        raise HTTPException(status_code=404, detail="export introuvable")
    if not gen.verify(export_id, auth.user_id, token):
        raise HTTPException(status_code=403, detail="lien de téléchargement expiré ou invalide")
    return Response(
        content=private_files.read(row.storage_key),
        media_type="application/zip",
        headers={
            "Content-Disposition": private_files.content_disposition(row.filename),
            "Cache-Control": "private, no-store",
        },
    )
