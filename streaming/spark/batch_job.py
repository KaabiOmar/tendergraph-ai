"""Job batch : tout `bronze/boamp/` -> `silver/tenders/{versions,latest}` (reconstruction complète).

    uv run --group streaming python -m streaming.spark.batch_job

L'horodatage de collecte d'un fichier bronze est le `started_at` du rapport
d'exécution du même `run_id` (`_reports/boamp/<run_id>.json`).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from storage.lake import layer_path
from streaming.spark.common import (
    dedupe_versions,
    latest_path,
    latest_versions,
    rejects_path,
    spark_session,
    split_normalized,
    versions_path,
)


def run_timestamps() -> dict[str, datetime]:
    reports = layer_path("_reports", "boamp")
    out = {}
    for path in reports.glob("*.json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        out[report["run_id"]] = datetime.fromisoformat(report["started_at"])
    return out


def main() -> int:
    bronze = layer_path("bronze", "boamp")
    files = sorted(bronze.glob("date=*/*.jsonl"))
    if not files:
        print(f"Aucun fichier dans {bronze}")
        return 1
    stamps = run_timestamps()
    missing = {f.stem for f in files} - stamps.keys()
    if missing:
        print(f"Rapport d'exécution manquant pour {len(missing)} run(s) : {sorted(missing)[:3]}")
        return 1

    spark = spark_session("tendergraph-boamp-batch")
    sc = spark.sparkContext
    stamps_b = sc.broadcast(stamps)
    # wholeTextFiles garde le chemin : le run_id est le nom du fichier.
    # split("\n") et non splitlines() : les avis sont écrits avec ensure_ascii=False
    # et un texte peut contenir U+2028 / U+2029, que splitlines() couperait.
    lines = sc.wholeTextFiles(",".join(str(f) for f in files)).flatMap(
        lambda kv: (
            (line, stamps_b.value[Path(kv[0]).stem]) for line in kv[1].split("\n") if line.strip()
        )
    )
    ok, ko = split_normalized(spark, lines)
    versions = dedupe_versions(ok).cache()
    versions.write.mode("overwrite").partitionBy("source").parquet(versions_path())
    latest_versions(versions).write.mode("overwrite").parquet(latest_path())
    ko.write.mode("overwrite").json(rejects_path())

    stats = {
        "bronze_files": len(files),
        "bronze_lines": lines.count(),
        "versions": versions.count(),
        "tenders_latest": spark.read.parquet(latest_path()).count(),
        "rejected": spark.read.json(rejects_path()).count() if ko.take(1) else 0,
    }
    print(json.dumps(stats, indent=2))
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
