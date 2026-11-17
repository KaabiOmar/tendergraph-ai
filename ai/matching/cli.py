"""Lance le matching pour l'entreprise de l'organisation (hors API).

uv run --env-file .env python -m ai.matching.cli
"""

from __future__ import annotations

import json
import sys

from sqlalchemy import select

from ai.matching.engine import purge_old_runs, run_matching
from storage.database.models import Company
from storage.database.session import session_scope


def main() -> int:
    with session_scope() as session:
        company = session.scalar(select(Company).order_by(Company.created_at))
        if company is None:
            print("Aucune entreprise : lancer `make demo-profile`")
            return 1
        result = run_matching(session, company.organization_id, company.id)
        purge_old_runs(session, company.organization_id)
        print(
            json.dumps(
                {
                    "match_run_id": str(result.match_run_id),
                    "company": company.name,
                    "candidates": result.candidate_count,
                    "recommendations": len(result.recommendations),
                },
                ensure_ascii=False,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
