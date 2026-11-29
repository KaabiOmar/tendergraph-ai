"""Briques pures de l'onboarding : contraintes, complétude, validation, fichiers, SIRENE."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from ai.matching.constraints import Constraints, exclusion_reason
from ai.matching.scoring import geography_score
from ai.matching.sector import descriptor_scores
from ai.profiles.awards import awardee_mentions, odsql_where
from ai.profiles.completeness import completeness, matching_inputs, stable_hash
from backend.app import auth
from backend.app import profile_schemas as ps
from ingestion.sirene.client import find_by_siren
from storage import private_files

FIXTURES = Path(__file__).parents[1] / "fixtures/recorded"


def tender(**kw):
    base = {"departments": ["75"], "descriptors": [], "amount_eur": None, "contract_types": []}
    return base | kw


# --- contraintes ------------------------------------------------------------------------


def test_explicit_exclusions_always_apply():
    c = Constraints(excluded_sectors=frozenset({"Nettoyage"}), excluded_departments={"13"})
    assert exclusion_reason(c, **tender(descriptors=["nettoyage"])) == "excluded_sector"
    assert exclusion_reason(c, **tender(departments=["13"])) == "excluded_department"
    # Avis multi-départements dont un seul est exclu : reste candidat
    assert exclusion_reason(c, **tender(departments=["13", "84"])) is None


def test_soft_preferences_never_exclude():
    c = Constraints(zone_departments=frozenset({"75"}), max_amount_eur=1000.0)
    assert exclusion_reason(c, **tender(departments=["69"], amount_eur=1e6)) is None


def test_strict_criteria_exclude_only_on_known_contrary_information():
    c = Constraints(
        zone_departments=frozenset({"75", "92"}),
        max_amount_eur=100_000.0,
        contract_types=frozenset({"SERVICES"}),
        strict=frozenset({"intervention_zone", "max_amount", "contract_types"}),
    )
    assert exclusion_reason(c, **tender(departments=["69"])) == "outside_zone"
    assert exclusion_reason(c, **tender(amount_eur=200_000.0)) == "above_max_amount"
    assert exclusion_reason(c, **tender(contract_types=["TRAVAUX"])) == "contract_type"
    # Information absente de l'avis : jamais une raison d'exclure
    assert exclusion_reason(c, **tender(departments=[], amount_eur=None)) is None
    assert exclusion_reason(c, **tender(contract_types=[])) is None


def test_nationwide_disables_the_strict_zone_and_scores_full_geography():
    c = Constraints(
        zone_departments=frozenset({"75"}), nationwide=True, strict=frozenset({"intervention_zone"})
    )
    assert exclusion_reason(c, **tender(departments=["971"])) is None
    assert geography_score(["971"], [], nationwide=True) == 1.0
    assert geography_score([], [], nationwide=True) is None  # avis sans lieu : inconnu


def test_declared_sectors_match_descriptors_case_insensitively():
    assert descriptor_scores([["Site internet"], ["Voirie"], []], ["site internet"]) == [1, 0, 0]
    assert descriptor_scores([["Site internet"]], []) == [0.0]


# --- complétude -------------------------------------------------------------------------


def snapshot(**over):
    base = {
        "identity": {"name": "ACME"},
        "domains": {"sectors": [], "sub_sectors": [], "contract_types": []},
        "services": [],
        "skills": [],
        "locations": [],
        "nationwide": None,
        "remote_ok": None,
        "travel_ok": None,
        "capacity": {},
        "preferences": {},
        "references": [],
        "documents": [],
    }
    return base | over


def test_minimal_profile_requires_a_service_or_domain_and_a_zone():
    report = completeness(snapshot())
    assert not report["can_complete"]
    assert len(report["missing_for_completion"]) == 2

    ok = completeness(snapshot(services=[{"name": "Refonte de sites"}], nationwide=True))
    assert ok["can_complete"] and ok["missing_for_completion"] == []


def test_documents_are_never_required():
    profile = snapshot(
        domains={"sectors": ["Site internet"], "sub_sectors": [], "contract_types": []},
        locations=[{"kind": "intervention_zone", "department": "75", "radius_km": None}],
    )
    assert completeness(profile)["can_complete"]


def test_matching_hash_ignores_non_matching_fields():
    a = snapshot(
        services=[
            {
                "name": "X",
                "description": None,
                "deliverables": [],
                "technologies": [],
                "keywords": [],
            }
        ]
    )
    b = a | {"identity": {"name": "ACME", "website": "https://acme.test"}}
    assert stable_hash(matching_inputs(a)) == stable_hash(matching_inputs(b))
    c = a | {"nationwide": True}
    assert stable_hash(matching_inputs(a)) != stable_hash(matching_inputs(c))


# --- validation des étapes --------------------------------------------------------------


def test_step_validation_rejects_incoherent_data():
    with pytest.raises(ValidationError):
        ps.IdentityStep(name="X", siren="123456789", siret="99999999900011")
    with pytest.raises(ValidationError):
        ps.PreferencesStep(strict_criteria=["max_amount"])  # strict sans montant
    with pytest.raises(ValidationError):
        ps.PreferencesStep(min_amount_eur=10, max_amount_eur=5)
    with pytest.raises(ValidationError):
        ps.LocationIn(kind="intervention_zone")  # zone sans département
    with pytest.raises(ValidationError):
        ps.LocationIn(kind="headquarters", department="75", radius_km=10)
    with pytest.raises(ValidationError):
        ps.LocationsStep(
            locations=[ps.LocationIn(kind="headquarters"), ps.LocationIn(kind="headquarters")]
        )
    with pytest.raises(ValidationError):
        ps.OnboardingPatchBody.model_validate({"patch": {"step": "identity", "data": {}}})


def test_departments_are_normalized_and_unknown_stays_none():
    assert ps.LocationIn(kind="intervention_zone", department="2a").department == "2A"
    assert ps.LocationIn(kind="intervention_zone", department="1").department == "01"
    with pytest.raises(ValidationError):
        ps.LocationIn(kind="intervention_zone", department="99")
    cap = ps.CapacityStep()
    assert cap.headcount is None and cap.bid_capacity_per_month is None


def test_patch_body_is_dispatched_on_the_step():
    body = ps.OnboardingPatchBody.model_validate(
        {"patch": {"step": "services", "data": {"services": [{"name": "Audit RGAA"}]}}}
    )
    assert isinstance(body.patch, ps.ServicesPatch)
    assert body.patch.data.services[0].keywords == []


# --- authentification -------------------------------------------------------------------


def test_password_hash_is_argon2id_and_verifies():
    hashed = auth.hash_password("correct horse battery")
    assert hashed.startswith("$argon2id$")
    assert auth.verify_password(hashed, "correct horse battery")
    assert not auth.verify_password(hashed, "wrong password!!")
    assert not auth.verify_password(None, "anything at all")
    assert not auth.verify_password("not-a-hash", "anything at all")


def test_session_tokens_are_stored_hashed():
    assert auth.token_hash("abc") != "abc" and len(auth.token_hash("abc")) == 64


def test_email_normalization_and_validation():
    assert auth.normalize_email("  Jane.Doe@Example.ORG ") == "jane.doe@example.org"
    assert auth.valid_email("a@b.fr")
    assert not auth.valid_email("pas-une-adresse")


# --- documents privés -------------------------------------------------------------------


def test_content_type_comes_from_bytes_not_from_the_name(tmp_path):
    assert private_files.sniff_content_type(b"%PDF-1.7 ...", "x.docx") == "application/pdf"
    with pytest.raises(private_files.RejectedFileError):
        private_files.sniff_content_type(b"MZ\x90\x00", "attestation.pdf")  # exécutable
    with pytest.raises(private_files.RejectedFileError):
        private_files.sniff_content_type(b"PK\x03\x04...", "archive.zip")


def test_store_uses_a_hash_key_and_never_the_user_filename(tmp_path):
    org, company = uuid.uuid4(), uuid.uuid4()
    key, digest = private_files.store(b"%PDF-1.4 test", org, company, uri=f"file://{tmp_path}")
    assert key == f"company-documents/{org}/{company}/{digest}"
    assert private_files.read(key, uri=f"file://{tmp_path}") == b"%PDF-1.4 test"
    with pytest.raises(private_files.RejectedFileError):
        private_files.read("../../etc/passwd", uri=f"file://{tmp_path}")
    assert private_files.safe_display_name("../../etc/passwd") == "passwd"
    with pytest.raises(private_files.RejectedFileError):
        private_files.store(b"", org, company, uri=f"file://{tmp_path}")


# --- SIRENE et BOAMP --------------------------------------------------------------------


def test_sirene_fixture_maps_public_fields_only():
    payload = json.loads((FIXTURES / "sirene/search_480980358.json").read_text())
    company = find_by_siren(payload, "480980358")
    assert company is not None
    assert company.name == "ADIMEO"
    assert company.siret and company.siret.startswith("480980358")
    assert company.naf_code == "63.12Z"
    assert company.size_band == "pme"
    assert company.headquarters_department == "75"
    assert company.active
    assert find_by_siren(payload, "000000000") is None


def test_non_diffusible_fields_are_unknown():
    payload = {
        "results": [
            {
                "siren": "111111111",
                "nom_raison_sociale": "[NON-DIFFUSIBLE]",
                "siege": {"code_postal": "[NON-DIFFUSIBLE]", "departement": None},
                "etat_administratif": "A",
            }
        ]
    }
    company = find_by_siren(payload, "111111111")
    assert company is not None
    assert company.name is None and company.headquarters_postal_code is None


def test_award_search_is_escaped_and_matches_whole_words():
    assert '"' not in odsql_where('ACME" or 1=1').split("search(titulaire, ")[1][1:-2]
    with pytest.raises(ValueError):
        odsql_where("ab")
    record = {"titulaire": ["Groupement ACME / Beta", "ACMEX"]}
    assert awardee_mentions(record, "acme") == ["Groupement ACME / Beta"]


def test_editing_a_declared_reference_text_changes_the_matching_inputs():
    ref = {"id": "r1", "title": "Refonte", "description": "Drupal", "departments": ["75"]}
    before = snapshot(references=[ref])
    after = snapshot(references=[ref | {"description": "WordPress"}])
    assert stable_hash(matching_inputs(before)) != stable_hash(matching_inputs(after))


def test_content_disposition_is_ascii_safe():
    header = private_files.content_disposition('é "x".pdf')
    header.encode("latin-1")  # ne lève pas
    assert 'filename="e x.pdf"' in header and "filename*=UTF-8''%C3%A9" in header


def test_jsonl_lines_are_split_on_newline_only():
    from ingestion.boamp.client import parse_jsonl

    record = {"objet": "Lot 1" + chr(0x2028) + "Lot 2"}
    text = json.dumps(record, ensure_ascii=False) + "\n" + json.dumps(record, ensure_ascii=False)
    assert parse_jsonl(text) == [record, record]


def test_sparse_bm25_matches_the_reference_implementation():
    from ai.matching.bm25 import BM25Index

    docs = [
        "refonte du site internet de la ville",
        "maintenance applicative drupal",
        "travaux de voirie",
        "site intranet drupal et hébergement",
    ]
    index = BM25Index([str(i) for i in range(len(docs))], docs)
    queries = ["refonte site drupal", "hébergement intranet", "rien à voir zzz"]
    expected = [max(index.scores(q)[i] for q in queries) for i in range(len(docs))]
    assert index.max_scores(queries) == pytest.approx(expected)
    assert index.max_scores([]) == [0.0] * len(docs)
