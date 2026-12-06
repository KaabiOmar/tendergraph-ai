"""Chiffrage mensuel de l'infrastructure AWS prévue (`docs/architecture/04-cout-aws.md`).

Les prix viennent de `infrastructure/terraform/pricing/eu-west-3.json` (fichiers
d'offre publics AWS, relus par `scripts/aws_prices.py`) ; les volumes sont mesurés
sur le prototype local ou posés comme hypothèses, écrites dans le rapport. Aucun
chiffre n'est saisi à la main dans le document.

    uv run python -m scripts.aws_cost
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "infrastructure/terraform/pricing/eu-west-3.json"
REPORT = ROOT / "docs/architecture/04-cout-aws.md"

HOURS_FULL = 730  # heures facturées dans un mois moyen
WORKDAYS = 261 / 12  # jours ouvrés par mois en moyenne
DEMO_HOURS = round(11 * WORKDAYS)  # 8 h - 19 h (module scheduler)
ON_DEMAND_HOURS = 40  # allumée à la main pour les tests et les soutenances (hypothèse)
CREDIT_USD = 100
FREE_PLAN_END = "24/12/2026"  # console AWS, relevé le 02/12/2026
INSTANCE = "m7i-flex.large"  # seul type Free Plan avec 8 Gio (t3.large refusé)
ELASTIC_IP = True  # ADR-0021 : adresse fixe, facturée même instance éteinte

# Volumes (mesurés sur le prototype le 01/12/2026, ou hypothèses)
DISK_GB = 30  # données ≈ 2,5 Go (Data Lake 1,8 Go, PostgreSQL 0,5 Go) + images Docker
BACKUP_GB = 3  # Data Lake + dump PostgreSQL, compressés au plus du même ordre
BACKUP_VERSIONS = 2  # versions conservées 14 jours : ≈ 2 copies en moyenne
LOGS_GB = 0.5  # journaux envoyés à CloudWatch par mois (hypothèse)
ALARMS = 1
SCHEDULES = 2 * round(WORKDAYS)


def price(table: dict, name: str, begin: str = "0") -> float:
    for row in table["prices"]:
        if row["name"] == name and (row["begin_range"] or "0") == begin and row["usd"] > 0:
            return row["usd"]
    for row in table["prices"]:
        if row["name"] == name and (row["begin_range"] or "0") == begin:
            return row["usd"]
    raise KeyError(name)


def scenario(table: dict, instance: str | None, hours: int) -> list[tuple[str, str, float]]:
    lines = [
        (
            "S3 sauvegardes (Standard)",
            f"{BACKUP_GB * BACKUP_VERSIONS} Go-mois",
            BACKUP_GB * BACKUP_VERSIONS * price(table, "s3:standard-gb-month"),
        ),
    ]
    if instance is None:
        return lines
    lines += [
        (
            f"EC2 {instance} (Linux, à la demande)",
            f"{hours} h",
            hours * price(table, f"ec2:{instance}"),
        ),
        (
            "Elastic IP (même instance éteinte, ADR-0021)",
            f"{HOURS_FULL} h",
            HOURS_FULL * price(table, "vpc:public-ipv4-hour"),
        )
        if ELASTIC_IP
        else (
            "IPv4 publique (seulement instance allumée)",
            f"{hours} h",
            hours * price(table, "vpc:public-ipv4-hour"),
        ),
        (
            "Disque EBS gp3 chiffré (même éteinte)",
            f"{DISK_GB} Go-mois",
            DISK_GB * price(table, "ebs:gp3-gb-month"),
        ),
        (
            "CloudWatch : journaux ingérés",
            f"{LOGS_GB} Go",
            LOGS_GB * price(table, "cloudwatch:logs-ingest-gb"),
        ),
        ("CloudWatch : alarme", f"{ALARMS}", ALARMS * price(table, "cloudwatch:alarm-month")),
        (
            "EventBridge Scheduler",
            f"{SCHEDULES} appels",
            SCHEDULES * price(table, "scheduler:invocation"),
        ),
    ]
    return lines


def table_md(lines: list[tuple[str, str, float]]) -> list[str]:
    out = ["| Poste | Volume | $/mois |", "|---|---|---|"]
    out += [f"| {name} | {volume} | {cost:.2f} |" for name, volume, cost in lines]
    out.append(f"| **Total** | | **{sum(c for *_, c in lines):.2f}** |")
    return out


def main() -> int:
    table = json.loads(PRICES.read_text(encoding="utf-8"))
    demo = scenario(table, INSTANCE, DEMO_HOURS)
    full = scenario(table, INSTANCE, HOURS_FULL)
    idle = scenario(table, None, 0)
    on_demand = scenario(table, INSTANCE, ON_DEMAND_HOURS)
    demo_total = sum(c for *_, c in demo)

    def months(lines: list[tuple[str, str, float]]) -> str:
        total = sum(c for *_, c in lines)
        return f"{CREDIT_USD / total:.1f} mois" if total else "—"

    sensitivity = [
        (
            it,
            sum(c for *_, c in scenario(table, it, DEMO_HOURS)),
            sum(c for *_, c in scenario(table, it, HOURS_FULL)),
        )
        for it in ("t3.medium", "t3.large", "m7i-flex.large", "t3.xlarge")
    ]
    lines = [
        "# Coût AWS de la démonstration (eu-west-3, Paris)",
        "",
        "> Généré par `python -m scripts.aws_cost` à partir des prix publics AWS relus le "
        f"{table['fetched'][:10]} (`infrastructure/terraform/pricing/eu-west-3.json`, SKU et date "
        "d'effet de chaque ligne). Ne pas éditer à la main. **Rien n'est créé sur AWS** sans "
        "accord explicite de l'équipe sur un `terraform plan`.",
        "",
        "Architecture : ADR-0020 (une instance de démonstration, allumée aux heures de travail, "
        "sauvegardes chiffrées sur S3, pas de NAT Gateway, de Load Balancer ni de base managée) "
        "et ADR-0021 (Elastic IP pour le nom de domaine et le certificat HTTPS).",
        "",
        f"Free Plan : crédits valables jusqu'au {FREE_PLAN_END} ou jusqu'à leur épuisement ; ensuite, "
        "passage en Paid Plan nécessaire (coûts au-delà des crédits facturés).",
        "",
        f"## Démonstration allumée de 8 h à 19 h les jours ouvrés (≈ {DEMO_HOURS} h/mois)",
        "",
        *table_md(demo),
        "",
        f"Sur 6 mois : ≈ {6 * demo_total:.0f} $, pour un crédit d'environ {CREDIT_USD} $ : le crédit "
        f"couvre {months(demo)}. **Ce scénario dépasse le crédit** ; voir le scénario à la demande.",
        "",
        "## Récapitulatif",
        "",
        f"| Scénario | $/mois | Mois couverts par {CREDIT_USD} $ |",
        "|---|---|---|",
        f"| Instance non créée (sauvegardes seules) | {sum(c for *_, c in idle):.2f} | {months(idle)} |",
        f"| À la demande, ≈ {ON_DEMAND_HOURS} h/mois (tests, soutenances) | {sum(c for *_, c in on_demand):.2f} | {months(on_demand)} |",
        f"| Jours ouvrés 8 h - 19 h (≈ {DEMO_HOURS} h/mois) | {demo_total:.2f} | {months(demo)} |",
        f"| En continu (730 h/mois) | {sum(c for *_, c in full):.2f} | {months(full)} |",
        "",
        "Recommandation : créer l'instance sans le module `scheduler` (allumage à la main) "
        "tant que la démonstration n'a pas d'utilisateurs réguliers.",
        "",
        "## Comparaisons",
        "",
        "Allumée en continu (730 h/mois) :",
        "",
        *table_md(full),
        "",
        "Instance non créée (`enable_demo_instance = false`) : sauvegardes seules.",
        "",
        *table_md(idle),
        "",
        "Selon la taille d'instance ($/mois, tout compris) :",
        "",
        "| Instance | 8 h - 19 h jours ouvrés | En continu | Mémoire |",
        "|---|---|---|---|",
        *[
            f"| {it} | {d:.2f} | {f:.2f} | {mem} |"
            for (it, d, f), mem in zip(
                sensitivity,
                (
                    "4 Gio : insuffisant (pic mesuré ≈ 4,5 Gio)",
                    "8 Gio : refusé en Free Plan",
                    "8 Gio : retenu (éligible Free Plan)",
                    "16 Gio : refusé en Free Plan",
                ),
                strict=True,
            )
        ],
        "",
        "## Hypothèses et limites",
        "",
        f"- Mois de {HOURS_FULL} h ; {WORKDAYS:.2f} jours ouvrés en moyenne ; démonstration de 8 h à 19 h.",
        f"- Disque {DISK_GB} Go : données mesurées le 01/12/2026 (Data Lake 1,8 Go, PostgreSQL 0,5 Go, "
        "jeu d'entraînement 0,1 Go) et images Docker.",
        "- Mémoire mesurée : Kafka ≈ 0,9 Gio, PostgreSQL ≈ 0,3 Gio, Spark ≈ 1 Gio pendant une "
        "reconstruction, plus l'API, le modèle e5 et le frontend : pic ≈ 4,5 Gio.",
        f"- Sauvegardes : {BACKUP_GB} Go par copie, {BACKUP_VERSIONS} copies en moyenne (anciennes versions "
        "expirées à 14 jours).",
        f"- Journaux : {LOGS_GB} Go/mois envoyés à CloudWatch (hypothèse, à mesurer).",
        "- Non chiffrés : transfert sortant vers Internet (quelques Go pour une démonstration ; prix "
        "non relu), e-mails SNS (absents du fichier de prix régional), taxes, un éventuel nom de "
        "domaine. Les offres gratuites (Free Tier) ne sont pas déduites : le chiffrage est un majorant.",
        "- Aucun LLM sur AWS : le prototype n'en utilise pas (ADR-0008) ; Bedrock serait un poste à "
        "chiffrer à part.",
        "- Budget mensuel et alertes e-mail : créés par `infrastructure/terraform/bootstrap`.",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"démonstration : {demo_total:.2f} $/mois ; en continu : {sum(c for *_, c in full):.2f} $/mois"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
