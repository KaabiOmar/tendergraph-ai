# B. Architecture technique

## Principe directeur

**Une seule base de code, deux modes d'exécution.** Les transformations
(normalisation, déduplication, extraction) sont des fonctions Python pures,
testées unitairement, appelées à l'identique par le traitement batch
(historique) et par le traitement incrémental (Kafka). On ne maintient pas deux
logiques métier.

## Architecture locale (développement + MVP)

```mermaid
flowchart LR
  subgraph Sources["Sources publiques réelles"]
    B[BOAMP<br/>Opendatasoft v2.1]
    T[TED<br/>Search API v3]
    S[Recherche<br/>d'entreprises]
  end

  subgraph Ingestion["ingestion/ (Python, Docker)"]
    CB[Collecteur BOAMP]
    CT[Collecteur TED]
    CS[Enrichissement SIREN]
  end

  subgraph Kafka["Kafka KRaft (Docker)"]
    K1[(tenders.raw.boamp)]
    K2[(tenders.raw.ted)]
    K3[(tenders.normalized)]
    K4[(tenders.enriched)]
    KD[(tenders.dead-letter)]
  end

  subgraph Spark["Spark Structured Streaming / batch"]
    SP[Validation · normalisation<br/>dédoublonnage · versions]
  end

  subgraph Lake["Data Lake (fichiers locaux ↔ S3)"]
    BR[bronze/ JSON brut]
    SI[silver/ Parquet normalisé]
    GO[gold/ Parquet exploitable]
  end

  subgraph AI["ai/"]
    EX[Extraction besoins]
    EM[Embeddings]
    MA[Matching hybride + rerank]
    RAG[Explications sourcées]
  end

  PG[(PostgreSQL + pgvector)]
  API[FastAPI]
  FE[Next.js]
  ML[MLflow]

  B --> CB --> K1
  T --> CT --> K2
  S --> CS --> PG
  K1 & K2 --> SP
  SP --> BR & SI
  SP --> K3
  SP -. erreurs .-> KD
  K3 --> EX --> EM --> PG
  EX --> K4
  SI --> GO
  PG --> MA --> RAG
  MA --> API
  RAG --> API
  PG --> API --> FE
  MA -. expériences .-> ML
```

### Deux modes d'alimentation

| Mode | Chemin | Usage |
|---|---|---|
| **Batch historique** | export BOAMP / TED par tranches de dates → `bronze/` → Spark batch → `silver/` | Remplissage initial (plusieurs mois/années), benchmarks Spark, jeu d'évaluation |
| **Incrémental** | collecteur planifié → Kafka `tenders.raw.*` → Spark Structured Streaming → `silver/` + `tenders.normalized` | Nouvelles publications et rectificatifs, quasi temps réel (BOAMP publie 2 fois/jour) |

## Contrat d'événement Kafka (v1, à figer au Sprint 1)

```json
{
  "schema_version": "1.0",
  "event_id": "uuid-v4",
  "event_type": "tender.published | tender.updated",
  "source": "boamp | ted",
  "source_id": "identifiant officiel de l'avis",
  "tender_uid": "boamp:26-87284",
  "content_hash": "sha256 du contenu canonique",
  "collected_at": "2026-10-22T08:15:00Z",
  "collector_run_id": "uuid du run de collecte",
  "official_url": "lien vers l'avis officiel",
  "payload": { "...": "réponse brute de l'API, non modifiée" }
}
```

- **Clé de message = `tender_uid`** → toutes les versions d'un même avis vont
  dans la même partition, ordre garanti.
- **Idempotence** : producteur `enable.idempotence=true` ; côté consommateur,
  `(tender_uid, content_hash)` déjà vu ⇒ ignoré. Un même avis recollecté sans
  changement ne produit rien ; modifié, il produit `tender.updated`.
- **Offsets** : commit après écriture réussie (sémantique au-moins-une-fois +
  écritures idempotentes ⇒ effet exactement-une-fois côté données).
