"""Bid Assistant, partie production (§9.8 à §9.17) : pièces, versions, contrôles, export.

- `resolutions` : mode retenu pour chaque pièce (fichier imposé, plan, trame, bloqué) ;
- `generate` : produit ou met à jour une pièce, sans jamais écraser une correction
  humaine sans confirmation ;
- `edit` : corrections de l'utilisateur (sections, champs, prix) -> nouvelle version ;
- `validate_document` : validation humaine (refusée tant qu'un champ manque ou qu'un
  contrôle de fidélité échoue) ;
- `checks` / `export` : contrôles avant export, archives « dépôt » et « interne ».
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import os
import secrets
import subprocess
import time
import uuid
import zipfile
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app import bid_service as svc
from bid_assistant.compliance.compliance_matrix import LIBRARY_KIND
from bid_assistant.generation.section_generator import Facts
from bid_assistant.generation.section_generator import generate as write_section
from bid_assistant.rendering import docx_renderer as render
from bid_assistant.schemas.application import ApplicationStatus as S
from bid_assistant.templates import docx_fields, registry, resolver, xlsx_fields
from bid_assistant.validation import validation_engine as ve
from storage import private_files
from storage.database.models import (
    Application,
    ApplicationExport,
    Company,
    CompanyCertification,
    CompanyDocument,
    CompanyLocation,
    CompanyPreference,
    CompanyReference,
    CompanyService,
    DocumentVersion,
    GeneratedDocument,
    Tender,
)

NAMESPACE = "generated-documents"
EXPORTS = "exports"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
LINK_TTL_S = 15 * 60
log = logging.getLogger(__name__)
_SIGNING_KEY = os.getenv("EXPORT_SIGNING_KEY", "").encode()
if not _SIGNING_KEY:
    # Clé propre au processus : les liens signés par un autre processus (plusieurs
    # workers, redémarrage) seront refusés. À fixer hors développement local.
    log.warning("EXPORT_SIGNING_KEY absente : clé de signature temporaire, propre à ce processus")
    _SIGNING_KEY = secrets.token_bytes(32)
CONVERSION_ERRORS = (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError)
SUBMISSION_FOLDER = {
    "dc1": "candidature",
    "dc2": "candidature",
    "dc4": "candidature",
    "kbis": "candidature",
    "attestation_fiscale": "candidature",
    "attestation_sociale": "candidature",
    "assurance": "candidature",
    "certifications": "candidature",
    "acte_engagement": "offre",
    "memoire_technique": "offre",
    "bpu": "offre",
    "dpgf": "offre",
    "dqe": "offre",
}


# --- données vérifiées ---------------------------------------------------------------


def facts(session: Session, app: Application) -> tuple[Facts, dict[str, tuple[Any, str]]]:
    """Données vérifiées pour la rédaction (`Facts`) et pour les formulaires
    (clé -> (valeur, source))."""
    org = app.organization_id
    company = session.get(Company, app.company_id)
    tender = session.get(Tender, app.tender_id)
    hq = session.scalar(
        select(CompanyLocation).where(
            CompanyLocation.company_id == app.company_id,
            CompanyLocation.organization_id == org,
            CompanyLocation.kind == "headquarters",
        )
    )
    services = session.scalars(
        select(CompanyService)
        .where(CompanyService.company_id == app.company_id, CompanyService.organization_id == org)
        .order_by(CompanyService.position)
    ).all()
    refs = session.scalars(
        select(CompanyReference)
        .where(
            CompanyReference.company_id == app.company_id, CompanyReference.organization_id == org
        )
        .order_by(CompanyReference.awarded_on.desc().nulls_last())
    ).all()
    certs = session.scalars(
        select(CompanyCertification).where(
            CompanyCertification.company_id == app.company_id,
            CompanyCertification.organization_id == org,
        )
    ).all()
    address = " ".join(x for x in (hq.postal_code, hq.city) if x) if hq else None
    company_facts = {
        "name": company.name,
        "siren": company.siren,
        "siret": company.siret,
        "size_band": company.size_band,
        "website": company.website,
        "description": company.description,
        "headcount": company.headcount,
        "sectors": list(company.sectors or []),
        "technical_means": company.technical_means,
        "available_from": company.available_from.isoformat() if company.available_from else None,
        "hq_city": hq.city if hq else None,
    }
    tender_facts = {
        "uid": tender.tender_uid,
        "title": tender.title,
        "description": tender.description,
        "buyer": tender.buyer_name,
        "source_id": tender.source_id,
        "deadline_at": tender.deadline_at.strftime("%d/%m/%Y %H:%M")
        if tender.deadline_at
        else None,
    }
    f = Facts(
        company=company_facts,
        services=[
            {
                "id": str(s.id),
                "name": s.name,
                "description": s.description,
                "deliverables": list(s.deliverables or []),
                "technologies": list(s.technologies or []),
            }
            for s in services
        ],
        references=[
            {
                "id": str(r.id),
                "title": r.title,
                "buyer_name": r.buyer_name,
                "awarded_on": r.awarded_on.strftime("%m/%Y") if r.awarded_on else None,
                "origin": r.origin,
                "validated": r.validated,
                "source_url": r.source_url,
            }
            for r in refs
        ],
        certifications=[
            {
                "id": str(c.id),
                "name": c.name,
                "expires_on": c.expires_on.isoformat() if c.expires_on else None,
            }
            for c in certs
            if c.validated
        ],
        tender=tender_facts,
    )
    prov = company.provenance or {}

    def src(field: str) -> str:
        p = prov.get(field) or {}
        return {"sirene": "SIRENE (confirmé)", "declared": "Déclaré par l'entreprise"}.get(
            p.get("source", ""), "Profil de l'entreprise"
        )

    form = {
        "company.name": (company.name, src("name")),
        "company.siret": (company.siret, src("siret")),
        "company.siren": (company.siren, src("siren")),
        "company.naf_code": (company.naf_code, src("naf_code")),
        "company.legal_form": (company.legal_form, src("legal_form")),
        "company.website": (company.website, src("website")),
        "company.headcount": (company.headcount, "Profil : capacité"),
        "company.address": (address, "Siège déclaré ou SIRENE"),
        "tender.title": (tender.title, f"Avis officiel {tender.source_id}"),
        "tender.buyer": (tender.buyer_name, f"Avis officiel {tender.source_id}"),
        "tender.reference": (tender.source_id, f"Avis officiel ({tender.source.upper()})"),
    }
    return f, form


# --- pièces et modes -------------------------------------------------------------------


def documents(session: Session, app: Application) -> dict[str, GeneratedDocument]:
    rows = session.scalars(
        select(GeneratedDocument).where(
            GeneratedDocument.application_id == app.id,
            GeneratedDocument.organization_id == app.organization_id,
        )
    ).all()
    return {d.piece: d for d in rows}


def document(session: Session, app: Application, doc_id: uuid.UUID) -> GeneratedDocument:
    row = session.scalar(
        select(GeneratedDocument).where(
            GeneratedDocument.id == doc_id,
            GeneratedDocument.application_id == app.id,
            GeneratedDocument.organization_id == app.organization_id,
        )
    )
    if row is None:
        raise svc.BidError(404, "pièce introuvable")
    return row


def wanted_pieces(session: Session, app: Application) -> list[str]:
    reqs = [r for r in svc.requirements(session, app) if not r.rejected]
    pieces = [
        r.expected_document
        for r in reqs
        if r.kind == "piece" and r.expected_document in resolver.GENERATED_PIECES
    ]
    if any(r.kind == "plan" and r.expected_document == "memoire_technique" for r in reqs):
        pieces.append("memoire_technique")
    return list(dict.fromkeys(pieces))


def resolutions(session: Session, app: Application) -> list[resolver.Resolution]:
    reqs = svc.requirements(session, app)
    files = svc.files(session, app)
    pref = session.scalar(
        select(CompanyPreference).where(CompanyPreference.company_id == app.company_id)
    )
    existing = documents(session, app)
    out = []
    for piece in wanted_pieces(session, app):
        chosen = existing.get(piece)
        template = (
            chosen.template_ref.split("@")[0]
            if chosen and chosen.mode == "template" and chosen.template_ref
            else None
        )
        out.append(
            resolver.resolve(
                piece,
                reqs,
                files,
                chosen_template=template,
                contract_types=list(pref.contract_types or []) if pref else [],
            )
        )
    return out


# --- production ------------------------------------------------------------------------


def _store(app: Application, data: bytes) -> tuple[str, str]:
    return private_files.store(
        data, app.organization_id, app.id, namespace=NAMESPACE, max_bytes=50 * 1024 * 1024
    )


def _version(
    session: Session,
    app: Application,
    doc: GeneratedDocument,
    data: bytes,
    origin: str,
    user_id: uuid.UUID | None,
    note: str | None = None,
) -> None:
    key, digest = _store(app, data)
    doc.current_version += 1
    doc.storage_key = key
    session.add(
        DocumentVersion(
            organization_id=app.organization_id,
            document_id=doc.id,
            version=doc.current_version,
            origin=origin,
            sections=doc.sections,
            mapping=doc.mapping,
            storage_key=key,
            sha256=digest,
            size_bytes=len(data),
            note=note,
            created_by=user_id,
        )
    )


def _render_sections(session: Session, app: Application, doc: GeneratedDocument) -> bytes:
    tender = session.get(Tender, app.tender_id)
    company = session.get(Company, app.company_id)
    data = render.render(
        render.Cover(
            document_title=doc.name,
            tender_title=tender.title,
            buyer=tender.buyer_name,
            reference=tender.source_id,
            company=company.name,
        ),
        [render.RenderSection(s.get("number"), s["title"], s["content"]) for s in doc.sections],
    )
    doc.page_count = _measure_pages(data, doc.piece)
    return data


def _measure_pages(data: bytes, piece: str) -> int | None:
    """Nombre de pages du PDF converti ; None (contrôle « non vérifiable », bloquant si
    la limite est obligatoire) si LibreOffice est absent ou si la conversion échoue."""
    try:
        return render.page_count(data)
    except CONVERSION_ERRORS as exc:
        stderr = getattr(exc, "stderr", None)
        log.warning("conversion PDF impossible pour %s : %s %s", piece, exc, (stderr or b"")[:500])
        return None
    except Exception:  # PDF illisible par pypdf
        log.exception("nombre de pages illisible pour %s", piece)
        return None


def _original(session: Session, app: Application, file_id: str) -> tuple[bytes, str]:
    row = svc.file(session, app, uuid.UUID(file_id))
    data = private_files.read(row.storage_key)
    if row.format == "DOC":
        converted = render.doc_to_docx(data)
        if converted is None:
            raise svc.BidError(409, "LibreOffice est requis pour remplir un document .doc")
        return converted, "DOCX"
    return data, row.format


def generate(
    session: Session,
    app: Application,
    piece: str,
    user_id: uuid.UUID,
    *,
    template_code: str | None = None,
    overwrite_human: bool = False,
) -> GeneratedDocument:
    if piece not in resolver.GENERATED_PIECES:
        raise svc.BidError(422, "pièce non gérée par l'assistant")
    existing = documents(session, app).get(piece)
    if template_code:
        try:
            registry.get(template_code)
        except KeyError as exc:
            raise svc.BidError(422, f"trame inconnue : {template_code}") from exc
    reqs = svc.requirements(session, app)
    pref = session.scalar(
        select(CompanyPreference).where(CompanyPreference.company_id == app.company_id)
    )
    res = resolver.resolve(
        piece,
        reqs,
        svc.files(session, app),
        chosen_template=template_code
        or (
            existing.template_ref.split("@")[0]
            if existing and existing.mode == "template" and existing.template_ref
            else None
        ),
        contract_types=list(pref.contract_types or []) if pref else [],
    )
    if res.mode == "blocked":
        raise svc.BidError(409, res.reason)
    svc.move(app, S.READY_FOR_GENERATION)
    svc.move(app, S.GENERATING)
    doc = existing or GeneratedDocument(
        organization_id=app.organization_id,
        application_id=app.id,
        piece=piece,
        name=res.label,
        mode=res.mode,
        format="XLSX"
        if res.mode == "imposed_file" and (res.file_name or "").lower().endswith(".xlsx")
        else "DOCX",
        current_version=0,
        sections=[],
        mapping=[],
        fidelity=[],
    )
    if existing is None:
        session.add(doc)
        session.flush()
    f, form = facts(session, app)

    if res.mode in ("imposed_plan", "template"):
        if res.mode == "imposed_plan":
            plan = [(s.get("number"), s["title"], ()) for s in res.plan]
            doc.template_ref = None
        else:
            template = registry.get(res.template_code)
            plan = [(None, s.title, s.feeds) for s in template.sections]
            doc.template_ref = template.ref
        human = {
            s["title"]: s
            for s in doc.sections
            if s.get("origin") in ("human_edited", "human_validated")
        }
        plan_titles = {title for _, title, _ in plan}
        kept_titles = set(human) & plan_titles if not overwrite_human else set()
        orphans = sorted(set(human) - plan_titles) if not overwrite_human else []
        sections = []
        for i, (number, title, feeds) in enumerate(plan):
            if title in kept_titles:
                # identifiant reprenant la position : jamais deux sections avec le même id
                sections.append({**human[title], "id": f"s{i + 1}", "number": number})
                continue
            generated = write_section(f"s{i + 1}", title, tuple(feeds), f)
            sections.append(
                {
                    "id": generated.section_id,
                    "number": number,
                    "title": title,
                    "content": generated.content,
                    "origin": "generated",
                    "sources": [s.model_dump() for s in generated.sources],
                    "missing": generated.missing_fields,
                }
            )
        doc.mode, doc.format, doc.source_file_id = res.mode, "DOCX", None
        doc.sections, doc.mapping, doc.fidelity = sections, [], []
        data = _render_sections(session, app, doc)
        origin = "regenerated" if existing else "generated"
        notes = []
        if kept_titles:
            notes.append(f"{len(kept_titles)} section(s) corrigée(s) conservée(s)")
        if orphans:  # le texte reste dans la version précédente, jamais perdu en silence
            notes.append(
                f"{len(orphans)} section(s) corrigée(s) absente(s) du nouveau plan "
                f"({', '.join(orphans)[:200]}) : texte dans la version {doc.current_version}"
            )
        note = " ; ".join(notes) or None
    else:  # fichier imposé
        original, fmt = _original(session, app, res.file_id)
        source_id = uuid.UUID(res.file_id)
        stale = doc.source_file_id is not None and doc.source_file_id != source_id
        if stale:
            # Nouveau fichier (avis rectificatif, autre modèle) : les zones n'ont plus le même
            # sens ; les saisies précédentes ne sont pas reportées à l'aveugle
            doc.mapping = []
        doc.mode, doc.source_file_id = "imposed_file", source_id
        doc.template_ref = f"file:{res.file_name}"[:120]  # longueur de la colonne
        if fmt == "XLSX":
            grid = xlsx_fields.extract_slots(original)
            manual = {m["id"]: m.get("value") for m in doc.mapping if m.get("status") == "manual"}
            prices = {k: v for k, v in manual.items() if v is not None}
            try:
                data = xlsx_fields.fill(original, prices)
            except (ValueError, KeyError) as exc:
                raise svc.BidError(
                    409, f"le bordereau ne correspond plus aux prix saisis ({exc}) : les ressaisir"
                ) from exc
            doc.mapping = [
                {
                    "id": s.id,
                    "kind": "price",
                    "label": s.designation,
                    "quantity": s.quantity,
                    "value": prices.get(s.id),
                    "status": "manual" if s.id in prices else "missing",
                    "source": "Saisi par l'entreprise" if s.id in prices else None,
                }
                for s in grid.slots
            ]
            report = xlsx_fields.check_fidelity(original, data, set(prices))
            if not grid.slots:
                report.checks.append(docx_fields.Check(
                    "zones", "Zones à remplir reconnues", "failed",
                    "Aucune cellule de prix reconnue : remplir ce bordereau dans un tableur."))  # fmt: skip
            doc.format = "XLSX"
        else:
            fields = docx_fields.extract_fields(original)
            overrides = {
                m["id"]: m.get("value") for m in doc.mapping if m.get("status") == "manual"
            }
            docx_fields.map_fields(fields, form, overrides)
            result = docx_fields.fill(original, fields)
            data = result.data
            doc.mapping = [asdict(x) for x in fields]
            report = docx_fields.check_fidelity(original, data, fields, result.written)
            if not fields:
                report.checks.append(docx_fields.Check(
                    "zones", "Zones à remplir reconnues", "failed",
                    "Aucune zone reconnue dans ce modèle : le remplir dans Word."))  # fmt: skip
            doc.format = "DOCX"
        doc.fidelity = [asdict(c) for c in report.checks]
        doc.sections = []
        doc.page_count = _measure_pages(data, doc.piece) if doc.format == "DOCX" else None
        origin, note = "filled", f"modèle imposé « {res.file_name} »"
        if stale:
            note += " (nouveau fichier : saisies précédentes à refaire)"
    doc.status, doc.validated_at, doc.validated_by = "draft", None, None
    _version(session, app, doc, data, origin, user_id, note)
    svc.move(app, S.DRAFT_GENERATED)
    session.flush()
    return doc


def edit(
    session: Session,
    app: Application,
    doc: GeneratedDocument,
    user_id: uuid.UUID,
    *,
    sections: list[dict[str, str]] | None = None,
    values: dict[str, Any] | None = None,
) -> GeneratedDocument:
    """Corrections humaines -> nouvelle version ; la pièce repasse en brouillon."""
    if sections:
        by_id = {s["id"]: s for s in doc.sections}
        for change in sections:
            if change["id"] not in by_id:
                raise svc.BidError(404, f"section inconnue : {change['id']}")
            by_id[change["id"]] = {
                **by_id[change["id"]],
                "content": change["content"],
                "origin": "human_edited",
            }
        doc.sections = [by_id[s["id"]] for s in doc.sections]
        data = _render_sections(session, app, doc)
        doc.status = "draft"
        _version(session, app, doc, data, "human_edit", user_id, f"{len(sections)} section(s)")
    if values is not None:
        known = {m["id"] for m in doc.mapping}
        unknown = set(values) - known
        if unknown:
            raise svc.BidError(404, f"zone inconnue : {sorted(unknown)[0]}")
        mapping = []
        for m in doc.mapping:
            if m["id"] in values:
                value = values[m["id"]]
                if m.get("kind") != "price" and value is not None:
                    value = str(value).strip()  # zone d'un formulaire Word : toujours du texte
                elif m.get("kind") == "price" and value is not None:
                    try:
                        value = float(value)
                    except (TypeError, ValueError) as exc:
                        raise svc.BidError(422, f"prix invalide pour {m['id']}") from exc
                    if value < 0:
                        raise svc.BidError(422, f"prix négatif pour {m['id']}")
                m = {
                    **m,
                    "value": value,
                    "status": "manual" if value not in (None, "") else "missing",
                }
            mapping.append(m)
        doc.mapping = mapping
        session.flush()
        return generate(session, app, doc.piece, user_id)  # remplit à nouveau l'original
    session.flush()
    return doc


def validate_document(
    session: Session, app: Application, doc: GeneratedDocument, user_id: uuid.UUID
) -> GeneratedDocument:
    problems = []
    remaining = ve._markers(doc)
    if remaining:
        problems.append(f"{remaining} champ(s) « À COMPLÉTER » ou prix manquant(s)")
    failed = [c["label"] for c in doc.fidelity or [] if c["outcome"] == "failed"]
    if failed:
        problems.append("contrôle de fidélité en échec : " + "; ".join(failed))
    if problems:
        raise svc.BidError(409, "validation impossible : " + " ; ".join(problems))
    doc.status, doc.validated_at, doc.validated_by = "validated", datetime.now(UTC), user_id
    svc.move(app, S.IN_REVIEW)
    session.flush()
    return doc


def versions(session: Session, doc: GeneratedDocument) -> list[DocumentVersion]:
    return list(
        session.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version.desc())
        )
    )


def content(session: Session, doc: GeneratedDocument, version: int | None) -> bytes:
    if version is None:
        return private_files.read(doc.storage_key)
    row = session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == doc.id, DocumentVersion.version == version
        )
    )
    if row is None:
        raise svc.BidError(404, "version introuvable")
    return private_files.read(row.storage_key)


# --- contrôles et export ---------------------------------------------------------------


def checks(session: Session, app: Application) -> list[ve.CheckResult]:
    tender = session.get(Tender, app.tender_id)
    changed = (
        bool(app.analyzed_at and tender.updated_at and tender.updated_at > app.analyzed_at)
        and tender.version_count > 1
    )
    return ve.run(
        ve.Inputs(
            requirements=svc.requirements(session, app),
            documents=documents(session, app),
            library=svc.library(session, app),
            tender_changed_after_analysis=changed,
            pdf_available=render.soffice() is not None,
        )
    )


def _library_files(session: Session, app: Application) -> dict[str, CompanyDocument]:
    from datetime import date

    rows = session.scalars(
        select(CompanyDocument).where(
            CompanyDocument.company_id == app.company_id,
            CompanyDocument.organization_id == app.organization_id,
        )
    ).all()
    out = {}
    for piece, kind in LIBRARY_KIND.items():
        valid = [
            r
            for r in rows
            if r.kind == kind and (r.expires_on is None or r.expires_on >= date.today())
        ]
        if valid:
            out[piece] = valid[0]
    return out


def export(
    session: Session, app: Application, kind: str, draft: bool, user_id: uuid.UUID
) -> ApplicationExport:
    results = checks(session, app)
    blocking = [c for c in results if c.blocking]
    if kind == "submission" and blocking and not draft:
        raise svc.BidError(
            409,
            f"{len(blocking)} contrôle(s) bloquant(s) : export « prêt au dépôt » impossible "
            "(un export brouillon reste possible). Premier : " + blocking[0].label,
        )
    tender = session.get(Tender, app.tender_id)
    docs = documents(session, app)
    ready = kind == "submission" and not draft and not blocking
    if ready:
        pending = [
            resolver.GENERATED_PIECES.get(p, p)
            for p in wanted_pieces(session, app)
            if p not in docs or docs[p].status != "validated"
        ]
        if pending:
            raise svc.BidError(
                409,
                "pièce(s) non validée(s) : " + ", ".join(pending)
                + " ; les valider ou exporter un brouillon",
            )  # fmt: skip
    wanted = {
        r.expected_document
        for r in svc.requirements(session, app)
        if r.kind == "piece" and not r.rejected
    }
    manifest: list[dict[str, Any]] = []
    buffer = io.BytesIO()
    prefix = ("BROUILLON_" if draft or blocking else "") + f"candidature_{tender.source_id}"
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        used: set[str] = set()

        def add(path: str, data: bytes, role: str) -> None:
            stem, dot, ext = path.rpartition(".")
            n = 1
            while path in used:  # deux fichiers du même nom (sous-dossiers d'une archive)
                n += 1
                path = f"{stem}-{n}.{ext}" if dot else f"{ext}-{n}"
            used.add(path)
            zf.writestr(f"{prefix}/{path}", data)
            manifest.append(
                {
                    "path": path,
                    "role": role,
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )

        for piece, doc in docs.items():
            if kind == "submission" and doc.status != "validated" and not draft:
                continue
            folder = SUBMISSION_FOLDER.get(piece, "offre")
            ext = doc.format.lower()
            data = private_files.read(doc.storage_key)
            stem = f"{folder}/{piece}" + ("" if doc.status == "validated" else "_BROUILLON")
            add(f"{stem}.{ext}", data, "piece")
            if ext == "docx":
                try:
                    pdf = render.to_pdf(data)
                except CONVERSION_ERRORS as exc:
                    log.warning("conversion PDF impossible pour %s : %s", piece, exc)
                    pdf = None
                if pdf:
                    add(f"{stem}.pdf", pdf, "piece")
                elif ready:  # jamais de dossier « prêt » sans la version PDF annoncée
                    raise svc.BidError(
                        409,
                        f"conversion PDF impossible pour « {doc.name} » : "
                        "vérifier LibreOffice ou exporter un brouillon",
                    )
                else:
                    manifest.append({"path": f"{stem}.pdf", "role": "missing",
                                     "reason": "conversion PDF impossible"})  # fmt: skip
        for piece, row in _library_files(session, app).items():
            if piece in wanted:
                add(
                    f"candidature/{piece}_{row.filename}",
                    private_files.read(row.storage_key),
                    "library",
                )
        if kind == "internal":
            for f in svc.files(session, app):
                add(f"dce/{f.filename}", private_files.read(f.storage_key), "dce")
            add(
                "controles/matrice_conformite.xlsx",
                svc.matrix_xlsx(svc.matrix(session, app), tender.title),
                "internal",
            )
            report = [asdict(c) for c in results]
            add(
                "controles/controles.json",
                json.dumps(report, ensure_ascii=False, indent=2).encode(),
                "internal",
            )
            add("controles/controles.md", _checks_markdown(results, tender).encode(), "internal")
            history = {
                d.piece: [
                    {"version": v.version, "origin": v.origin, "note": v.note, "sha256": v.sha256,
                     "created_at": v.created_at.isoformat() if v.created_at else None}
                    for v in versions(session, d)
                ]
                for d in docs.values()
            }  # fmt: skip
            add(
                "historique/versions.json",
                json.dumps(history, ensure_ascii=False, indent=2).encode(),
                "internal",
            )
            sources = {d.piece: [{"section": s["title"], "sources": s.get("sources", [])} for s in d.sections]
                       or d.mapping for d in docs.values()}  # fmt: skip
            add(
                "historique/sources.json",
                json.dumps(sources, ensure_ascii=False, indent=2, default=str).encode(),
                "internal",
            )
        if draft or blocking:
            add("LISEZMOI_BROUILLON.txt", _draft_notice(blocking).encode(), "internal")
    data = buffer.getvalue()
    key, digest = private_files.store(
        data, app.organization_id, app.id, namespace=EXPORTS, max_bytes=500 * 1024 * 1024
    )
    row = ApplicationExport(
        organization_id=app.organization_id,
        application_id=app.id,
        kind=kind,
        draft=bool(draft or blocking),
        filename=f"{prefix}_{'depot' if kind == 'submission' else 'interne'}.zip",
        storage_key=key,
        sha256=digest,
        size_bytes=len(data),
        manifest=manifest,
        checks=ve.summary(results),
        created_by=user_id,
    )
    session.add(row)
    if not row.draft and kind == "submission":
        svc.move(app, S.CHECKED)
        svc.move(app, S.VALIDATED)
        svc.move(app, S.EXPORTED)
    session.flush()
    return row


def _checks_markdown(results: list[ve.CheckResult], tender: Tender) -> str:
    labels = {
        "passed": "OK",
        "failed": "ÉCHEC",
        "not_verifiable": "Non vérifiable",
        "needs_human": "À valider",
    }
    lines = [f"# Contrôles avant dépôt : {tender.title}", "",
             "Aucun contrôle ne garantit la conformité du dossier.", ""]  # fmt: skip
    for c in results:
        lines.append(f"- [{labels[c.outcome]}] {c.label}" + (f" ({c.detail})" if c.detail else ""))
    return "\n".join(lines) + "\n"


def _draft_notice(blocking: list[ve.CheckResult]) -> str:
    lines = ["DOSSIER BROUILLON : NE PAS DÉPOSER EN L'ÉTAT", ""]
    lines += [f"- {c.label} : {c.detail}" for c in blocking] or ["- Export demandé en brouillon."]
    return "\n".join(lines) + "\n"


def exports(session: Session, app: Application) -> list[ApplicationExport]:
    return list(
        session.scalars(
            select(ApplicationExport)
            .where(
                ApplicationExport.application_id == app.id,
                ApplicationExport.organization_id == app.organization_id,
            )
            .order_by(ApplicationExport.created_at.desc())
        )
    )


def sign(export_id: uuid.UUID, user_id: uuid.UUID, expires: int | None = None) -> str:
    """Lien de téléchargement temporaire (15 minutes), lié à l'utilisateur."""
    expires = expires or int(time.time()) + LINK_TTL_S
    message = f"{export_id}:{user_id}:{expires}".encode()
    digest = hmac.new(_SIGNING_KEY, message, hashlib.sha256).hexdigest()
    return f"{expires}.{digest}"


def verify(export_id: uuid.UUID, user_id: uuid.UUID, token: str) -> bool:
    try:
        expires_s, digest = token.split(".", 1)
        expires = int(expires_s)
    except ValueError:
        return False
    if expires < time.time():
        return False
    expected = sign(export_id, user_id, expires).split(".", 1)[1]
    return hmac.compare_digest(expected, digest)


def count_documents(session: Session, app: Application) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(GeneratedDocument)
            .where(GeneratedDocument.application_id == app.id)
        )
        or 0
    )
