# Dépendances et ordre de construction

Pas de découpage par personne ni par sprint : chacun prend la prochaine tâche
dont les dépendances sont satisfaites. Une tâche est terminée quand ses tests
passent en CI et que son résultat réel est documenté dans la PR.

## Graphe de dépendances

```mermaid
flowchart TB
  ENV[Environnement validé<br/>compose, CI, Terraform validate] --> C[Contrats v1<br/>✔ faits]
  C --> COLL[Collecteurs BOAMP/TED<br/>+ réponses réelles enregistrées]
  C --> DB[Migrations PostgreSQL<br/>+ dépôts isolés par organisation]
  C --> STO[ObjectStorage local]
  COLL --> KAF[Kafka : topics, producteurs, DLQ]
  KAF --> SPK[Spark : normalisation, versions,<br/>batch + streaming]
  SPK --> LOAD[Chargement silver → Postgres]
  DB --> LOAD
  DB --> AUTH[API : auth, organisations,<br/>profil entreprise]
  LOAD --> RET[Retrieval : BM25 + embeddings]
  RET --> MATCH[Matching hybride + rerank<br/>+ MatchScore]
  MATCH --> RAG1[Explications RAG Discovery]
  AUTH --> API1[API Discovery]
  RAG1 --> API1
  STO --> PARSE[Parsing PDF/DOCX/XLSX/ZIP<br/>+ sécurité + OCR]
  PARSE --> CLS[Classification + extraction<br/>exigences/critères]
  CLS --> MAT[Matrice de conformité]
  AUTH --> KB[Base documentaire entreprise]
  KB --> MAT
  LLM[LLMClient local + Bedrock] --> CLS
  LLM --> GEN
  MAT --> GEN[Génération RAG + templates]
  GEN --> REND[Rendu DOCX/XLSX/PDF]
  REND --> CHK[Contrôles + export ZIP]
  DB --> JOBS[File de jobs] --> GEN
  API1 & CHK --> FE[Frontend]
  EVAL1[Jeu d'évaluation Discovery<br/>attributions réelles] --> MATCH
  EVAL2[Corpus de DCE réels annotés] --> CLS
  FE --> E2E[Tests end-to-end]
  TF[Terraform modules S3, IAM/OIDC,<br/>Lambda, CloudWatch] --> DEPLOY[Déploiement démo]
  E2E --> DEPLOY
```

## Ordre recommandé

L'ordre construit d'abord une **tranche verticale étroite** (un avis réel → une
recommandation → un dossier minimal exporté), puis élargit chaque bloc.

| # | Tâche | Dépend de | Critère de validation (sortie réelle) |
|---|---|---|---|
| 1 | Valider l'environnement | — | `check_env.sh`, services healthy, CI verte, `make smoke` 3/3 |
| 2 | Collecteur BOAMP (incrémental + par dates) | 1 | Avis réels en bronze, rapport de collecte, fixtures enregistrées |
| 3 | Migrations PostgreSQL + dépôts | 1 | Tests d'isolation entre organisations |
| 4 | Kafka : topics, producteur, consommateur, DLQ | 2 | Rejeu et message invalide routé en DLQ, testés |
| 5 | Spark : normalisation BOAMP batch + streaming | 4 | Silver Parquet conforme au schéma canonique |
| 6 | Chargement silver → Postgres | 3, 5 | Avis consultables en base |
| 7 | API : auth, organisations, entreprise, marchés | 3 | Tests d'autorisation |
| 8 | Retrieval BM25 + embeddings, matching, MatchScore | 6 | Top-k pour un profil réel |
| 9 | Jeu d'évaluation Discovery (attributions) | 2 | Annotations + protocole |
| 10 | ObjectStorage local + import sécurisé | 1 | Tests zip bomb, path traversal, taille |
| 11 | Parsers PDF/DOCX/XLSX + OCR | 10 | Blocs avec pages sur DCE réels |
| 12 | Classification + extraction exigences/critères | 11, LLMClient | Mesure sur corpus de DCE réels annotés |
| 13 | Base documentaire entreprise | 7, 10 | Validation, expiration signalée |
| 14 | Matrice de conformité | 12, 13 | Statuts calculés, export |
| 15 | File de jobs + workers | 3 | Reprise après crash testée |
| 16 | Génération mémoire technique (RAG) | 14, 15 | Sections sourcées, champs manquants |
| 17 | Rendu DOCX/XLSX/PDF + formulaires officiels | 16 | Formules XLSX conservées, fichiers valides |
| 18 | Contrôles + export (dépôt / interne) | 17 | ZIP conforme à la structure demandée |
| 19 | Frontend (toutes les pages) | 7, 8, 18 | Parcours complet |
| 20 | Explications RAG Discovery + évaluation comparative | 8, 9 | P@k, R@10, MRR, nDCG vs baseline |
| 21 | TED + rapprochement BOAMP↔TED | 5 | Doublons détectés avec score |
| 22 | Terraform (S3, OIDC, Lambda, CloudWatch) + déploiement | 18, 19 | `plan` validé puis `apply` sur accord |
| 23 | Tests E2E, MLflow, monitoring, rapport | tout | Scénario §16.4 complet |

Les tâches 2–3, 7, 10 et 15 sont parallélisables dès que l'environnement est validé.
