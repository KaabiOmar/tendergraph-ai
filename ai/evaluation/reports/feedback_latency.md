# Latence de la boucle de retour (mesurée)

> Généré par `python -m scripts.bench_feedback`. Ne pas éditer à la main.

Mesure du 29/11/2026 22:13 UTC.

## Environnement

- Machine : Darwin 24.6.0, arm64, Apple M4 Pro
- API : un seul processus uvicorn (`make api`), PostgreSQL 17 et Kafka dans docker compose, même machine
- 10 utilisateurs simultanés, chacun avec sa propre organisation et 100 recommandations préindexées (matching réel avec le modèle actif)
- 25 retours par utilisateur, envoyés à la suite ; avis ou note et motifs tirés au hasard

## Résultats

| Mesure | p50 | p95 | p99 |
|---|---|---|---|
| Bout en bout : envoi du retour -> événement SSE reçu (ms) | 302.2 | 472.4 | 553.4 |
| Serveur : validation -> classement persisté (ms) | 256.7 | 414.5 | 496.1 |
| Kafka : écriture outbox -> publication (ms) | 218.8 | 496.5 | 586.7 |

- Objectif p95 ≤ 2 000 ms de bout en bout : **atteint** (max 692.3 ms).
- Retours mesurés : 250 ; erreurs : 0 ; statuts : {'applied': 203, 'ignored': 47}.
- Débit : 30.7 retours traités par seconde.
- Événements Kafka : 453 écrits, 0 non publiés à la fin.

Le chemin interactif n'attend ni Kafka ni Spark : la publication Kafka est asynchrone (relais de l'outbox, intervalle 0,2 s pendant la mesure).

## Limites

- Une seule machine, un seul processus d'API : pas de mesure multi-instances.
- Les comptes et les retours sont des données de test créées pour la mesure, puis supprimées ; les avis et le modèle sont réels.
