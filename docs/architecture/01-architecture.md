# Architecture logicielle et technique

## Principes

1. **Contrats d'abord.** Les échanges entre composants sont des modèles Pydantic
   versionnés et testés (`ingestion/common/events.py`, `bid_assistant/schemas/`,
   `ai/interfaces.py`). Les JSON Schema et l'OpenAPI sont générés depuis le code.
2. **Services externes derrière une interface.** LLM, embeddings, OCR, stockage
   objet, sources de données : chaque dépendance a une implémentation locale et
   une implémentation cloud interchangeables.
3. **Une logique, deux modes.** Les transformations sont des fonctions pures
   appelées à l'identique par le batch historique et par le flux incrémental.
4. **Rien n'est inventé.** Une information non sourcée devient un champ « À
   vérifier » ou « À compléter ». Les validateurs Pydantic l'imposent (ex. une
   section générée non vide sans source est rejetée).
5. **Isolation par organisation.** Toute donnée privée porte un
   `organization_id` ; les dépôts (repositories) filtrent systématiquement et les
   clés de stockage sont préfixées par l'organisation.

## Vue d'ensemble

```mermaid
flowchart TB
  subgraph SRC["Sources publiques"]
    BOAMP[BOAMP] & TED[TED] & SIR[Recherche d'entreprises]
  end

  subgraph DATA["Plateforme de données"]
    COL[ingestion/ collecteurs] --> K[(Kafka<br/>tenders.raw.*)]
    K --> SP[streaming/spark<br/>normalisation · versions · dédoublonnage]
    SP --> LAKE[(Data Lake<br/>bronze · silver · gold)]
    SP --> KN[(tenders.normalized)]
    SP -. invalides .-> DLQ[(tenders.dead-letter)]
    KN --> ENR[ai/extraction] --> KE[(tenders.enriched)]
  end

  subgraph APP["Application"]
    PG[(PostgreSQL + pgvector)]
    API[backend/ FastAPI]
    WK[Workers de jobs<br/>analyse · génération · export]
    PRIV[(Stockage privé<br/>documents entreprises)]
    FE[frontend/ Next.js]
  end

  subgraph AI["Moteurs IA"]
    DISC[Discovery<br/>matching hybride + RAG]
    BID[bid_assistant/<br/>parsing · exigences · génération · contrôles]
    LLM{{LLMClient<br/>local / Bedrock}}
  end

  BOAMP & TED --> COL
  SIR --> API
  ENR --> PG
  PG <--> DISC
  DISC --> API
  API --> WK --> BID
  BID <--> PRIV
  BID <--> PG
  DISC & BID --> LLM
  API <--> PG
  FE <--> API
```

## Use Case 1 — Opportunity Discovery

```mermaid
flowchart LR
  P[Profil validé :<br/>compétences, références,<br/>zones, préférences] --> Q[Requêtes]
  Q --> L[BM25 / plein texte FR]
  Q --> D[Similarité pgvector]
  L & D --> F[Fusion RRF top-100]
  F --> R[Reranker top-20]
  R --> C[Contraintes : zone,<br/>date limite, montant, exclusions]
  C --> S[MatchScore décomposé]
  S --> E[Explication RAG<br/>citations de l'avis]
```

- Le score affiché est un `MatchScore` décomposé (compétences, géographie,
  faisabilité calendaire, administratif). L'axe administratif vaut « À
  vérifier » tant qu'il n'est pas sourcé. Aucun champ n'exprime une probabilité de gain.
- Les explications ne citent que des passages réellement récupérés ; une
  vérification post-génération contrôle que chaque citation existe dans le corpus.

## Use Case 2 — Bid Assistant

```mermaid
flowchart TB
  IMP[Import DCE<br/>PDF · DOCX · XLSX · ZIP] --> SAFE[Contrôles de sécurité<br/>taille, type réel, zip bomb,<br/>path traversal, PDF protégé]
  SAFE --> PARSE[Parsing + OCR local<br/>blocs avec page/section]
  PARSE --> CLS[Classification<br/>RC, CCTP, CCAP, AE, BPU, DPGF, DQE...]
  CLS --> EXT[Extraction : exigences,<br/>critères, contraintes de présentation]
  EXT --> HV1{{Validation humaine<br/>des exigences}}
  HV1 --> MAT[Matrice de conformité]
  KB[(Base documentaire<br/>entreprise validée)] --> MAT
  MAT --> MISS[Informations manquantes<br/>→ formulaire à compléter]
  MAT --> GEN[Génération RAG<br/>mémoire technique, formulaires,<br/>tableaux financiers]
  GEN --> REND[Rendu DOCX · XLSX · PDF<br/>dans le modèle prioritaire]
  REND --> EDIT{{Revue, édition,<br/>validation humaine}}
  EDIT --> CHK[Contrôles avant export]
  CHK --> EXP[Export : dossier de dépôt<br/>+ dossier interne]
```

