"""Moteur Discovery : profil d'entreprise -> opportunités classées et expliquées.

1. Candidats : appels d'offres ouverts (date limite future ou non renseignée).
2. Dense : similarité cosinus (pgvector, `<=>`) entre l'avis et le centroïde des
   références de l'entreprise (e5 : références en `query:`, avis en `passage:`).
3. Lexical : BM25, meilleur score sur les références prises une à une.
4. Secteur : groupes CPV partagés avec les marchés remportés (`sector.py`).
5. Fusion RRF des trois classements -> score de compétences relatif ; puis
   géographie et délai.
6. Classement sur le score global ; explications sourcées pour le top N.

Les « ancres » du profil, utilisées comme requêtes, sont les marchés remportés,
les références déclarées et les prestations déclarées à l'onboarding ; à défaut,
un texte formé des domaines et compétences déclarés. Les contraintes du profil
(exclusions, critères stricts) écartent des avis avant le classement
(`constraints.py`).

Choix mesurés sur données réelles (`ai/evaluation/preliminary.py`) ; pas
d'apprentissage dans le prototype.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from ai.embeddings.e5 import MODEL_ID
from ai.interfaces import Embedder
from ai.matching.bm25 import BM25Index
from ai.matching.constraints import Constraints, exclusion_reason
from ai.matching.scoring import (
    deadline_score,
    geography_score,
    match_score,
    model_score,
    relative_scores,
    rrf,
)
from ai.matching.sector import descriptor_scores, sector_scores
from ai.matching.text import tokenize
from ai.rag.explanations import (
    ChunkRow,
    ReferenceRow,
    common_terms,
    shared_skills,
    to_verify,
    verified_passages,
)
from ai.ranking import personal_store
from ai.ranking.features import CandidateView, ProfileView, compute
from ai.ranking.model import RankingModel
from storage.database.models import (
    Company,
    CompanyPreference,
    CompanyReference,
    CompanyService,
    CompanySkill,
    MatchRun,
    Recommendation,
    Tender,
    TenderChunk,
)

log = logging.getLogger(__name__)
METHOD = "hybrid-rrf(bm25,e5-centroid,cpv-sector)+geo+deadline+constraints"
RRF_K = 60
_ANCHOR_KINDS = ("reference", "declared_reference", "service", "declared_profile")
# idf >= 3 : terme présent dans moins d'environ 5 % des appels d'offres candidats
MIN_TERM_IDF = 3.0
# En dessous, la rareté d'un terme n'est pas mesurable : tout terme non grammatical
# partagé avec les références compte comme preuve lexicale.
MIN_CORPUS_FOR_IDF = 200
DOC_CHARS = 1500


@dataclass
class Profile:
    company: Company
    references: list[ReferenceRow]  # ancres : références, prestations ou profil déclaré
    reference_texts: list[str]
    reference_cpvs: list[list[str]]
    skills: list[dict[str, Any]]
    departments: list[str]
    min_days: int = 7
    sectors: list[str] = field(default_factory=list)
    nationwide: bool | None = None
    constraints: Constraints = field(default_factory=Constraints)
    # Alignés sur `references` (une valeur par ancre) : entrées du modèle de classement
    anchor_cpvs: list[list[str]] = field(default_factory=list)
    anchor_descriptors: list[list[str]] = field(default_factory=list)
    anchor_amounts: list[float] = field(default_factory=list)
    contract_types: set[str] = field(default_factory=set)


@dataclass
class RunResult:
    match_run_id: uuid.UUID
    candidate_count: int
    recommendations: list[dict[str, Any]] = field(default_factory=list)


def service_text(s: CompanyService) -> str:
    parts = [s.name, s.description or ""]
    if s.deliverables:
        parts.append("Livrables : " + ", ".join(s.deliverables))
    if s.technologies:
        parts.append("Technologies : " + ", ".join(s.technologies))
    if s.keywords:
        parts.append("Mots-clés : " + ", ".join(s.keywords))
    return ". ".join(p for p in parts if p)[:DOC_CHARS]


def reference_text(r: CompanyReference) -> str:
    return f"{r.title}. {r.description or ''}"[:DOC_CHARS]


def declared_profile_text(company: Company, skills: list[CompanySkill]) -> str | None:
    parts = []
    if company.sectors:
        parts.append("Domaines : " + ", ".join(company.sectors))
    if company.sub_sectors:
        parts.append("Spécialités : " + ", ".join(company.sub_sectors))
    labels = [k.label for k in skills if k.kind == "declared" or k.validated]
    if labels:
        parts.append("Compétences : " + ", ".join(labels))
    return ". ".join(parts)[:DOC_CHARS] if parts else None


def ensure_anchor_embeddings(
    session: Session, organization_id: uuid.UUID, company_id: uuid.UUID, embedder: Embedder | None
) -> Embedder | None:
    """Calcule les embeddings manquants des prestations et références (mode requête)."""
    services = session.scalars(
        select(CompanyService).where(
            CompanyService.company_id == company_id,
            CompanyService.organization_id == organization_id,
            CompanyService.embedding.is_(None),
        )
    ).all()
    refs = session.scalars(
        select(CompanyReference).where(
            CompanyReference.company_id == company_id,
            CompanyReference.organization_id == organization_id,
            CompanyReference.embedding.is_(None),
        )
    ).all()
    if not services and not refs:
        return embedder
    embedder = embedder or _default_embedder()
    texts = [service_text(x) for x in services] + [reference_text(x) for x in refs]
    vectors = embedder.embed_queries(texts)
    for row, vector in zip([*services, *refs], vectors, strict=True):
        row.embedding = vector
        if isinstance(row, CompanyService):
            row.embedding_model = embedder.model_id
    session.flush()
    return embedder


def _default_embedder() -> Embedder:
    from ai.embeddings.e5 import E5Embedder

    return E5Embedder()


def load_profile(
    session: Session,
    organization_id: uuid.UUID,
    company_id: uuid.UUID,
    embedder: Embedder | None = None,
) -> Profile:
    company = session.scalar(
        select(Company).where(Company.id == company_id, Company.organization_id == organization_id)
    )
    if company is None:
        raise LookupError("entreprise introuvable pour cette organisation")
    embedder = ensure_anchor_embeddings(session, organization_id, company_id, embedder)
    refs = session.scalars(
        select(CompanyReference).where(
            CompanyReference.company_id == company_id,
            CompanyReference.organization_id == organization_id,
            CompanyReference.embedding.is_not(None),
        )
    ).all()
    services = session.scalars(
        select(CompanyService)
        .where(
            CompanyService.company_id == company_id,
            CompanyService.organization_id == organization_id,
            CompanyService.embedding.is_not(None),
        )
        .order_by(CompanyService.position)
    ).all()
    skills = session.scalars(
        select(CompanySkill).where(
            CompanySkill.company_id == company_id,
            CompanySkill.organization_id == organization_id,
        )
    ).all()
    pref = session.scalar(
        select(CompanyPreference).where(
            CompanyPreference.company_id == company_id,
            CompanyPreference.organization_id == organization_id,
        )
    )
    anchors = [
        ReferenceRow(
            id=str(r.id),
            title=r.title,
            buyer_name=r.buyer_name,
            awarded_on=r.awarded_on.isoformat() if r.awarded_on else None,
            source_url=r.source_url,
            descriptors=list(r.descriptors or []),
            cpv_codes=list(r.cpv_codes or []),
            embedding=np.asarray(r.embedding, dtype=np.float32),
            kind="reference" if r.origin == "boamp_award" else "declared_reference",
        )
        for r in refs
    ]
    texts = [reference_text(r) for r in refs]
    for sv in services:
        anchors.append(
            ReferenceRow(
                id=str(sv.id),
                title=sv.name,
                buyer_name=None,
                awarded_on=None,
                source_url=None,
                descriptors=[],
                cpv_codes=[],
                embedding=np.asarray(sv.embedding, dtype=np.float32),
                kind="service",
            )
        )
        texts.append(service_text(sv))
    if not anchors:
        text = declared_profile_text(company, list(skills))
        if text is None:
            raise ValueError("profil vide : déclarer une prestation, un domaine ou une référence")
        embedder = embedder or _default_embedder()
        vector = embedder.embed_queries([text])[0]
        anchors.append(
            ReferenceRow(
                id="declared-profile",
                title="Domaines et compétences déclarés",
                buyer_name=None,
                awarded_on=None,
                source_url=None,
                descriptors=[],
                cpv_codes=[],
                embedding=np.asarray(vector, dtype=np.float32),
                kind="declared_profile",
            )
        )
        texts.append(text)
    zones = list(pref.departments) if pref and pref.departments else []
    constraints = Constraints(
        excluded_sectors=frozenset(pref.excluded_sectors or []) if pref else frozenset(),
        excluded_departments=frozenset(pref.excluded_departments or []) if pref else frozenset(),
        zone_departments=frozenset(zones),
        nationwide=pref.nationwide if pref else None,
        min_amount_eur=pref.min_amount_eur if pref else None,
        max_amount_eur=pref.max_amount_eur if pref else None,
        contract_types=frozenset(pref.contract_types or []) if pref else frozenset(),
        strict=frozenset(pref.strict_criteria or []) if pref else frozenset(),
    )
    declared_types = {t.upper() for t in (pref.contract_types or [])} if pref else set()
    return Profile(
        anchor_cpvs=[list(r.cpv_codes or []) for r in refs]
        + [[] for _ in range(len(anchors) - len(refs))],
        anchor_descriptors=[list(r.descriptors or []) for r in refs]
        + [[] for _ in range(len(anchors) - len(refs))],
        anchor_amounts=[r.estimated_amount_eur for r in refs if r.estimated_amount_eur],
        contract_types=declared_types | {t.upper() for r in refs for t in (r.contract_types or [])},
        company=company,
        references=anchors,
        reference_texts=texts,
        reference_cpvs=[list(r.cpv_codes or []) for r in refs],
        skills=[{"label": s.label, "kind": s.kind, "source": s.source} for s in skills],
        departments=zones or list(company.departments or []),
        min_days=pref.min_days_before_deadline if pref else 7,
        sectors=list(company.sectors or []),
        nationwide=pref.nationwide if pref else None,
        constraints=constraints,
    )


def _resolve_ranker(
    session: Session, ranker, organization_id: uuid.UUID, company_id: uuid.UUID
) -> tuple[RankingModel | None, int | None]:
    """(modèle, version personnalisée) : le modèle personnalisé de l'entreprise s'il
    existe, sinon le modèle global actif, sinon aucun (fusion RRF)."""
    if isinstance(ranker, RankingModel):
        return ranker, None
    if not ranker:
        return None, None
    try:
        model, row = personal_store.load(session, organization_id, company_id)
        return model, (row.version if row else None)
    except Exception:  # fichier absent ou altéré : on le dit, et on classe sans le modèle
        log.exception("Modèle de classement actif inutilisable : fusion RRF à la place")
        return None, None


def _profile_view(profile: Profile) -> ProfileView:
    return ProfileView(
        texts=profile.reference_texts,
        embeddings=np.vstack([a.embedding for a in profile.references]),
        cpvs=profile.anchor_cpvs,
        descriptors=profile.anchor_descriptors,
        departments=profile.departments,
        amounts=profile.anchor_amounts,
        contract_types=profile.contract_types,
        declared_sectors=profile.sectors,
        nationwide=profile.nationwide,
    )


def _candidate_view(candidates) -> CandidateView:
    return CandidateView(
        ids=[str(c.id) for c in candidates],
        texts=[f"{c.title}. {c.description or ''}"[:DOC_CHARS] for c in candidates],
        embeddings=np.asarray([c.embedding for c in candidates], dtype=np.float32),
        cpvs=[list(c.cpv_codes or []) for c in candidates],
        descriptors=[list(c.descriptors or []) for c in candidates],
        departments=[list(c.departments or []) for c in candidates],
        amounts=[c.estimated_amount_eur for c in candidates],
        contract_types=[list(c.contract_types or []) for c in candidates],
        has_description=[bool(c.description) for c in candidates],
    )


def run_matching(
    session: Session,
    organization_id: uuid.UUID,
    company_id: uuid.UUID,
    *,
    now: datetime | None = None,
    top_n: int = 100,
    run: MatchRun | None = None,
    embedder: Embedder | None = None,
    ranker: RankingModel | bool | None = True,
) -> RunResult:
    """Exécute le matching. `run` permet de compléter une exécution déjà créée
    (statut `queued`, lancée en tâche de fond par l'API).

    `ranker` : `True` (défaut) utilise le modèle actif du registre s'il existe ;
    `None`/`False` force la fusion RRF sans apprentissage ; un `RankingModel` est
    utilisé tel quel (modèle personnalisé d'une organisation, tests)."""
    now = now or datetime.now(UTC)
    profile = load_profile(session, organization_id, company_id, embedder)
    centroid = np.mean([r.embedding for r in profile.references], axis=0)
    centroid = (centroid / np.linalg.norm(centroid)).tolist()

    candidates = session.execute(
        select(
            Tender.id,
            Tender.title,
            Tender.description,
            Tender.departments,
            Tender.deadline_at,
            Tender.descriptors,
            Tender.cpv_codes,
            Tender.estimated_amount_eur,
            Tender.contract_types,
            Tender.terms,
            Tender.embedding,
            (1 - Tender.embedding.cosine_distance(centroid)).label("dense"),
        )
        .where(Tender.notice_type == "APPEL_OFFRE")
        .where(Tender.duplicate_of_id.is_(None))  # avis TED déjà publié au BOAMP
        .where(Tender.embedding.is_not(None))
        .where(or_(Tender.deadline_at.is_(None), Tender.deadline_at > now))
    ).all()
    excluded: dict[str, int] = {}
    kept = []
    for cand in candidates:
        reason = exclusion_reason(
            profile.constraints,
            departments=cand.departments or [],
            descriptors=cand.descriptors or [],
            amount_eur=cand.estimated_amount_eur,
            contract_types=cand.contract_types or [],
        )
        if reason is None:
            kept.append(cand)
        else:
            excluded[reason] = excluded.get(reason, 0) + 1
    candidates = kept

    model, personal_version = _resolve_ranker(session, ranker, organization_id, company_id)
    method = f"ranker({model.meta.version})+deadline+constraints" if model else METHOD
    if run is None:
        run = MatchRun(organization_id=organization_id, company_id=company_id)
        session.add(run)
    run.method, run.status = method, "running"
    run.model_id = f"{model.meta.version}|{MODEL_ID}" if model else MODEL_ID
    run.params = {
        "rrf_k": RRF_K,
        "top_n": top_n,
        "now": now.isoformat(),
        "anchors": {k: sum(a.kind == k for a in profile.references) for k in _ANCHOR_KINDS},
        "excluded": excluded,
    }
    run.profile_version = profile.company.profile_version
    run.candidate_count = len(candidates)
    session.flush()
    if not candidates:
        run.status, run.finished_at = "succeeded", datetime.now(UTC)
        return RunResult(run.id, 0)

    ids = [str(c.id) for c in candidates]
    bm25 = BM25Index(ids, [f"{c.title}. {c.description or ''}"[:DOC_CHARS] for c in candidates])
    lexical = bm25.max_scores(profile.reference_texts)
    dense = [float(c.dense) for c in candidates]
    lexical_rank = [ids[i] for i in np.argsort(-np.asarray(lexical), kind="stable")]
    dense_rank = [ids[i] for i in np.argsort(-np.asarray(dense), kind="stable")]
    cpv_sector = sector_scores([c.cpv_codes or [] for c in candidates], profile.reference_cpvs)
    declared_sector = descriptor_scores([c.descriptors or [] for c in candidates], profile.sectors)
    sector = [max(a, b) for a, b in zip(cpv_sector, declared_sector, strict=True)]
    sector_rank = [ids[i] for i in np.argsort(-np.asarray(sector), kind="stable")]
    skills = relative_scores(rrf([lexical_rank, dense_rank, sector_rank], k=RRF_K))
    features = None
    if model is not None:
        features = compute(_profile_view(profile), _candidate_view(candidates), bm25)
        proba = model.predict_proba(features)
        relevance = {ids[i]: float(p) for i, p in enumerate(proba)}

    scored = []
    for i, cand in enumerate(candidates):
        geography = geography_score(
            cand.departments or [], profile.departments, nationwide=profile.nationwide
        )
        deadline = deadline_score(cand.deadline_at, now, min_days=profile.min_days)
        if model is not None:
            score = model_score(relevance[ids[i]], geography, deadline)
        else:
            score = match_score(skills[ids[i]], geography, deadline)
        scored.append((score, i))
    scored.sort(key=lambda s: (-s[0].overall, -s[0].skills))
    top = scored[:top_n]
    # Avis écartés explicitement par l'entreprise : gardés, mais après les autres
    judged = personal_store.user_judgments(session, organization_id, company_id)
    top.sort(key=lambda s: judged.get(str(candidates[s[1]].id)) == 0)

    chunks = _load_chunks(session, [candidates[i].id for _, i in top])
    # Termes discriminants des références : rares parmi les candidats (idf >= seuil)
    ref_stems = {
        t
        for text in profile.reference_texts
        for t in tokenize(text)
        if not t.isdigit()
        and (len(candidates) < MIN_CORPUS_FOR_IDF or bm25.idf.get(t, 0.0) >= MIN_TERM_IDF)
    }
    results = []
    for rank, (score, i) in enumerate(top, start=1):
        cand = candidates[i]
        explanation = {
            "method": method,
            "signals": {
                "bm25": round(lexical[i], 4),
                "dense_cosine": round(dense[i], 4),
                "cpv_sector": round(sector[i], 4),
            },
            "model": (
                {
                    "version": model.meta.version,
                    "kind": model.meta.kind,
                    "relevance": round(100 * score.skills, 1),
                    "contributions": model.contributions(features[i]),
                }
                if model is not None and features is not None
                else None
            ),
            "passages": verified_passages(
                chunks.get(cand.id, []),
                profile.references,
                {"title": cand.title, "description": cand.description},
                required_stems=ref_stems,
            ),
            "common_terms": common_terms(
                f"{cand.title}\n{cand.description or ''}", ref_stems, bm25.idf
            ),
            "shared_skills": shared_skills(
                cand.descriptors or [], cand.cpv_codes or [], profile.skills
            ),
            "to_verify": to_verify(
                cand.deadline_at is not None,
                cand.estimated_amount_eur is not None,
                bool(cand.departments),
                cand.terms,
            ),
        }
        rec = Recommendation(
            organization_id=organization_id,
            match_run_id=run.id,
            company_id=company_id,
            tender_id=cand.id,
            rank=rank,
            score_skills=score.skills,
            score_geography=score.geography,
            score_deadline=score.deadline_feasibility,
            score_administrative=score.administrative,
            score_overall=score.overall,
            explanation=explanation,
            initial_rank=rank,
            initial_score_overall=score.overall,
            initial_score_skills=score.skills,
            features=[float(v) for v in features[i]] if features is not None else None,
            personalized_version=personal_version,
        )
        session.add(rec)
        results.append({"rank": rank, "tender_id": str(cand.id), "score": score.model_dump()})
    run.status, run.finished_at = "succeeded", datetime.now(UTC)
    return RunResult(run.id, len(candidates), results)


def _load_chunks(session: Session, tender_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ChunkRow]]:
    rows = session.execute(
        select(TenderChunk)
        .where(TenderChunk.tender_id.in_(tender_ids))
        .where(TenderChunk.embedding.is_not(None))
        .order_by(TenderChunk.tender_id, TenderChunk.chunk_index)
    ).scalars()
    out: dict[uuid.UUID, list[ChunkRow]] = {}
    for chunk in rows:
        out.setdefault(chunk.tender_id, []).append(
            ChunkRow(
                field=chunk.field,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                text=chunk.text,
                embedding=np.asarray(chunk.embedding, dtype=np.float32),
            )
        )
    return out


def purge_old_runs(session: Session, organization_id: uuid.UUID, keep: int = 5) -> None:
    """Garde les `keep` dernières exécutions d'une organisation."""
    old = session.scalars(
        select(MatchRun.id)
        .where(MatchRun.organization_id == organization_id)
        .order_by(MatchRun.started_at.desc())
        .offset(keep)
    ).all()
    if old:
        session.execute(delete(MatchRun).where(MatchRun.id.in_(old)))
