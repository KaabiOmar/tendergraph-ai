"""Dédoublonnage BOAMP / TED en base (ADR-0018) : même identifiant eForms, même nature."""

from __future__ import annotations

import os
import uuid
from datetime import date

import pytest
from sqlalchemy import delete, select

from storage.database.models import Tender
from storage.database.session import session_scope
from storage.loaders.silver_loader import link_duplicates

pytestmark = pytest.mark.integration

if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL absent", allow_module_level=True)

PREFIX = "dedupe-test-"


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    with session_scope() as s:
        s.execute(delete(Tender).where(Tender.source_id.like(f"{PREFIX}%")))


def tender(source: str, notice_type: str, identifier: str, published: date) -> Tender:
    source_id = f"{PREFIX}{uuid.uuid4().hex[:8]}"
    return Tender(
        tender_uid=f"{source}:{source_id}",
        source=source,
        source_id=source_id,
        current_version_hash="0" * 64,
        notice_type=notice_type,
        title="Avis de test",
        published_on=published,
        notice_identifier=identifier,
    )


def test_ted_call_links_to_the_boamp_call_never_to_its_rectificatif():
    shared, lonely = str(uuid.uuid4()), str(uuid.uuid4())
    with session_scope() as s:
        call = tender("boamp", "APPEL_OFFRE", shared, date(2026, 11, 3))
        rectif = tender("boamp", "RECTIFICATIF", shared, date(2026, 11, 2))  # plus ancien
        ted = tender("ted", "APPEL_OFFRE", shared, date(2026, 11, 5))
        # Seul le rectificatif BOAMP est connu : l'appel d'offres TED reste visible
        ted_alone = tender("ted", "APPEL_OFFRE", lonely, date(2026, 11, 5))
        rectif_only = tender("boamp", "RECTIFICATIF", lonely, date(2026, 11, 6))
        s.add_all([call, rectif, ted, ted_alone, rectif_only])
        s.flush()
        link_duplicates(s)
        ids = {"call": call.id, "ted": ted.id, "alone": ted_alone.id}
    with session_scope() as s:
        assert s.get(Tender, ids["ted"]).duplicate_of_id == ids["call"]
        assert s.get(Tender, ids["alone"]).duplicate_of_id is None


def test_link_is_removed_when_the_boamp_notice_disappears():
    shared = str(uuid.uuid4())
    with session_scope() as s:
        call = tender("boamp", "APPEL_OFFRE", shared, date(2026, 11, 3))
        ted = tender("ted", "APPEL_OFFRE", shared, date(2026, 11, 5))
        s.add_all([call, ted])
        s.flush()
        link_duplicates(s)
        s.refresh(ted)  # mise à jour faite en SQL : recharger l'objet
        assert ted.duplicate_of_id == call.id
        ted_id = ted.id
        s.delete(call)
        s.flush()
        link_duplicates(s)
    with session_scope() as s:
        assert s.scalar(select(Tender.duplicate_of_id).where(Tender.id == ted_id)) is None
