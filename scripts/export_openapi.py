"""Exporte le schéma OpenAPI de l'API vers le frontend (source des types TypeScript).

uv run --group backend python -m scripts.export_openapi
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "frontend/src/lib/api/openapi.json"


def render() -> str:
    from backend.app.main import create_app

    return json.dumps(create_app().openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(render(), encoding="utf-8")
    print(f"écrit : {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
