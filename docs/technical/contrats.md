# Index des contrats entre composants

Toute modification d'un contrat passe par une PR relue, met à jour ses tests et,
si nécessaire, incrémente la version.

| Contrat | Source de vérité | Généré / documenté | Tests |
|---|---|---|---|
| Événements Kafka v1 | `ingestion/common/events.py` | `streaming/kafka/schemas/*.json` (`make schemas`) | `tests/unit/test_events.py`, `test_schema_export.py` |
| Topics Kafka | `streaming/kafka/topics.py` | `docs/data/event-envelope.md` | `test_events.py` |
| Schéma canonique d'un marché | `streaming/normalization/canonical.py` (`CanonicalTender` + DDL Spark) | `docs/data/tender-schema.md` | `tests/unit/test_normalization.py` |
| Noms de topics effectifs | `streaming/kafka/topics.py::topic()` (`KAFKA_TOPIC_SUFFIX`) | — | `tests/e2e/` |
| Modèle PostgreSQL | `storage/database/models.py` → migrations `storage/database/migrations/` | `docs/data/postgres-model.md` | intégration + e2e |
| API REST | `backend/app/schemas.py` + `routes.py` | `frontend/src/lib/api/openapi.json` (`make api-schema`) | `backend/tests/test_api_unit.py` (fichier à jour) |
| Interfaces IA | `ai/interfaces.py` | — | via implémentations |
| Schémas Bid Assistant | `bid_assistant/schemas/` | — | `tests/unit/test_bid_assistant_schemas.py` |
| Interfaces Bid Assistant | `bid_assistant/interfaces.py` | — | via implémentations |
| Stockage objet | `storage/object_storage.py` | — | `tests/unit/test_object_storage.py` |
