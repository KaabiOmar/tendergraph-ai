# ADR-0011 — Contrats en Pydantic, schémas générés

- Statut : accepté
- Décision : les contrats entre composants sont des modèles Pydantic v2 (source
  unique). JSON Schema (Kafka) et OpenAPI (API) sont générés ; un test échoue si
  les fichiers générés ne sont plus à jour.
- Conséquences : pas de divergence entre documentation et code ; `pydantic` est
  la seule dépendance du socle commun.
