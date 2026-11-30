"""Création d'une campagne d'annotation et rapport (`ai/evaluation/reports/annotation.md`).

    uv run --env-file .env --group ml python -m ai.evaluation.annotation_campaign create \\
        --organization "<nom de l'organisation>" --companies 20 --depth 10
    uv run --env-file .env --group ml python -m ai.evaluation.annotation_campaign report \\
        --campaign <id>

La campagne appartient à l'organisation désignée : ses membres jugent les avis dans
l'application (page « Annotation »). Le rapport n'est jamais écrit à la main.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from ai.evaluation.annotation_metrics import METHODS
from ai.evaluation.annotation_pool import SEED, build_pool
from ai.ranking import registry
from ai.training.train import load
from backend.app import annotation_service as svc
from storage.database.models import Organization
from storage.database.session import session_scope
from storage.lake import lake_root

REPORT = Path(__file__).parent / "reports" / "annotation.md"


def create(organization: str, companies: int, depth: int, name: str | None) -> dict:
    data = lake_root().parent / "training"
    with session_scope() as session:
        org = session.scalar(select(Organization).where(Organization.name == organization))
        if org is None:
            raise SystemExit(f"organisation introuvable : {organization}")
        model = registry.active_model(session)
        row = registry.active_row(session)
        model_scores = model.predict_proba(load(data, "test")["X"]) if model else None
        items = build_pool(data, model_scores, companies=companies, depth=depth)
        protocol = {
            "companies": len({i.company_ref for i in items}),
            "seed": SEED,
            "depth": depth,
            "methods": {m: label for m, label in METHODS.items() if m != "model" or model},
            "model_version": str(row.id) if row else None,
            "split": "test (entreprises jamais vues à l'entraînement, avis publiés après T2)",
            "scale": "0 hors sujet, 1 adjacent, 2 pertinent, 3 cœur de métier",
            "created": datetime.now(UTC).isoformat(),
        }
        campaign = svc.create_campaign(
            session,
            org.id,
            name or f"Classement Discovery — {companies} entreprises, top {depth}",
            protocol,
            items,
        )
        return {"campaign_id": str(campaign.id), "items": len(items), "companies": companies}


def write_report(campaign_id: uuid.UUID) -> dict:
    with session_scope() as session:
        from storage.database.models import AnnotationCampaign

        c = session.get(AnnotationCampaign, campaign_id)
        if c is None:
            raise SystemExit("campagne introuvable")
        rep = svc.report(session, c.organization_id, campaign_id)
    lines = [
        "# Évaluation humaine du classement (annotation)",
        "",
        "> Généré par `python -m ai.evaluation.annotation_campaign report`. Ne pas éditer à la main.",
        "",
        f"Campagne : {rep['campaign']['name']} — {rep['judged_items']} avis jugés sur {rep['items']}, "
        f"{rep['annotators']} annotateur(s).",
        "",
        f"Protocole : {json.dumps(rep['campaign']['protocol'], ensure_ascii=False)}",
        "",
        "Échelle : 0 hors sujet, 1 adjacent, 2 pertinent, 3 cœur de métier ; pertinent = note ≥ 2 ;",
        "note d'un avis = moyenne des annotateurs. Les avis non encore jugés sont ignorés.",
        "",
        "| Méthode | Entreprises | P@5 | P@10 | MRR | nDCG@10 |",
        "|---|---|---|---|---|---|",
    ]
    for m in rep["methods"].values():
        lines.append(
            f"| {m['label']} | {m['companies']} | {m['P@5']} | {m['P@10']} | {m['MRR']} | {m['nDCG@10']} |"
        )
    a = rep["agreement"]
    lines += [
        "",
        "## Accord entre annotateurs",
        "",
        "Pas encore deux annotateurs sur les mêmes avis."
        if not a
        else (
            f"{a['items']} avis jugés par les deux : accord exact {a['exact']}, à un point près "
            f"{a['within_one']}, sur « pertinent » {a['relevant_agreement']}, kappa pondéré "
            f"{a['weighted_kappa']}."
        ),
        "",
        "## Contrôle",
        "",
        f"Avis réellement remportés parmi les avis jugés : {rep['won_judged']}, dont "
        f"{rep['won_judged_relevant']} jugés pertinents (les annotateurs ne le savaient pas).",
    ]
    llm = rep.get("llm")
    if llm:
        lines += [
            "",
            f"## LLM juge ({llm['model']}, {llm['rubric_version']}) — à part des notes humaines",
            "",
            f"Un modèle de langue a noté {llm['judged_items']} avis à l'aveugle, avec la même grille et les mêmes",
            "informations qu'un annotateur humain (`ai/evaluation/annotation_llm.py`). **Ce ne sont pas des",
            "jugements humains** : ces chiffres mesurent l'avis d'un LLM, utile tant qu'aucune annotation humaine",
            "ne les confirme ou ne les corrige.",
            "",
            "| Méthode | Entreprises | P@5 | P@10 | MRR | nDCG@10 |",
            "|---|---|---|---|---|---|",
        ]
        for m in llm["methods"].values():
            lines.append(
                f"| {m['label']} | {m['companies']} | {m['P@5']} | {m['P@10']} | {m['MRR']} | {m['nDCG@10']} |"
            )
        h = llm["agreement_with_humans"]
        lines += [
            "",
            f"Contrôle : {llm['won_judged']} avis réellement remportés notés par le LLM, dont "
            f"{llm['won_judged_relevant']} jugés pertinents.",
            "",
            "Accord avec les humains : "
            + (
                "aucun avis noté par les deux à ce jour."
                if not h
                else f"{h['items']} avis, accord exact {h['exact']}, à un point près {h['within_one']}, "
                f"sur « pertinent » {h['relevant_agreement']}, kappa pondéré {h['weighted_kappa']}."
            ),
        ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rep


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--organization", required=True)
    c.add_argument("--companies", type=int, default=20)
    c.add_argument("--depth", type=int, default=10)
    c.add_argument("--name")
    r = sub.add_parser("report")
    r.add_argument("--campaign", required=True, type=uuid.UUID)
    args = parser.parse_args(argv)
    if args.cmd == "create":
        print(
            json.dumps(
                create(args.organization, args.companies, args.depth, args.name), ensure_ascii=False
            )
        )
    else:
        rep = write_report(args.campaign)
        print(json.dumps({k: rep[k] for k in ("items", "judged_items", "annotators")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
