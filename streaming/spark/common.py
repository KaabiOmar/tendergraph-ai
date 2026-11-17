"""Briques partagées par les jobs batch et streaming : session, normalisation d'une
partition, dédoublonnage des versions, vue « dernière version »."""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from storage.lake import layer_path
from streaming.normalization.boamp import normalize_boamp
from streaming.normalization.canonical import SPARK_DDL

SPARK_VERSION = "4.0.5"
KAFKA_PACKAGE = f"org.apache.spark:spark-sql-kafka-0-10_2.13:{SPARK_VERSION}"

IVY_SETTINGS = Path(__file__).resolve().parents[2] / "infrastructure/spark/ivysettings.xml"
# Cache des paquets Spark, indépendant du Data Lake (hors Git : data/)
IVY_DIR = Path(__file__).resolve().parents[2] / "data/ivy"

REJECT_DDL = "source_id STRING, error_type STRING, error_message STRING, raw STRING"


def versions_path() -> str:
    return str(layer_path("silver", "tenders", "versions"))


def latest_path() -> str:
    return str(layer_path("silver", "tenders", "latest"))


def rejects_path() -> str:
    return str(layer_path("silver", "tenders", "_rejected"))


def spark_session(app: str, *, kafka: bool = False):
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.appName(app)
        .master(os.getenv("SPARK_MASTER", "local[*]"))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.ui.enabled", "false")
    )
    if kafka:
        builder = (
            builder.config("spark.jars.packages", KAFKA_PACKAGE)
            .config("spark.jars.ivySettings", str(IVY_SETTINGS))
            .config("spark.jars.ivy", os.getenv("SPARK_IVY_DIR", str(IVY_DIR)))
        )
    return builder.getOrCreate()


def normalize_partition(
    rows: Iterable[tuple[str, datetime]],
) -> Iterator[tuple[bool, dict[str, Any]]]:
    """(json brut, horodatage de collecte) -> (True, ligne canonique) | (False, rejet).

    Même fonction pour le batch (lignes de `bronze/`) et le streaming (payload
    des `TenderEvent`).
    """
    for raw, collected_at in rows:
        try:
            record = json.loads(raw)
            yield True, normalize_boamp(record, collected_at).model_dump()
        except (ValueError, ValidationError, TypeError) as exc:
            source_id = None
            with contextlib.suppress(ValueError, AttributeError):
                source_id = json.loads(raw).get("idweb")
            yield (
                False,
                {
                    "source_id": source_id,
                    "error_type": type(exc).__name__,
                    "error_message": str(exc)[:2000],
                    "raw": raw[:100_000],
                },
            )


def split_normalized(spark, rdd):
    """RDD[(raw, collected_at)] -> (DataFrame canonique, DataFrame des rejets)."""
    results = rdd.mapPartitions(normalize_partition).cache()
    ok = spark.createDataFrame(results.filter(lambda r: r[0]).map(lambda r: r[1]), SPARK_DDL)
    ko = spark.createDataFrame(results.filter(lambda r: not r[0]).map(lambda r: r[1]), REJECT_DDL)
    return ok, ko


def dedupe_versions(df):
    """Une ligne par `(tender_uid, version_hash)` : la première collecte fait foi."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    window = Window.partitionBy("tender_uid", "version_hash").orderBy(F.col("collected_at").asc())
    return df.withColumn("_rn", F.row_number().over(window)).filter("_rn = 1").drop("_rn")


def latest_versions(versions):
    """Vue « dernière version » : la version la plus récemment collectée de chaque avis."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    window = Window.partitionBy("tender_uid").orderBy(
        F.col("collected_at").desc(), F.col("version_hash").desc()
    )
    return (
        versions.withColumn("version_number", F.row_number().over(window.orderBy("collected_at")))
        .withColumn("_rn", F.row_number().over(window))
        .filter("_rn = 1")
        .drop("_rn")
    )
