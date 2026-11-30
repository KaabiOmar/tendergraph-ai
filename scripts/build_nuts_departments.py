"""Construit `streaming/normalization/data/nuts3_departments.json` à partir des données.

La table NUTS 3 -> département n'est pas écrite à la main : elle est apprise sur les
avis qui donnent les deux à la fois, ce qui la rend vérifiable :
- avis BOAMP au format eForms : code NUTS (`cbc:CountrySubentityCode`) + `code_departement` ;
- avis TED : `place-of-performance-subdiv-lot` + code postal du lieu d'exécution.

Seuls les avis à un seul code NUTS et un seul département comptent ; un code n'est
retenu que si 85 % au moins de ses observations désignent le même département.

    uv run python -m scripts.build_nuts_departments
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import date

from ai.matching.scoring import normalize_department
from storage.lake import layer_path
from streaming.normalization.ted import NUTS_TABLE, department_of_postcode

# 85 % : quelques avis multi-sites portent le NUTS d'un lieu et le département d'un autre
AGREEMENT = 0.85


def _subentity_codes(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "cbc:CountrySubentityCode":
                text = item.get("#text") if isinstance(item, dict) else item
                if isinstance(text, str):
                    yield text
            yield from _subentity_codes(item)
    elif isinstance(value, list):
        for item in value:
            yield from _subentity_codes(item)


def _as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def observations() -> tuple[dict[str, Counter], Counter]:
    pairs: dict[str, Counter] = defaultdict(Counter)
    used = Counter()
    for path in sorted(layer_path("bronze", "boamp").glob("date=*/*.jsonl")):
        for line in path.read_text(encoding="utf-8").split("\n"):
            if '"EFORMS' not in line:
                continue
            record = json.loads(line)
            raw = record.get("donnees")
            data = json.loads(raw) if isinstance(raw, str) else raw
            codes = {c for c in _subentity_codes(data) if c.startswith("FR") and len(c) == 5}
            deps = {
                normalize_department(str(d)) for d in _as_list(record.get("code_departement")) if d
            }
            if len(codes) == 1 and len(deps) == 1:
                pairs[codes.pop()][deps.pop()] += 1
                used["boamp"] += 1
    for path in sorted(layer_path("bronze", "ted").glob("date=*/*.jsonl")):
        for line in path.read_text(encoding="utf-8").split("\n"):
            if not line.strip():
                continue
            record = json.loads(line)
            codes = {
                c for c in _as_list(record.get("place-of-performance-subdiv-lot")) if len(c) == 5
            }
            deps = {
                d
                for d in map(
                    department_of_postcode,
                    _as_list(record.get("place-of-performance-post-code-lot")),
                )
                if d
            }
            if len(codes) == 1 and len(deps) == 1 and next(iter(codes)).startswith("FR"):
                pairs[codes.pop()][deps.pop()] += 1
                used["ted"] += 1
    return pairs, used


def main() -> int:
    pairs, used = observations()
    table, rejected = {}, {}
    for code, counts in sorted(pairs.items()):
        dep, n = counts.most_common(1)[0]
        if n / sum(counts.values()) >= AGREEMENT:
            table[code] = dep
        else:
            rejected[code] = dict(counts.most_common(3))
    out = {
        "built_on": date.today().isoformat(),
        "method": f"avis à un seul NUTS 3 et un seul département ; accord ≥ {AGREEMENT:.0%}",
        "observations": dict(used),
        "support": {code: sum(pairs[code].values()) for code in table},
        "rejected": rejected,
        "departments": table,
    }
    NUTS_TABLE.parent.mkdir(parents=True, exist_ok=True)
    NUTS_TABLE.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"codes": len(table), "rejected": rejected, "observations": dict(used)},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