- **Dead-letter** : tout message invalide va dans `tenders.dead-letter` avec la
  raison, le topic et l'offset d'origine. Jamais de perte silencieuse.

### Pourquoi Kafka, honnêtement

Le débit (~400 avis/jour côté BOAMP) ne justifie pas Kafka. Ce qui le justifie :
le **découplage** entre collecte et traitement (un collecteur ne dépend pas de
Spark), le **rejeu** (on retraite l'historique après correction d'un bug de
normalisation), le **fan-out** (ETL, embeddings, notifications consomment le
même flux indépendamment) et la **gestion d'erreurs** explicite (DLQ). La
soutenance doit présenter cette justification, pas un argument de volume.

### Pourquoi Spark, honnêtement

L'incrémental est petit. Spark se justifie par le **batch historique** (BOAMP
~1,7 M d'avis depuis 2015, TED encore davantage) et par le parsing de schémas
hétérogènes à cette échelle. Un benchmark pandas vs Spark sur 1, 3 et 10 ans
d'historique est prévu au Sprint 3 pour l'objectiver.

## Stockage

| Couche | Format | Contenu | Accès |
|---|---|---|---|
| `bronze/` | JSON lignes, partitionné `source=/date=` | Réponses API brutes + métadonnées de collecte | Équipe data uniquement, contient des données personnelles de contacts |
| `silver/` | Parquet | Marchés normalisés, une ligne par version | Sans données personnelles |
| `gold/` | Parquet | Vue « dernière version » + besoins extraits + recommandations | Exploitation, analytics, MLflow |
| PostgreSQL | tables + `pgvector` | Entreprises, profils, marchés servis, chunks, embeddings, recommandations, pipeline, feedback | Application |

En dev, `DATA_LAKE_URI=file://./data/lake` évite la configuration S3A de Spark ;
la synchronisation vers S3 se fait par `aws s3 sync` (ou un job dédié) pour la
démonstration cloud.

## Moteur IA

```mermaid
flowchart LR
  P[Profil entreprise validé] --> Q[Requêtes : compétences,<br/>références, secteurs]
  Q --> L[BM25 / plein texte FR]
  Q --> D[Recherche dense pgvector]
  L & D --> F[Fusion RRF top-100]
  F --> R[Reranking cross-encoder top-20]
  R --> C[Contraintes métier :<br/>zone, date limite, montant]
  C --> S[Score décomposé + explication sourcée]
```

Le score affiché est **décomposé** : correspondance des compétences, adéquation
géographique, faisabilité calendaire, critères administratifs (« À vérifier »
tant qu'ils ne sont pas extraits avec une source). Il n'est jamais présenté
comme une probabilité de gain ou une garantie d'éligibilité.

## Architecture AWS cible (démonstration)

```mermaid
flowchart LR
  EB[EventBridge Scheduler] --> L1[Lambda collecteurs]
  L1 --> S3B[(S3 bronze/)]
  S3B --> G[Glue Spark<br/>optionnel, à la demande]
  G --> S3S[(S3 silver/ gold/)]
  S3S --> EC2[EC2 démo : API + Postgres + front<br/>docker compose, allumée à la demande]
  L1 & G & EC2 --> CW[CloudWatch Logs/Alarmes] --> SNS[SNS e-mail]
  GH[GitHub Actions OIDC] -. déploiement .-> L1 & EC2
```

- Kafka reste local : en cloud, S3 joue le rôle de journal durable et un
  connecteur local peut rejouer les fichiers vers Kafka. Passer à MSK est
  l'évolution « production », chiffrée mais non déployée.
- Pas de VPC privé avec NAT : l'EC2 de démo est dans un sous-réseau public avec
  groupe de sécurité restrictif, ou bien on n'expose que le frontend.

## Services à éviter (Free Plan + 100 $)

MSK, OpenSearch managé, NAT Gateway, Load Balancer permanent, Redshift, EMR
permanent, RDS 24/7, clés KMS dédiées multiples, IPv4 publiques non utilisées,
AWS Organizations (bascule le compte en Paid Plan).
