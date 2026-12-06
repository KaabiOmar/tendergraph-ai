"""Prix AWS publics (eu-west-3) des ressources prévues, lus dans les fichiers d'offre.

Aucun compte AWS n'est utilisé : les fichiers d'offre sont publics
(`pricing.us-east-1.amazonaws.com/offers/v1.0/aws/<service>/current/eu-west-3/index.json`).
Le fichier EC2 (≈ 250 Mo) est lu en flux, sans être enregistré ; seules les lignes
utiles sont gardées, avec leur SKU et leur date d'effet, dans
`infrastructure/terraform/pricing/eu-west-3.json`. Le chiffrage
(`docs/architecture/04-cout-aws.md`) en est déduit par `scripts/aws_cost.py`.

    uv run --with ijson python -m scripts.aws_prices
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import ijson

REGION = "eu-west-3"
BASE = (
    "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{service}/current/"
    + REGION
    + "/index.json"
)
OUT = Path(__file__).resolve().parents[1] / "infrastructure/terraform/pricing" / f"{REGION}.json"
INSTANCE_TYPES = ("t3.medium", "t3.large", "t3.xlarge", "m7i-flex.large")


def _wanted(service: str, sku_attrs: dict) -> str | None:
    """Nom lisible de la ligne de prix si elle sert au chiffrage, sinon None."""
    a = sku_attrs
    if service == "AmazonEC2":
        if (
            a.get("instanceType") in INSTANCE_TYPES
            and a.get("operatingSystem") == "Linux"
            and a.get("tenancy") == "Shared"
            and a.get("preInstalledSw") == "NA"
            and a.get("capacitystatus") == "Used"
            and a.get("licenseModel") == "No License required"
        ):
            return f"ec2:{a['instanceType']}"
        if (
            a.get("volumeApiName") == "gp3"
            and a.get("productFamily", "Storage")
            and a.get("usagetype", "").endswith("VolumeUsage.gp3")
        ):
            return "ebs:gp3-gb-month"
        if (
            a.get("usagetype", "").endswith("EBS:SnapshotUsage")
            and a.get("productFamily") == "Storage Snapshot"
        ):
            return "ebs:snapshot-gb-month"
    if service == "AmazonVPC" and a.get("usagetype", "").endswith("PublicIPv4:InUseAddress"):
        return "vpc:public-ipv4-hour"
    if (
        service == "AmazonS3"
        and a.get("volumeType") == "Standard"
        and a.get("usagetype", "").endswith("TimedStorage-ByteHrs")
    ):
        return "s3:standard-gb-month"
    if service == "AmazonCloudWatch":
        usage = a.get("usagetype", "")
        if usage.endswith("DataProcessing-Bytes") and a.get("group") == "Ingested Logs":
            return "cloudwatch:logs-ingest-gb"
        if usage.endswith("TimedStorage-ByteHrs") and "Logs" in a.get("productFamily", ""):
            return "cloudwatch:logs-store-gb-month"
        if usage.endswith("CW:AlarmMonitorUsage"):
            return "cloudwatch:alarm-month"
    if service == "AWSEvents" and a.get("usagetype", "").endswith("ScheduledInvocation"):
        return "scheduler:invocation"
    # SNS : les notifications e-mail n'ont pas de ligne dans le fichier régional ;
    # quelques alertes par mois, non chiffrées ici
    return None


def read(service: str) -> list[dict]:
    with urllib.request.urlopen(BASE.format(service=service), timeout=600) as response:  # noqa: S310 — URL AWS fixe
        products: dict[str, str] = {}
        for sku, product in ijson.kvitems(response, "products"):
            name = _wanted(
                service,
                {
                    **product.get("attributes", {}),
                    "productFamily": product.get("productFamily", ""),
                },
            )
            if name:
                products[sku] = name
    rows = []
    with urllib.request.urlopen(BASE.format(service=service), timeout=600) as response:  # noqa: S310
        for sku, offers in ijson.kvitems(response, "terms.OnDemand"):
            if sku not in products:
                continue
            for offer in offers.values():
                for dim in offer["priceDimensions"].values():
                    rows.append(
                        {
                            "name": products[sku],
                            "sku": sku,
                            "unit": dim["unit"],
                            "usd": float(dim["pricePerUnit"]["USD"]),
                            "begin_range": dim.get("beginRange"),
                            "description": dim["description"],
                            "effective": offer["effectiveDate"],
                        }
                    )
    return rows


def main() -> int:
    rows = []
    for service in ("AmazonEC2", "AmazonVPC", "AmazonS3", "AmazonCloudWatch", "AWSEvents"):
        found = read(service)
        print(f"{service}: {len(found)} ligne(s)", flush=True)
        rows += found
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "region": REGION,
                "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
                "prices": rows,
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"écrit : {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
