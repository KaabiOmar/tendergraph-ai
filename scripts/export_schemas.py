"""Génère les JSON Schema des événements Kafka depuis les modèles Pydantic.

Usage : uv run python scripts/export_schemas.py
Un test unitaire échoue si les fichiers commités ne sont plus à jour.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ingestion.common.events import DeadLetterEvent, TenderEvent  # noqa: E402

SCHEMA_DIR = ROOT / "streaming" / "kafka" / "schemas"
SCHEMAS = {
    "tender-event.v1.json": TenderEvent,
    "dead-letter-event.v1.json": DeadLetterEvent,
}


def render(model: type) -> str:
    return json.dumps(model.model_json_schema(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    for filename, model in SCHEMAS.items():
        (SCHEMA_DIR / filename).write_text(render(model), encoding="utf-8")
        print(f"écrit : {SCHEMA_DIR.relative_to(ROOT) / filename}")


if __name__ == "__main__":
    main()
