"""Test de fumée : les trois sources publiques répondent-elles réellement ?

Ce script n'est PAS un collecteur. Il envoie une seule requête minimale à chaque
API, affiche le code HTTP, la latence et les clés de premier niveau de la
réponse, sans présumer du schéma détaillé (documenté lors de l'écriture des collecteurs).

Endpoints vérifiés dans la documentation publique le 22/10/2026 :
- BOAMP  : Opendatasoft Explore v2.1, dataset `boamp`, GET .../records
- TED    : Search API v3, POST /v3/notices/search (anonyme, sans clé)
- SIRENE : API Recherche d'entreprises, GET /search (7 req/s max par IP)

Points À VÉRIFIER avant d'écrire les collecteurs (ne pas considérer comme acquis) :
- TED : syntaxe exacte de la requête experte et noms de champs. Si TED renvoie
  400, le message d'erreur indique le champ fautif ; valider la requête sur
  https://ted.europa.eu/en/search/expert-search

Usage :
    uv run python scripts/smoke_sources.py
    uv run python scripts/smoke_sources.py --save-samples   # écrit data/samples/
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

TIMEOUT = httpx.Timeout(30.0, connect=10.0)


@dataclass
class Check:
    name: str
    method: str
    url: str
    params: dict[str, Any] | None = None
    body: dict[str, Any] | None = None


def build_checks() -> list[Check]:
    boamp = os.getenv(
        "BOAMP_API_BASE_URL", "https://boamp-datadila.opendatasoft.com/api/explore/v2.1"
    )
    ted = os.getenv("TED_API_BASE_URL", "https://api.ted.europa.eu")
    sirene = os.getenv(
        "RECHERCHE_ENTREPRISES_API_BASE_URL", "https://recherche-entreprises.api.gouv.fr"
    )
    since = (date.today() - timedelta(days=7)).strftime("%Y%m%d")
    return [
        Check(
            name="BOAMP (Opendatasoft v2.1)",
            method="GET",
            url=f"{boamp}/catalog/datasets/boamp/records",
            params={"limit": 1},
        ),
        Check(
            name="TED (Search API v3)",
            method="POST",
            url=f"{ted}/v3/notices/search",
            # À VÉRIFIER : alias "PD" (date de publication) et champ
            # "publication-number" d'après la documentation de recherche experte.
            body={
                "query": f"PD>={since}",
                "fields": ["publication-number"],
                "limit": 1,
                "page": 1,
            },
        ),
        Check(
            name="Recherche d'entreprises (SIRENE)",
            method="GET",
            url=f"{sirene}/search",
            params={"q": "conseil informatique", "per_page": 1},
        ),
    ]


def run_check(client: httpx.Client, check: Check, samples_dir: Path | None) -> bool:
    start = time.perf_counter()
    try:
        response = client.request(check.method, check.url, params=check.params, json=check.body)
    except httpx.HTTPError as exc:
        print(f"✘ {check.name}: erreur réseau ({exc.__class__.__name__}: {exc})")
        return False
    elapsed_ms = (time.perf_counter() - start) * 1000

    if response.status_code != 200:
        print(f"✘ {check.name}: HTTP {response.status_code} en {elapsed_ms:.0f} ms")
        print(f"   Réponse (tronquée) : {response.text[:500]}")
        return False

    try:
        payload = response.json()
    except json.JSONDecodeError:
        print(f"✘ {check.name}: HTTP 200 mais réponse non JSON")
        return False

    keys = sorted(payload.keys()) if isinstance(payload, dict) else type(payload).__name__
    print(f"✔ {check.name}: HTTP 200 en {elapsed_ms:.0f} ms — clés : {keys}")

    if samples_dir is not None:
        samples_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        slug = check.name.split(" ")[0].lower().replace("'", "")
        out = samples_dir / f"{slug}_{stamp}.json"
        record = {
            "_meta": {
                "source": check.name,
                "url": check.url,
                "params": check.params,
                "body": check.body,
                "collected_at": stamp,
                "note": "Réponse RÉELLE enregistrée, non modifiée.",
            },
            "response": payload,
        }
        out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"   échantillon enregistré : {out}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--save-samples",
        action="store_true",
        help="Enregistre les réponses réelles dans data/samples/ (non versionné)",
    )
    args = parser.parse_args()

    user_agent = os.getenv("HTTP_USER_AGENT", "TenderGraphAI-ESGI-M2/0.1")
    samples_dir = Path("data/samples") if args.save_samples else None

    results = []
    with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": user_agent}) as client:
        for check in build_checks():
            results.append(run_check(client, check, samples_dir))
            time.sleep(0.5)  # courtoisie envers les API publiques

    passed = sum(results)
    print(f"\n{passed}/{len(results)} sources joignables.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
