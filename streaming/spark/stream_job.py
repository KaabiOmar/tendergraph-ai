"""Job Spark Structured Streaming : `tenders.raw.{boamp,ted}` -> `silver/` + `tenders.normalized`.

    uv run --group streaming python -m streaming.spark.stream_job            # availableNow
    uv run --group streaming python -m streaming.spark.stream_job --continuous

Chaque micro-batch :
1. valide l'enveloppe `TenderEvent` (sinon -> `tenders.dead-letter`) ;
2. normalise le payload avec **la même fonction** que le batch ;
3. n'ajoute à `silver/tenders/versions` que les versions absentes (idempotent :
   un rejeu Kafka ne crée pas de doublon) ;
4. publie ces nouvelles versions sur `tenders.normalized` (clé = tender_uid) ;
5. recalcule la vue `silver/tenders/latest`.

Les offsets sont dans le checkpoint (`_state/checkpoints/boamp-normalize`) :
après un arrêt, le job reprend où il en était.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from ingestion.common.events import DeadLetterEvent, TenderEvent
from storage.lake import layer_path
from streaming.kafka.topics import topic
from streaming.normalization.canonical import CanonicalTender
from streaming.spark.common import (
    dedupe_versions,
    latest_path,
    latest_versions,
    spark_session,
    split_normalized,
    versions_path,
)

RAW_TOPICS = ("tenders.raw.boamp", "tenders.raw.ted")
NORMALIZED_TOPIC = "tenders.normalized"
DEAD_LETTER_TOPIC = "tenders.dead-letter"
MAX_REQUEST_BYTES = "5000000"


def parse_event(key, value, partition, offset, origin_topic: str = "tenders.raw.boamp"):
    """(True, (payload_json, collected_at, source)) ou (False, DeadLetterEvent JSON)."""
    text = value.decode("utf-8", errors="replace") if value is not None else ""
    try:
        event = TenderEvent.model_validate_json(text)
        payload = json.dumps(event.payload, ensure_ascii=False)
        return True, (payload, event.collected_at, event.source)
    except (ValidationError, ValueError) as exc:
        dead = DeadLetterEvent(
            failed_at=datetime.now(UTC),
            error_type=type(exc).__name__,
            error_message=str(exc)[:2000],
            origin_topic=origin_topic,
            origin_partition=partition,
            origin_offset=offset,
            original_key=key.decode("utf-8", errors="replace") if key else None,
            original_value=text[:100_000],
        )
        return False, dead.model_dump_json()


def read_versions(spark):
    """Versions déjà connues. `mergeSchema` : sans lui, Spark prend le schéma d'un seul
    fichier et peut perdre une colonne ajoutée depuis (ex. `notice_identifier`)."""
    return spark.read.option("mergeSchema", "true").parquet(versions_path())


def check_schema(spark) -> None:
    """Refuse de reprendre le flux sur un `silver/` d'un schéma canonique antérieur : les
    versions déjà connues ne seraient jamais renormalisées (empreinte du brut inchangée)."""
    if not Path(versions_path()).exists():
        return
    missing = set(CanonicalTender.model_fields) - set(read_versions(spark).columns)
    if missing:
        raise SystemExit(
            f"silver/tenders date d'un schéma antérieur (colonnes absentes : {sorted(missing)}) : "
            "lancer d'abord `make spark-batch` pour le reconstruire."
        )


def make_batch_handler(bootstrap: str):
    def handle(batch_df, batch_id: int) -> None:
        from pyspark.sql import functions as F

        spark = batch_df.sparkSession
        parsed = batch_df.select("key", "value", "partition", "offset", "topic").rdd.map(
            lambda r: parse_event(r.key, r.value, r.partition, r.offset, r.topic)
        )
        parsed.cache()
        dead = parsed.filter(lambda r: not r[0]).map(lambda r: (r[1],))
        if not dead.isEmpty():
            spark.createDataFrame(dead, "value STRING").write.format("kafka").option(
                "kafka.bootstrap.servers", bootstrap
            ).option("topic", topic(DEAD_LETTER_TOPIC)).save()

        ok, rejects = split_normalized(spark, parsed.filter(lambda r: r[0]).map(lambda r: r[1]))
        if not rejects.isEmpty():
            rejects.write.mode("append").json(str(layer_path("silver", "tenders", "_rejected")))
        incoming = dedupe_versions(ok)
        if Path(versions_path()).exists():
            existing = read_versions(spark).select("tender_uid", "version_hash")
            incoming = incoming.join(existing, ["tender_uid", "version_hash"], "left_anti")
        # Matérialisation obligatoire : sans elle, `incoming` serait recalculé après
        # l'ajout au Parquet ci-dessous, et l'anti-jointure ne renverrait plus rien
        # (constaté : le 2e micro-batch n'était pas publié sur tenders.normalized).
        incoming = incoming.localCheckpoint(eager=True)
        new_count = incoming.count()
        if new_count:
            incoming.write.mode("append").partitionBy("source").parquet(versions_path())
            incoming.select(
                F.col("tender_uid").alias("key"),
                F.to_json(F.struct(*[F.col(c) for c in incoming.columns])).alias("value"),
            ).write.format("kafka").option("kafka.bootstrap.servers", bootstrap).option(
                "kafka.max.request.size", MAX_REQUEST_BYTES
            ).option("topic", topic(NORMALIZED_TOPIC)).save()
            versions = read_versions(spark)
            latest_versions(versions).write.mode("overwrite").parquet(latest_path())
        print(
            json.dumps(
                {"batch_id": batch_id, "new_versions": new_count, "dead_letters": dead.count()}
            ),
            flush=True,
        )

    return handle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--continuous", action="store_true", help="Micro-batch toutes les 30 s")
    args = parser.parse_args(argv)

    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    spark = spark_session("tendergraph-tenders-stream", kafka=True)
    check_schema(spark)
    source = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", bootstrap)
        .option("subscribe", ",".join(topic(t) for t in RAW_TOPICS))
        .option("startingOffsets", "earliest")
        .option("maxOffsetsPerTrigger", 5000)
        .option("failOnDataLoss", "false")
        .load()
    )
    writer = source.writeStream.foreachBatch(make_batch_handler(bootstrap)).option(
        # Nom historique gardé : il porte les offsets déjà lus de tenders.raw.boamp ;
        # les partitions de tenders.raw.ted, nouvelles, sont lues depuis le début.
        "checkpointLocation",
        str(layer_path("_state", "checkpoints", "boamp-normalize")),
    )
    writer = (
        writer.trigger(processingTime="30 seconds")
        if args.continuous
        else writer.trigger(availableNow=True)
    )
    writer.start().awaitTermination()
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
