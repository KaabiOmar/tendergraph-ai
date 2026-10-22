# Index des contrats entre composants

Toute modification d'un contrat passe par une PR relue, met à jour ses tests et,
si nécessaire, incrémente la version.

| Contrat | Source de vérité | Généré / documenté | Tests |
|---|---|---|---|
| Événements Kafka v1 | `ingestion/common/events.py` | `streaming/kafka/schemas/*.json` (`make schemas`) | `tests/unit/test_events.py`, `test_schema_export.py` |
| Topics Kafka | `streaming/kafka/topics.py` | `docs/data/event-envelope.md` | `test_events.py` |
| Schéma canonique d'un marché | `docs/data/tender-schema.md` (modèle Pydantic à écrire avec la normalisation) | — | à venir |
| Modèle PostgreSQL | `docs/data/postgres-model.md` → migrations `storage/database/` | — | à venir |
| API REST | `docs/api/endpoints.md` → routes FastAPI | OpenAPI généré | à venir |
| Interfaces IA | `ai/interfaces.py` | — | via implémentations |
| Schémas Bid Assistant | `bid_assistant/schemas/` | — | `tests/unit/test_bid_assistant_schemas.py` |
| Interfaces Bid Assistant | `bid_assistant/interfaces.py` | — | via implémentations |
| Stockage objet | `storage/object_storage.py` | — | `tests/unit/test_object_storage.py` |
