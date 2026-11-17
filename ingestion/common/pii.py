"""Données personnelles (RGPD) : elles restent en `bronze/` et ne passent jamais plus loin.

Deux outils :
- `redact_payload` : masque récursivement les champs de contact connus d'un avis
  brut (utilisé pour les fixtures versionnées et par la normalisation) ;
- `scrub_text` : retire e-mails et numéros de téléphone d'un texte libre.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

# Clés observées dans les avis BOAMP réels (FNSimple, MAPA, eForms) portant des
# coordonnées de personnes physiques.
PII_KEYS = frozenset(
    {
        "nomContact",
        "adresseMailContact",
        "telContact",
        "mel",
        "tel",
        "fax",
        "nom",  # correspondantPRM/nom (MAPA)
        "cbc:Telephone",
        "cbc:Telefax",
        "cbc:ElectronicMail",
    }
)
# Sous `cac:Contact` (eForms), `cbc:Name` est le nom d'une personne.
CONTACT_CONTAINERS = frozenset({"cac:Contact", "correspondantPRM", "coord"})

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?<!\d)(?:\+33\s?|0033\s?|0)[1-9](?:[\s.-]?\d{2}){4}(?!\d)")


def scrub_text(text: str) -> str:
    return PHONE_RE.sub(REDACTED, EMAIL_RE.sub(REDACTED, text))


def redact_payload(value: Any, *, _in_contact: bool = False) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in PII_KEYS or (_in_contact and key == "cbc:Name"):
                out[key] = REDACTED
            else:
                out[key] = redact_payload(item, _in_contact=key in CONTACT_CONTAINERS)
        return out
    if isinstance(value, list):
        return [redact_payload(v, _in_contact=_in_contact) for v in value]
    if isinstance(value, str):
        return scrub_text(value)
    return value
