"""Écarts entre un profil et SIRENE, sur la réponse réelle enregistrée (ADIMEO)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from ingestion.sirene.client import find_by_siren
from ingestion.sirene.compare import differences, snapshot

PAYLOAD = json.loads(
    (Path(__file__).parents[1] / "fixtures/recorded/sirene/search_480980358.json").read_text()
)
ADIMEO = find_by_siren(PAYLOAD, "480980358")
PROFILE = {
    "name": "ADIMEO",
    "siret": "48098035800075",
    "legal_form": "5710",
    "naf_code": "63.12Z",
    "size_band": "pme",
}
HQ = ("75019", "PARIS", "75")


def test_profile_matching_sirene_has_no_difference():
    assert differences(PROFILE, HQ, snapshot(ADIMEO)) == []
    # casse et espaces ignorés
    assert (
        differences({**PROFILE, "name": " adimeo "}, ("75019", "Paris", "75"), snapshot(ADIMEO))
        == []
    )


def test_changed_fields_are_reported_with_both_values():
    moved = replace(ADIMEO, naf_code="62.01Z", headquarters_postal_code="69003",
                    headquarters_city="LYON", headquarters_department="69")  # fmt: skip
    found = {d.field: d for d in differences(PROFILE, HQ, snapshot(moved))}
    assert set(found) == {"naf_code", "headquarters"}
    assert (found["naf_code"].profile, found["naf_code"].sirene) == ("63.12Z", "62.01Z")
    assert (found["headquarters"].profile, found["headquarters"].sirene) == (
        "75019 PARIS",
        "69003 LYON",
    )


def test_unknown_values_in_sirene_are_never_differences():
    hidden = replace(ADIMEO, name=None, siret=None, naf_code=None, headquarters_postal_code=None,
                     headquarters_city=None, headquarters_department=None)  # fmt: skip
    assert differences(PROFILE, HQ, snapshot(hidden)) == []


def test_missing_profile_values_are_suggested_from_sirene():
    found = {d.field: d for d in differences({"name": "ADIMEO"}, None, snapshot(ADIMEO))}
    assert set(found) == {"siret", "legal_form", "naf_code", "size_band", "headquarters"}
    assert found["headquarters"].profile is None


def test_department_only_headquarters_is_compared_on_the_department():
    assert differences(PROFILE, (None, None, "75"), snapshot(ADIMEO)) == []
    [moved] = differences(PROFILE, (None, None, "92"), snapshot(ADIMEO))
    assert moved.field == "headquarters" and moved.profile == "département 92"
