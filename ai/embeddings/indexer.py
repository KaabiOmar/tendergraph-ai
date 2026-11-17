"""Calcul et stockage des embeddings dans pgvector.

- chaque avis : vecteur de `titre + description` (tronqué) ;
- chaque appel d'offres : passages citables (`ai/rag/chunking.py`) avec vecteurs ;
- chaque référence d'entreprise : vecteur en mode requête.

Ne traite que ce qui manque (après un changement de version, le loader a remis
l'embedding à NULL) : relançable sans tout recalculer.

    uv run --env-file .env --group backend --group ai python -m ai.embeddings.indexer
"""

from __future__ import annotations

import json
import sys
import time

from sqlalchemy import exists, select, update
from sqlalchemy.dialects.postgresql import insert

from ai.embeddings.e5 import E5Embedder
from ai.rag.chunking import chunk_tender
from storage.database.models import CompanyReference, Tender, TenderChunk
from storage.database.session import session_scope

DOC_CHARS = 1500  # ~512 tokens maximum pour e5-small
BATCH = 256
CHUNKED_NOTICE_TYPES = ("APPEL_OFFRE",)


def tender_text(title: str, description: str | None) -> str:
    return f"{title}. {description or ''}"[:DOC_CHARS]


def index_tenders(embedder: E5Embedder) -> int:
    done = 0
    while True:
        with session_scope() as session:
            rows = session.execute(
                select(Tender.id, Tender.title, Tender.description)
                .where(Tender.embedding.is_(None))
                .limit(BATCH)
            ).all()
            if not rows:
                return done
            vectors = embedder.embed_documents([tender_text(r.title, r.description) for r in rows])
            for row, vector in zip(rows, vectors, strict=True):
                session.execute(
                    update(Tender)
                    .where(Tender.id == row.id)
                    .values(embedding=vector, embedding_model=embedder.model_id)
                )
            done += len(rows)


def index_chunks(embedder: E5Embedder) -> int:
    done = 0
    while True:
        with session_scope() as session:
            rows = session.execute(
                select(Tender.id, Tender.title, Tender.description, Tender.current_version_hash)
                .where(Tender.notice_type.in_(CHUNKED_NOTICE_TYPES))
                .where(~exists().where(TenderChunk.tender_id == Tender.id))
                .limit(BATCH)
            ).all()
            if not rows:
                return done
            values = []
            for row in rows:
                for index, passage in enumerate(chunk_tender(row.title, row.description)):
                    values.append(
                        {
                            "tender_id": row.id,
                            "chunk_index": index,
                            "field": passage.field,
                            "char_start": passage.char_start,
                            "char_end": passage.char_end,
                            "text": passage.text,
                            "version_hash": row.current_version_hash,
                        }
                    )
            vectors = embedder.embed_documents([v["text"] for v in values])
            for value, vector in zip(values, vectors, strict=True):
                value["embedding"] = vector
            session.execute(
                insert(TenderChunk)
                .values(values)
                .on_conflict_do_nothing(index_elements=["tender_id", "chunk_index"])
            )
            done += len(values)


def index_references(embedder: E5Embedder) -> int:
    with session_scope() as session:
        rows = session.execute(
            select(CompanyReference.id, CompanyReference.title, CompanyReference.description).where(
                CompanyReference.embedding.is_(None)
            )
        ).all()
        if not rows:
            return 0
        vectors = embedder.embed_queries([tender_text(r.title, r.description) for r in rows])
        for row, vector in zip(rows, vectors, strict=True):
            session.execute(
                update(CompanyReference)
                .where(CompanyReference.id == row.id)
                .values(embedding=vector)
            )
        return len(rows)


def main() -> int:
    started = time.perf_counter()
    embedder = E5Embedder()
    stats = {
        "model": embedder.model_id,
        "tenders": index_tenders(embedder),
        "chunks": index_chunks(embedder),
        "references": index_references(embedder),
    }
    stats["duration_s"] = round(time.perf_counter() - started, 1)
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
