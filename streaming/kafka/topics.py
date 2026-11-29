"""Déclaration des topics Kafka (création explicite, auto-création désactivée).

Kafka n'est pas la source de vérité : `bronze/` l'est. La rétention ne sert
qu'au rejeu à court terme ; un rejeu complet repart du Data Lake.
"""

import os
from dataclasses import dataclass

DAY_MS = 24 * 60 * 60 * 1000


@dataclass(frozen=True)
class TopicSpec:
    name: str
    partitions: int
    retention_ms: int
    description: str


TOPICS: tuple[TopicSpec, ...] = (
    TopicSpec("tenders.raw.boamp", 3, 30 * DAY_MS, "Avis BOAMP bruts (TenderEvent v1)"),
    TopicSpec("tenders.raw.ted", 3, 30 * DAY_MS, "Avis TED bruts (TenderEvent v1)"),
    TopicSpec("tenders.normalized", 3, 30 * DAY_MS, "Avis au schéma canonique"),
    TopicSpec("tenders.enriched", 3, 30 * DAY_MS, "Avis enrichis (besoins extraits)"),
    TopicSpec("tenders.dead-letter", 1, 90 * DAY_MS, "Messages en échec (DeadLetterEvent v1)"),
    # Personnalisation (§7.2.1) : clé = organization_id:company_id (ordre par profil)
    TopicSpec("feedback.received", 3, 90 * DAY_MS, "Retours utilisateurs (FeedbackReceived v1)"),
    TopicSpec("company.profile.updated", 3, 90 * DAY_MS, "Nouvelle version de profil (v1)"),
    TopicSpec("ranking.updated", 3, 30 * DAY_MS, "Classement recalculé (RankingUpdated v1)"),
    TopicSpec("feedback.dead-letter", 1, 90 * DAY_MS, "Événements de l'outbox non publiés"),
)

TOPIC_NAMES = frozenset(t.name for t in TOPICS)


def topic(name: str) -> str:
    """Nom effectif d'un topic. `KAFKA_TOPIC_SUFFIX` isole une exécution (tests de bout
    en bout) des topics de démonstration sans changer le code des composants."""
    return name + os.getenv("KAFKA_TOPIC_SUFFIX", "")
