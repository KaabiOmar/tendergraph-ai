# ADR-0002 — PostgreSQL + pgvector pour le transactionnel et le vectoriel

- Statut : proposé (Sprint 0)
- Contexte : besoins transactionnels (entreprises, pipeline, feedback) et
  recherche vectorielle sur quelques centaines de milliers de chunks au plus.
- Décision : une seule base PostgreSQL avec `pgvector`, `pg_trgm`, `unaccent`.
- Alternatives écartées : OpenSearch managé (coût), base vectorielle dédiée
  (composant supplémentaire sans gain démontré à ce volume).
- Conséquences : jointures directes entre filtres métier et similarité ; à
  réévaluer si la latence top-k dépasse l'objectif mesuré au Sprint 5.
