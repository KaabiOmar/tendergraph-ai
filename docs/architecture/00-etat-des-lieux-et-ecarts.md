# État des lieux du dépôt et écarts avec le cahier des charges

> Cahier des charges de référence : *Master Prompt TenderGraph AI — Discovery &
> Bid Assistant* (version incluant le Use Case 2). Analyse du 22/10/2026.

## Mise à jour du 17/11/2026 — prototype Discovery

Implémenté et testé sur données réelles (détails : `docs/setup/prototype.md`) :

| Bloc | Implémentation | Preuve |
|---|---|---|
| §7.1 Ingestion BOAMP | `ingestion/boamp/` : export journalier, retry/backoff, limiteur, incrémental, collecte ciblée, rapports | 9 661 + 38 avis réels ; tests sur réponses enregistrées |
| §7.2 Kafka | Topics, producteur idempotent, DLQ, état avancé après acquittement | 9 698 messages ; tests DLQ / idempotence |
| §7.3 Spark | Normalisation pure partagée batch + Structured Streaming, versions, vue dernière version | batch 16 s ; rejeu streaming ; checkpoint |
| §7.5–7.6 PostgreSQL + pgvector | Migrations Alembic, HNSW, plein texte `fr_unaccent`, dépôts filtrés par organisation | tests d'isolation |
| §8 Discovery | BM25 + dense e5 + secteur CPV (RRF), `MatchScore` décomposé, citations vérifiées | évaluation préliminaire (étiquette faible) |
| §12 Backend | FastAPI (12 routes), problem+json, request id, pagination par curseur | tests unitaires + intégration |
| §11 Frontend | Next.js : tableau de bord, opportunités, analyse, profil, pipeline | `make front-check` |
| §16.4 E2E (Discovery) | Avis réel -> Kafka -> Spark -> PostgreSQL -> matching -> API | `make test-e2e` |

Fait depuis : authentification et onboarding détaillé versionné (29/11/2026).
Toujours manquant : TED, Bid Assistant (§9), Terraform
au-delà du bootstrap, entraînement et évaluation DECP + MLflow, monitoring.

Le reste de ce document décrit l'état au 22/10/2026.

## Ce qui existait au 22/10/2026

| Domaine | État | Testé |
|---|---|---|
| Structure du dépôt | Conforme à l'arborescence cible (§18) | test de structure |
| Environnement local | Docker Compose : PostgreSQL 17 + pgvector, Kafka 4 (KRaft) | à vérifier sur machine |
| Qualité | uv, ruff, pytest, pre-commit (gitleaks), CI GitHub Actions | CI à confirmer sur GitHub |
| Terraform | Bootstrap (bucket de state, budget brut hors crédits), env `dev` vide | `validate` à confirmer |
| Contrats Kafka | `TenderEvent` / `DeadLetterEvent` v1 (Pydantic) + JSON Schema générés + topics | 11 tests |
| Contrats Bid Assistant | Exigences, critères, statuts de conformité, workflow, sections avec provenance, contrôles | 15 tests |
| Interfaces | IA (embedder, retriever, reranker, LLM), Bid Assistant (parser, classifier, extracteurs, générateur, renderer, contrôles), stockage objet | contrats seulement |
| Sécurité stockage | Clés cloisonnées par organisation, neutralisation des noms de fichiers (path traversal) | 10 tests |
| Accès aux sources | Script de test réel BOAMP / TED / Recherche d'entreprises | à exécuter sur machine |
| Documentation | Architecture, faisabilité, contrats, modèle de données, API, ADR | — |

## Ce qui manque (périmètre complet)

**Aucun composant fonctionnel n'est encore implémenté.** Les contrats existent ; les
implémentations sont à construire dans l'ordre de `03-dependances-et-ordre-de-construction.md`.

| Bloc du cahier des charges | Manquant |
|---|---|
| §7.1 Ingestion | Collecteurs BOAMP, TED, SIRENE ; pagination, rate limiting, retry, détection des modifications |
| §7.2 Kafka | Création des topics, producteurs idempotents, consommateurs, DLQ, rejeu |
| §7.3 Spark | Normalisation, versions, dédoublonnage, batch historique, streaming incrémental |
| §7.4–7.6 Stockage | Implémentations `ObjectStorage` (local, S3), migrations PostgreSQL, dépôts (repositories) |
| §8 Discovery | Extraction, embeddings, BM25, hybride, reranking, explications RAG, évaluation |
| §9 Bid Assistant | Parsing PDF/DOCX/XLSX/ZIP + OCR, classification, extraction d'exigences, matrice, base documentaire, génération, rendu, contrôles, export |
| §11 Frontend | Toute l'application Next.js |
| §12 Backend | API FastAPI, authentification, organisations, jobs asynchrones |
| §14 Terraform | Modules S3, IAM/OIDC, Lambda, EventBridge, CloudWatch |
| §16 Évaluation | Jeux d'évaluation réels pour les deux use cases |
| §17 Monitoring/MLOps | Logs structurés, métriques, MLflow |

## Écarts assumés avec le cahier des charges

| Point | Cahier des charges | Choix retenu | Raison |
|---|---|---|---|
| Data Lake S3 | Un arbre unique `tendergraph-data/` incluant `applications/` | **Deux buckets** : données publiques / documents privés | Cloisonnement IAM, chiffrement et cycle de vie distincts (ADR-0006) |
| OCR | Textract « selon besoins et budget » | **OCR local** (Tesseract via OCRmyPDF) ; Textract seulement en Paid Plan | Textract n'est pas disponible sur un compte Free Plan (ADR-0009) |
| Récupération des DCE | « fournit ou récupère » | Import par l'utilisateur ; liens officiels affichés | Profils d'acheteurs hétérogènes, souvent derrière identification (ADR-0005) |
| Format d'exigence | `source_document`, `source_page` à plat | Objet `source` réutilisable (document, page, section, extrait) | Même structure pour les citations RAG et les exigences |
| Jobs longs | Non précisé | File de jobs dans PostgreSQL | Pas d'infrastructure supplémentaire (ADR-0007) |