Règles structurantes (codées dans les schémas) :

| Règle | Où elle est imposée |
|---|---|
| Exigence non fiable tant que non validée | `Requirement.validated_by_human` |
| Pondération absente = `None`, jamais estimée | `EvaluationCriterion.weight_percent` |
| Section générée non vide ⇒ au moins une source | validateur de `GeneratedSection` |
| Regénération n'écrase pas une correction humaine sans confirmation | `can_regenerate()` |
| Modèle officiel > modèle acheteur > modèle entreprise > générique | `TemplateKind`, `select_template()` |
| Export impossible sans validation | `ALLOWED_TRANSITIONS` |
| Pas de booléen « conforme » | `ExportReadiness` |
| Prix jamais générés | `financial_documents` ne remplit que des valeurs saisies par l'utilisateur |

Formulaires administratifs : DC1, DC2 et DC4 sont des formulaires **non
obligatoires** de la DAJ ; le DUME peut remplacer DC1/DC2. Le candidat utilise la
version demandée par l'acheteur, à défaut la version courante publiée par la DAJ.
Les fichiers officiels sont stockés dans `bid_assistant/templates/official/` avec
leur date et URL de téléchargement, et sont remplis, jamais imités.

Sécurité des documents importés : le contenu d'un DCE est une **donnée non
fiable**. Il est transmis au LLM dans un bloc délimité, avec consigne de ne
jamais suivre d'instruction qu'il contiendrait, et les sorties sont validées par
schéma. Des tests d'injection de prompt font partie de la suite.

## Traitements longs

Analyse, génération et export sont des **jobs** : l'API répond `202 Accepted`
avec un `job_id`, un worker exécute, le client interroge
`GET /applications/{id}/generation-status`. Les jobs sont stockés dans PostgreSQL
(`generation_jobs`) et pris par les workers avec `SELECT … FOR UPDATE SKIP
LOCKED` : reprise après crash, relance, historique, sans broker supplémentaire
(ADR-0007). Kafka reste dédié au flux d'avis publics.

## Stockage

| Espace | Contenu | Protection |
|---|---|---|
| Bucket Data Lake | `bronze/`, `silver/`, `gold/` (données publiques) | Privé, SSE-S3 |
| Bucket applications | Documents d'entreprises, DCE importés, documents générés, exports | Privé, chiffré, clés préfixées par organisation, accès uniquement par URL signée courte |
| PostgreSQL | Données transactionnelles, chunks, embeddings | Filtrage par `organization_id` dans les dépôts |

En développement, `ObjectStorage` a une implémentation « système de fichiers
local » avec des URL signées par HMAC servies par l'API ; en cloud, S3 avec URL
présignées. Le code métier ne voit que l'interface.

## LLM et embeddings

- `LLMClient` : implémentation locale (serveur compatible OpenAI type Ollama) pour
  le développement, Amazon Bedrock pour la démonstration cloud (accessible en Free
  Plan, consommation imputée sur les crédits). Disponibilité des modèles en
  `eu-west-3` à vérifier au moment de l'implémentation.
- Prompts versionnés (`Prompt.prompt_id` + `version`), journalisés avec le modèle
  et la consommation de tokens (`LLMUsage`) pour MLflow et le suivi des coûts.
- Embeddings : modèle multilingue exécuté localement ; la dimension est fixée par
  le modèle retenu et contraint la colonne `vector(n)`.

## Authentification et autorisations

Authentification gérée par l'API (mots de passe hachés Argon2, jetons de session
en cookie `HttpOnly`, `Secure`, `SameSite`). Modèle : `User` ↔ `OrganizationMember`
(rôle `owner` / `editor` / `viewer`) ↔ `Organization` ↔ `Company`. Amazon
Cognito reste une option documentée (ADR-0010).

## Architecture AWS cible

> Première étape retenue pour la démonstration, à coût borné : une seule instance
> EC2 avec la pile Docker Compose et des sauvegardes S3 (ADR-0020, chiffrage
> `04-cout-aws.md`). Le schéma ci-dessous reste la cible.

```mermaid
flowchart LR
  EB[EventBridge Scheduler] --> LC[Lambda collecteurs] --> S3D[(S3 Data Lake)]
  GH[GitHub Actions OIDC] -. déploie .-> LC
  GH -. déploie .-> EC2
  EC2[EC2 de démonstration<br/>API · workers · Postgres · front<br/>allumée à la demande] <--> S3P[(S3 applications<br/>privé, chiffré)]
  EC2 --> BR{{Bedrock}}
  LC & EC2 --> CW[CloudWatch] --> SNS[Alertes e-mail]
```

Exclus sans validation budgétaire : MSK, OpenSearch managé, NAT Gateway, Load
Balancer permanent, RDS 24/7, Textract (indisponible en Free Plan), AWS
Organizations (bascule le compte en Paid Plan).
