"""Tests de structure du dépôt.

Ils protègent les conventions de sécurité de base : pas de secrets dans les
fichiers d'exemple, fichiers sensibles bien ignorés par Git.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

REQUIRED_DIRS = [
    "docs/architecture",
    "docs/decisions",
    "infrastructure/terraform/bootstrap",
    "infrastructure/terraform/environments/dev",
    "ingestion/boamp",
    "ingestion/ted",
    "streaming/kafka",
    "streaming/spark",
    "ai/matching",
    "ai/reranking",
    "bid_assistant/schemas",
    "bid_assistant/generation",
    "storage/database",
    "tests/e2e",
    "ai/evaluation",
    "backend/app",
    "frontend",
    ".github/workflows",
]

# Motifs de secrets AWS (clé d'accès, clé secrète explicite)
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ASIA[0-9A-Z]{16}"),
    re.compile(r"aws_secret_access_key\s*=", re.IGNORECASE),
]


def test_required_directories_exist():
    missing = [d for d in REQUIRED_DIRS if not (ROOT / d).is_dir()]
    assert not missing, f"Dossiers manquants : {missing}"


def test_gitignore_protects_sensitive_files():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in [".env", "*.tfstate", "*.tfvars", "backend.hcl", "data/"]:
        assert pattern in gitignore, f"{pattern} doit être ignoré par Git"


def test_example_files_contain_no_aws_secrets():
    examples = [ROOT / ".env.example", *ROOT.glob("infrastructure/**/*.example")]
    for path in examples:
        content = path.read_text(encoding="utf-8")
        for pattern in SECRET_PATTERNS:
            assert not pattern.search(content), f"Secret AWS potentiel dans {path}"


def test_aws_region_is_paris():
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "AWS_REGION=eu-west-3" in env
