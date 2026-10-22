from scripts.export_schemas import SCHEMA_DIR, SCHEMAS, render


def test_committed_json_schemas_are_up_to_date():
    for filename, model in SCHEMAS.items():
        path = SCHEMA_DIR / filename
        assert path.exists(), f"{filename} absent : lancer scripts/export_schemas.py"
        assert path.read_text(encoding="utf-8") == render(model), (
            f"{filename} obsolète : lancer `uv run python scripts/export_schemas.py`"
        )
