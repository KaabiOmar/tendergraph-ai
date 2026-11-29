"""Corpus d'entraînement : avis d'attribution BOAMP réels (qui a remporté quoi).

Vérité terrain prévue par `docs/technical/evaluation.md` : un avis d'attribution
dit quelle entreprise a remporté quel marché. On l'utilise sous la même forme
que les appels d'offres du produit (titre, description, descripteurs, CPV,
départements, montant), si bien que les caractéristiques du modèle sont
calculées exactement comme en production.

Collecte, un fichier par mois (`bronze/boamp_awards/month=AAAA-MM.jsonl`) :

    uv run --env-file .env --group ml python -m ai.training.awards_dataset --months 24
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ingestion.boamp.client import BoampClient
from storage.lake import layer_path
from streaming.normalization.boamp import as_list, normalize_boamp
from streaming.normalization.canonical import CanonicalTender

# Formes juridiques et mots vides retirés pour rapprocher les graphies d'un même titulaire
_LEGAL = {
    "SA",
    "SAS",
    "SASU",
    "SARL",
    "EURL",
    "SNC",
    "SCOP",
    "SCIC",
    "SCA",
    "SEM",
    "SPL",
    "GIE",
    "EI",
    "EIRL",
    "SELARL",
    "SCS",
    "ETS",
    "ETABLISSEMENTS",
    "STE",
    "SOCIETE",
    "FRANCE",
    "ET",
    "DE",
    "DU",
    "DES",
    "LA",
    "LE",
    "LES",
    "L",
    "D",
}
# « et » ne sépare pas : il fait partie de nombreuses raisons sociales (« X et Fils »)
_SEPARATORS = re.compile(r"\s*(?:/|\+|;|\bmandataire\b|\bco-?traitant\b)\s*", re.IGNORECASE)
# Clés trop génériques pour identifier une entreprise
_GENERIC = {"FILS", "ASSOCIES", "PARTNERS", "CONSEIL", "SERVICES", "GROUPE", "ENTREPRISE"}


def months_back(n: int, today: date | None = None) -> list[tuple[date, date]]:
    """Les `n` derniers mois complets ou en cours, du plus ancien au plus récent."""
    today = today or date.today()
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        start = date(y, m, 1)
        end = date(y + (m == 12), m % 12 + 1, 1)
        out.append((start, end))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


def collect(months: int, client: BoampClient | None = None, force: bool = False) -> dict:
    client = client or BoampClient()
    root = layer_path("bronze", "boamp_awards")
    root.mkdir(parents=True, exist_ok=True)
    stats = {}
    try:
        for start, end in months_back(months):
            path = root / f"month={start:%Y-%m}.jsonl"
            # Les mois passés ne changent plus : on ne recollecte que le mois courant
            if path.exists() and not force and end <= date.today().replace(day=1):
                stats[f"{start:%Y-%m}"] = "cache"
                continue
            records = client.export_where(
                f"nature='ATTRIBUTION' and dateparution>=date'{start}' and dateparution<date'{end}'"
            )
            tmp = path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                for r in records:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            tmp.replace(path)
            stats[f"{start:%Y-%m}"] = len(records)
    finally:
        client.close()
    return stats


def awardee_key(name: str) -> str | None:
    """Clé de rapprochement d'un titulaire : majuscules, sans accents ni forme juridique."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().upper()
    words = [w for w in re.split(r"[^A-Z0-9]+", text) if w and w not in _LEGAL]
    key = " ".join(words)
    return key if len(key) >= 3 and key not in _GENERIC else None


def awardees(record: dict[str, Any]) -> set[str]:
    """Titulaires distincts d'un avis ; un groupement compte pour chacun de ses membres."""
    keys = set()
    for raw in as_list(record.get("titulaire")):
        text = str(raw).strip()
        text = re.sub(
            r"^\s*groupement\s*(momentan[ée]\s*)?(d'entreprises\s*)?:?", "", text, flags=re.I
        )
        for part in _SEPARATORS.split(text):
            key = awardee_key(part)
            if key:
                keys.add(key)
    return keys


@dataclass
class Award:
    tender: CanonicalTender
    awardees: set[str] = field(default_factory=set)

    @property
    def uid(self) -> str:
        return self.tender.tender_uid


def load_awards(root: Path | None = None) -> list[Award]:
    """Avis d'attribution collectés, dédoublonnés par identifiant BOAMP, triés par date."""
    root = root or layer_path("bronze", "boamp_awards")
    seen: dict[str, Award] = {}
    now = datetime.now(UTC)
    for path in sorted(root.glob("month=*.jsonl")):
        # split("\n") et non splitlines() : U+2028 peut apparaître dans un texte d'avis
        for line in path.read_text(encoding="utf-8").split("\n"):
            if not line.strip():
                continue
            record = json.loads(line)
            names = awardees(record)
            if not names:
                continue
            try:
                tender = normalize_boamp(record, now)
            except ValueError:  # avis inexploitable (sans titre...) : écarté, compté ailleurs
                continue
            seen.setdefault(tender.tender_uid, Award(tender, names))
    return sorted(seen.values(), key=lambda a: a.tender.published_on)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--months", type=int, default=24)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(collect(args.months, force=args.force), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
