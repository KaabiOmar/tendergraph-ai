import json
from pathlib import Path

from ingestion.common.pii import REDACTED, redact_payload, scrub_text

FIXTURE = Path(__file__).parents[1] / "fixtures/recorded/boamp/export_2026-11-13_sample.json"


def test_scrub_text_removes_emails_and_french_phone_numbers():
    text = "Contact : jean.dupont@ville.fr ou 01 23 45 67 89, +33 6 12 34 56 78."
    assert scrub_text(text) == f"Contact : {REDACTED} ou {REDACTED}, {REDACTED}."


def test_scrub_text_keeps_amounts_and_dates():
    text = "Montant 100000 EUR, date limite 2026-12-08, CPV 72000000, 12 mois."
    assert scrub_text(text) == text


def test_redact_payload_masks_contact_fields_and_contact_names():
    payload = {
        "communication": {"nomContact": "X Y", "adresseMailContact": "x@y.fr"},
        "cac:Contact": {"cbc:Name": "M. Z", "cbc:Telephone": "0102030405"},
        "cac:PartyName": {"cbc:Name": "Mairie de Quelque-Part"},
    }
    out = redact_payload(payload)
    assert out["communication"] == {"nomContact": REDACTED, "adresseMailContact": REDACTED}
    assert out["cac:Contact"] == {"cbc:Name": REDACTED, "cbc:Telephone": REDACTED}
    assert out["cac:PartyName"]["cbc:Name"] == "Mairie de Quelque-Part"


def test_versioned_fixture_contains_no_email_address():
    for record in json.loads(FIXTURE.read_text(encoding="utf-8"))["records"]:
        assert scrub_text(record["donnees"]) == record["donnees"]
