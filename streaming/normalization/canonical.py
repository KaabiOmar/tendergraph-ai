"""Schéma canonique d'une version d'avis (contrat `silver/`, documenté dans
`docs/data/tender-schema.md`).

Une ligne = une version `(tender_uid, version_hash)`. Aucun champ ne contient de
donnée personnelle : noms, e-mails et téléphones de contacts restent en bronze.
Les titulaires des avis d'attribution ne sont pas recopiés non plus (une
entreprise individuelle porte le nom d'une personne).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CANONICAL_VERSION = "1.2"  # 1.1 : notice_identifier ; 1.2 : terms_json (conditions et critères)


class CanonicalTender(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1.2"] = CANONICAL_VERSION
    tender_uid: str
    source: Literal["boamp", "ted"]
    source_id: str
    version_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    collected_at: datetime
    notice_type: str | None = None
    notice_type_label: str | None = None
    payload_format: str | None = None
    title: str
    description: str | None = None
    buyer_name: str | None = None
    published_on: date
    deadline_at: datetime | None = None
    departments: list[str] = Field(default_factory=list)
    cpv_codes: list[str] = Field(default_factory=list)
    descriptors: list[str] = Field(default_factory=list)
    contract_types: list[str] = Field(default_factory=list)
    procedure: str | None = None
    estimated_amount_eur: float | None = None
    linked_notices: list[str] = Field(default_factory=list)
    official_url: str | None = None
    # Identifiant eForms (UUID) : le même sur BOAMP et TED pour un avis publié aux deux
    notice_identifier: str | None = None
    # Conditions de participation et critères d'attribution lus dans l'avis
    # (`ai.extraction.notice_terms.NoticeTerms`, sérialisé en JSON)
    terms_json: str | None = None


# Schéma Spark équivalent (DDL), gardé à côté du modèle pour éviter toute dérive ;
# un test vérifie que les deux listent les mêmes champs.
SPARK_DDL = """
schema_version STRING, tender_uid STRING, source STRING, source_id STRING,
version_hash STRING, collected_at TIMESTAMP, notice_type STRING,
notice_type_label STRING, payload_format STRING, title STRING, description STRING,
buyer_name STRING, published_on DATE, deadline_at TIMESTAMP,
departments ARRAY<STRING>, cpv_codes ARRAY<STRING>, descriptors ARRAY<STRING>,
contract_types ARRAY<STRING>, procedure STRING, estimated_amount_eur DOUBLE,
linked_notices ARRAY<STRING>, official_url STRING, notice_identifier STRING, terms_json STRING
"""
