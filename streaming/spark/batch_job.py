"""Job batch : tout `bronze/{boamp,ted}/` -> `silver/tenders/{versions,latest}` (reconstruction).

    uv run --group streaming python -m streaming.spark.batch_job

L'horodatage de collecte d'un fichier bronze est le `started_at` du rapport
d'exécution du même `run_id` (`_reports/<source>/<run_id>.json`).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from storage.lake import layer_path
from streaming.spark.common import (
    SOURCES,
    dedupe_versions,
    latest_path,
    latest_versions,
    rejects_path,
    spark_session,
    split_normalized,
    versions_path,
)


def run_timestamps(source: str = "boamp") -> dict[str, datetime]:
    reports = layer_path("_reports", source)
    out = {}
    for path in reports.glob("*.json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        out[report["run_id"]] = datetime.fromisoformat(report["started_at"])
    return out


def main() -> int:
    files: dict[str, list[Path]] = {}
    stamps: dict[str, datetime] = {}
    for source in SOURCES:
        found = sorted(layer_path("bronze", source).glob("date=*/*.jsonl"))
        if not found:
            continue
        source_stamps = run_timestamps(source)
        missing = {f.stem for f in found} - source_stamps.keys()
        if missing:
            print(f"{source} : rapport manquant pour {len(missing)} run(s) : {sorted(missing)[:3]}")
            return 1
        files[source] = found
        stamps.update(source_stamps)
    if not files:
        print(f"Aucun fichier dans {layer_path('bronze')}")
        return 1

    spark = spark_session("tendergraph-tenders-batch")
    sc = spark.sparkContext
    stamps_b = sc.broadcast(stamps)
    # wholeTextFiles garde le chemin : le run_id est le nom du fichier, la source le
    # dossier `bronze/<source>/`. split("\n") et non splitlines() : les avis sont écrits
    # avec ensure_ascii=False et un texte peut contenir U+2028 / U+2029.
    lines = sc.union(
        [
            sc.wholeTextFiles(",".join(str(f) for f in paths)).flatMap(
                lambda kv, source=source: (
                    (line, stamps_b.value[Path(kv[0]).stem], source)
                    for line in kv[1].split("\n")
                    if line.strip()
                )
            )
            for source, paths in files.items()
        ]
    )
    ok, ko = split_normalized(spark, lines)
    versions = dedupe_versions(ok).cache()
    versions.write.mode("overwrite").partitionBy("source").parquet(versions_path())
    latest_versions(versions).write.mode("overwrite").parquet(latest_path())
    ko.write.mode("overwrite").json(rejects_path())

    stats = {
        "bronze_files": {source: len(paths) for source, paths in files.items()},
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
