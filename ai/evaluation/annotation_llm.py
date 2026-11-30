"""Notation des avis d'une campagne par un LLM juge, à l'aveugle.

    uv run --env-file .env python -m ai.evaluation.annotation_llm export \\
        --campaign <id> --out <dossier> --batches 4
    uv run --env-file .env python -m ai.evaluation.annotation_llm import \\
        --campaign <id> --model "<modèle>" <fichiers .jsonl>

`export` écrit, par lot d'entreprises, le profil anonymisé et les avis à juger, sans
méthode, rang ni issue réelle (mêmes informations qu'un annotateur humain), avec la
grille `RUBRIC`. `import` enregistre les notes dans `annotation_llm_judgments`, à part
des notes humaines. Le rapport les présente comme « LLM juge », jamais comme des
jugements humains.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select

from backend.app import annotation_service as svc
from storage.database.models import AnnotationItem
from storage.database.session import session_scope

RUBRIC_VERSION = "grille-v1"
RUBRIC = """Tu évalues la pertinence d'un appel d'offres public pour une entreprise, sur
l'unique base de ce qu'elle a déjà remporté (intitulés de ses marchés antérieurs).

Note de 0 à 3 :
- 0 hors sujet : rien à voir avec ses activités.
- 1 adjacent : domaine voisin ; elle pourrait y répondre avec un partenaire ou en
  élargissant un peu son offre.
- 2 pertinent : dans ses compétences ; elle pourrait candidater.
- 3 cœur de métier : exactement le type de marché qu'elle remporte.

Règles :
- juge le métier (nature des prestations, travaux ou fournitures), pas l'acheteur ni
  le lieu ni le montant ;
- un avis d'attribution décrit un marché déjà passé : juge son objet comme s'il
  s'agissait d'un appel d'offres ouvert ;
- ne devine pas : un intitulé trop vague pour conclure vaut au plus 1 ;
- justifie en une phrase courte, en français.

Réponds par une ligne JSON par avis :
{"item_id": "...", "grade": 0, "reason": "..."}"""


def export(campaign_id: uuid.UUID, out: Path, batches: int) -> list[Path]:
    with session_scope() as session:
        items = session.scalars(
            select(AnnotationItem)
            .where(AnnotationItem.campaign_id == campaign_id)
            .order_by(AnnotationItem.position)
        ).all()
        if not items:
            raise SystemExit("campagne vide ou introuvable")
        companies: dict[str, dict] = {}
        notices: dict[str, list[dict]] = defaultdict(list)
        for item in items:
            companies.setdefault(
                item.company_ref, {"company": item.company_label, "profile": item.profile}
            )
            n = item.notice
            notices[item.company_ref].append(
                {
                    "item_id": str(item.id),
                    "title": n.get("title"),
                    "description": n.get("description"),
                    "buyer_name": n.get("buyer_name"),
                    "cpv_codes": n.get("cpv_codes"),
                }
            )
    refs = list(companies)
    out.mkdir(parents=True, exist_ok=True)
    (out / "grille.txt").write_text(RUBRIC + "\n", encoding="utf-8")
    paths = []
    for b in range(batches):
        chunk = refs[b::batches]
        payload = [{**companies[r], "notices": notices[r]} for r in chunk]
        path = out / f"lot-{b + 1}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        paths.append(path)
    return paths


def import_files(campaign_id: uuid.UUID, model: str, files: list[Path]) -> dict:
    rows = []
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    ids = [r["item_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise SystemExit("un avis est noté plusieurs fois")
    with session_scope() as session:
        expected = {
            str(i)
            for i in session.scalars(
                select(AnnotationItem.id).where(AnnotationItem.campaign_id == campaign_id)
            )
        }
        missing = expected - set(ids)
        if missing:
            raise SystemExit(f"{len(missing)} avis sans note : {sorted(missing)[:3]}")
        saved = svc.record_llm_judgments(session, campaign_id, model, RUBRIC_VERSION, rows)
    return {"saved": saved, "model": model, "rubric_version": RUBRIC_VERSION}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--campaign", type=uuid.UUID, required=True)
    e.add_argument("--out", type=Path, required=True)
    e.add_argument("--batches", type=int, default=4)
    i = sub.add_parser("import")
    i.add_argument("--campaign", type=uuid.UUID, required=True)
    i.add_argument("--model", required=True)
    i.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if args.cmd == "export":
        for p in export(args.campaign, args.out, args.batches):
            print(p)
    else:
        print(json.dumps(import_files(args.campaign, args.model, args.files), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
