# D. Plan d'exécution

Durée de sprint proposée : **2 semaines** (à ajuster selon la date de
soutenance). Un sprint n'est clos que lorsque ses critères de validation sont
démontrés avec des sorties réelles.

## Répartition (responsable principal / binôme de revue)

| Sprint | Awatef (infra) | Omar (data) | Viet (IA, back, front) |
|---|---|---|---|
| **S0 Init** | Repo GitHub, protection `main`, CI, bootstrap Terraform (plan) | Compose Kafka/Postgres, test des 3 API, brouillon enveloppe Kafka | pyproject/uv, lint/tests, brouillon schéma canonique + contrat API |
| **S1 Collecte** | Module S3 Data Lake (plan), politique de rétention bronze | Collecteurs BOAMP + TED (pagination, retry, incrémental), fixtures réelles | Collecte attributions/DECP + SIRENE, protocole d'évaluation |
| **S2 Kafka** | Monitoring local (logs structurés JSON, métriques) | Topics, producteurs idempotents, consommateurs, DLQ, rejeu | Consommateur `tenders.normalized` → Postgres (squelette) |
| **S3 Spark** | Sync Data Lake → S3, coûts mesurés | Normalisation, versions, dédoublonnage, batch + streaming, benchmark | Schéma Postgres des marchés, chargement silver → Postgres |
| **S4 Backend** | Image Docker API, scan de sécurité CI | Qualité des données (contrôles, rapports) | FastAPI, auth, isolation par entreprise, Alembic, tests |
| **S5 IA** | MLflow local (compose) | Extraction par règles, corpus d'évaluation | Embeddings, BM25, hybride, rerank, RAG, campagne MLflow |
| **S6 Frontend** | Hébergement démo (plan + coût) | Aide aux écrans data (filtres, montants) | Next.js : opportunités, analyse, profil, pipeline |
| **S7 Industrialisation** | OIDC GitHub, Lambda + Scheduler, CloudWatch, CD | Collecteur en Lambda, alertes ETL | Durcissement API, tests E2E |
| **S8 Validation** | Destroy/recréation chronométrés | Benchmarks Spark finaux | Évaluation finale vs baseline, démo |

## Dépendances clés

- S1 dépend des **contrats** rédigés en S0 (enveloppe d'événement, schéma canonique).
- S3 dépend de fixtures réelles enregistrées en S1.
- S5 dépend du corpus silver (S3) **et** du jeu d'évaluation (S1).
- S6 peut démarrer sur une API simulée **dès que `docs/api/openapi.yaml` est figé** (S4).
- Tout `terraform apply` dépend du bootstrap (S0) et d'un accord explicite.

## Jalons

| Jalon | Fin de | Preuve attendue |
|---|---|---|
| J0 Environnement prêt | S0 | 3 machines vertes, CI verte, budget actif |
| J1 Données réelles | S1 | ≥ 12 mois BOAMP en bronze, rapport de collecte |
| J2 Pipeline bout-en-bout | S3 | Avis publié aujourd'hui → silver en < 1 h |
| J3 Première recommandation | S5 | Top-10 expliqué pour un profil réel |
| J4 Démo complète | S7 | Parcours utilisateur de bout en bout, en cloud |
| J5 Soutenance | S8 | Rapport, chiffres d'évaluation, démo reproductible |

## Rituels légers

- Point de 15 min deux fois par semaine (blocages, contrats).
- Toute PR relue par une personne d'un autre périmètre.
- Fin de sprint : démonstration avec sorties réelles + mise à jour des ADR.
