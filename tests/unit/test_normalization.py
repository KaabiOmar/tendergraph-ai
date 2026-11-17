"""Normalisation BOAMP sur des avis réels enregistrés (un par format)."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ingestion.common.events import compute_content_hash
from streaming.normalization.boamp import (
    clean_text,
    normalize_boamp,
    normalize_cpv,
    parse_amount,
    parse_utc,
)
from streaming.normalization.canonical import SPARK_DDL, CanonicalTender

FIXTURE = Path(__file__).parents[1] / "fixtures/recorded/boamp/export_2026-11-13_sample.json"
COLLECTED = datetime(2026, 11, 17, 18, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def records() -> dict[str, dict]:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))["records"]
    return {r["idweb"]: r for r in rows}


def test_fnsimple_call_for_tender(records):
    tender = normalize_boamp(records["26-110493"], COLLECTED)

    assert tender.tender_uid == "boamp:26-110493"
    assert tender.payload_format == "FNSimple"
    assert tender.notice_type == "APPEL_OFFRE"
    assert tender.title.startswith("Travaux électricité et menuiseries")
    assert "LOT 01 - ELECTRICITE CFO CFA" in tender.description
    assert tender.cpv_codes == ["45262700", "45310000", "45421000"]
    assert tender.estimated_amount_eur == 100000.0
    assert tender.published_on == date(2026, 11, 13)
    assert tender.version_hash == compute_content_hash(records["26-110493"])


def test_mapa_call_for_tender_has_text_but_no_invented_cpv_or_amount(records):
    tender = normalize_boamp(records["26-110492"], COLLECTED)

    assert tender.payload_format == "MAPA"
    assert tender.title == "Gestion des abonnements de journaux et périodiques"
    # l'objet MAPA est identique au titre : il n'est pas répété dans la description
    assert tender.description.startswith("Prestations de gestion de journaux")
    assert tender.cpv_codes == []
    assert tender.estimated_amount_eur is None


def test_eforms_call_for_tender(records):
    tender = normalize_boamp(records["26-109701"], COLLECTED)

    assert tender.payload_format == "EFORMS"
    assert tender.description
    assert tender.cpv_codes and all(re.fullmatch(r"\d{8}", c) for c in tender.cpv_codes)


def test_award_notice_does_not_copy_awardees(records):
    tender = normalize_boamp(records["26-109796"], COLLECTED)

    assert tender.notice_type == "ATTRIBUTION"
    dumped = tender.model_dump_json()
    assert "SOCCOIM" not in dumped  # titulaire présent dans l'avis brut


def test_no_personal_data_in_canonical_output(records):
    for record in records.values():
        dumped = normalize_boamp(record, COLLECTED).model_dump_json()
        assert "@" not in dumped  # aucun e-mail


def test_contact_fields_are_never_copied_even_from_unredacted_payload(records):
    raw = dict(records["26-110493"])
    donnees = json.loads(raw["donnees"])
    donnees["FNSimple"]["initial"]["communication"] = {
        "nomContact": "Personne Réelle",
        "adresseMailContact": "personne@exemple.fr",
    }
    donnees["FNSimple"]["initial"]["natureMarche"]["description"] += " Contact : a.b@c.fr"
    raw["donnees"] = json.dumps(donnees)

    dumped = normalize_boamp(raw, COLLECTED).model_dump_json()

    assert "Personne Réelle" not in dumped
    assert "@" not in dumped


def test_unusable_records_raise_value_error(records):
    base = records["26-110493"]
    with pytest.raises(ValueError, match="idweb"):
        normalize_boamp({**base, "idweb": " "}, COLLECTED)
    with pytest.raises(ValueError, match="objet"):
        normalize_boamp({**base, "objet": ""}, COLLECTED)
    with pytest.raises(ValueError, match="parution"):
        normalize_boamp({**base, "dateparution": "pas une date"}, COLLECTED)


def test_unreadable_donnees_keeps_top_level_fields(records):
    tender = normalize_boamp({**records["26-110493"], "donnees": "{pas du json"}, COLLECTED)
    assert tender.title and tender.description is None and tender.cpv_codes == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("45262700", "45262700"),
        ("45262700-7", "45262700"),
        (" 7200 0000", "72000000"),
        ("12", None),
    ],
)
def test_normalize_cpv(raw, expected):
    assert normalize_cpv(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("100000", 100000.0), ("1 250,50", 1250.5), ("0", None), ("n/a", None), (None, None)],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


def test_parse_utc_converts_offsets_and_assumes_utc_without_one():
    paris = timezone(timedelta(hours=1))
    assert parse_utc("2026-12-08T12:00:00+01:00") == datetime(2026, 12, 8, 11, tzinfo=UTC)
    assert parse_utc("2026-12-08T12:00:00") == datetime(2026, 12, 8, 12, tzinfo=UTC)
    assert parse_utc(datetime(2026, 1, 1, tzinfo=paris).isoformat()).tzinfo == UTC
    assert parse_utc(None) is None and parse_utc("demain") is None


def test_clean_text_collapses_whitespace_and_scrubs():
    assert clean_text("  a\n\n b  écrire à x@y.fr ") == "a b écrire à [REDACTED]"
    assert clean_text("   ") is None


def test_spark_ddl_lists_the_same_fields_as_the_model():
    ddl_fields = [part.strip().split()[0] for part in SPARK_DDL.replace("\n", " ").split(",")]
    # les types ARRAY<STRING> ne contiennent pas de virgule : découpage sûr
    assert ddl_fields == list(CanonicalTender.model_fields)
