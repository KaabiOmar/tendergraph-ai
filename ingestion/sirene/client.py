"""API Recherche d'entreprises (données SIRENE publiques, sans clé).

Documentation : https://recherche-entreprises.api.gouv.fr/docs/ — limite
publiée : 7 requêtes par seconde. On ne lit que des champs publics de
l'entreprise ; la liste des dirigeants (données personnelles) n'est jamais
conservée. Le code NAF n'est **pas** une preuve de compétence technique.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ingestion.common.http import PoliteClient

BASE_URL = "https://recherche-entreprises.api.gouv.fr"
SOURCE_URL = "https://annuaire-entreprises.data.gouv.fr/entreprise/{siren}"
_SIZE = {"PME": "pme", "ETI": "eti", "GE": "ge"}  # la catégorie INSEE ne distingue pas la micro


class SireneError(RuntimeError):
    pass


@dataclass(frozen=True)
class SireneCompany:
    siren: str
    name: str | None
    siret: str | None
    legal_form: str | None
    naf_code: str | None
    size_band: str | None
    headquarters_postal_code: str | None
    headquarters_city: str | None
    headquarters_department: str | None
    active: bool

    @property
    def source_url(self) -> str:
        return SOURCE_URL.format(siren=self.siren)


def _public(value: Any) -> str | None:
    """Les champs non diffusibles sont masqués par l'API : on les traite comme inconnus."""
    if value is None:
        return None
    text = str(value).strip()
    return None if not text or "NON-DIFFUSIBLE" in text.upper() else text


def parse_company(result: dict[str, Any]) -> SireneCompany:
    siege = result.get("siege") or {}
    return SireneCompany(
        siren=result["siren"],
        name=_public(result.get("nom_raison_sociale") or result.get("nom_complet")),
        siret=_public(siege.get("siret")),
        legal_form=_public(result.get("nature_juridique")),
        naf_code=_public(result.get("activite_principale")),
        size_band=_SIZE.get(result.get("categorie_entreprise") or ""),
        headquarters_postal_code=_public(siege.get("code_postal")),
        headquarters_city=_public(siege.get("libelle_commune")),
        headquarters_department=_public(siege.get("departement")),
        active=result.get("etat_administratif") == "A",
    )


def find_by_siren(payload: dict[str, Any], siren: str) -> SireneCompany | None:
    for result in payload.get("results", []):
        if result.get("siren") == siren:
            return parse_company(result)
    return None


class SireneClient:
    def __init__(self, http: PoliteClient | None = None, base_url: str = BASE_URL) -> None:
        self._http = http or PoliteClient(requests_per_second=5, max_retries=2, backoff_max=5)
        self._base = base_url.rstrip("/")

    def lookup(self, siren: str) -> SireneCompany | None:
        if not (len(siren) == 9 and siren.isdigit()):
            raise ValueError("SIREN : 9 chiffres")
        try:
            response = self._http.get(f"{self._base}/search", params={"q": siren, "per_page": 5})
        except Exception as exc:  # réseau, retry épuisé
            raise SireneError(f"API Recherche d'entreprises injoignable : {exc}") from exc
        if response.status_code != 200:
            raise SireneError(f"API Recherche d'entreprises : HTTP {response.status_code}")
        return find_by_siren(response.json(), siren)

    def close(self) -> None:
        self._http.close()
