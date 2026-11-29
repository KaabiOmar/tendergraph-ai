"""Client de l'API BOAMP (Opendatasoft Explore v2.1, dataset `boamp`, sans clé).

Vérifié sur l'API réelle le 17/11/2026 :
- `/records` refuse `offset + limit > 10000` (InvalidRESTParameterError) ;
- `/exports/jsonl` n'a pas cette limite : un appel renvoie tous les avis d'un jour
  (maximum observé sur 12 mois : 714 avis le 25/06/2026) ;
- le filtre de date s'écrit `dateparution=date'AAAA-MM-JJ'`.

La collecte se fait donc par tranche d'un jour via l'export.
"""

from __future__ import annotations

import json
import os
from datetime import date
from typing import Any

from ingestion.common.http import PoliteClient

DEFAULT_BASE_URL = "https://boamp-datadila.opendatasoft.com/api/explore/v2.1"
DATASET = "boamp"
# Quota observé : 2 000 000 appels/jour (en-têtes X-RateLimit-*). On reste très en dessous.
REQUESTS_PER_SECOND = 2.0


class BoampClient:
    def __init__(self, http: PoliteClient | None = None, base_url: str | None = None) -> None:
        self._http = http or PoliteClient(requests_per_second=REQUESTS_PER_SECOND)
        base = base_url or os.getenv("BOAMP_API_BASE_URL", DEFAULT_BASE_URL)
        self.export_url = f"{base.rstrip('/')}/catalog/datasets/{DATASET}/exports/jsonl"

    def export_day(self, day: date, extra_where: str | None = None) -> list[dict[str, Any]]:
        """Tous les avis publiés un jour donné, tels que renvoyés par l'API."""
        where = f"dateparution=date'{day.isoformat()}'"
        if extra_where:
            where = f"{where} and ({extra_where})"
        return self.export_where(where)

    def export_where(self, where: str) -> list[dict[str, Any]]:
        """Export d'une requête ODSQL arbitraire (collecte ciblée, sans limite de 10 000)."""
        response = self._http.get(self.export_url, params={"where": where})
        return parse_jsonl(response.text)

    def close(self) -> None:
        self._http.close()


def parse_jsonl(text: str) -> list[dict[str, Any]]:
    records = []
    # split("\n") et non splitlines() : U+2028 / U+2029 peuvent figurer dans un texte
    for line in text.split("\n"):
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records
