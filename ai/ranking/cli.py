"""Registre des modèles de classement en ligne de commande.

uv run --env-file .env python -m ai.ranking.cli list
uv run --env-file .env python -m ai.ranking.cli activate <version>
uv run --env-file .env python -m ai.ranking.cli rollback
"""

from __future__ import annotations

import argparse
import json
import sys

from sqlalchemy import select

from ai.ranking import registry
from storage.database.models import RankingModelVersion
from storage.database.session import session_scope


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    act = sub.add_parser("activate")
    act.add_argument("version")
    sub.add_parser("rollback")
    args = parser.parse_args(argv)
    with session_scope() as session:
        if args.command == "list":
            rows = session.scalars(
                select(RankingModelVersion).order_by(RankingModelVersion.created_at)
            ).all()
            for r in rows:
                test = (r.metrics or {}).get("test", {})
                print(
                    json.dumps(
                        {
                            "version": r.version,
                            "active": r.active,
                            "kind": r.kind,
                            "test_nDCG@10": test.get("nDCG@10"),
                            "created_at": r.created_at.isoformat(),
                        },
                        ensure_ascii=False,
                    )
                )
        elif args.command == "activate":
            print(f"actif : {registry.activate(session, args.version).version}")
        else:
            print(f"actif : {registry.rollback(session).version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
