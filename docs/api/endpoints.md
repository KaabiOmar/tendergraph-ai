# Contrat de l'API REST — v1

FastAPI génère l'OpenAPI à partir du code ; ce document fixe le contrat que le
code doit respecter. Préfixe : `/api/v1`. Les schémas de requête/réponse
réutilisent les modèles de `bid_assistant/schemas/` et `ai/interfaces.py`.

## Conventions

| Sujet | Règle |
|---|---|
| Authentification | Cookie de session `HttpOnly` ; toutes les routes sauf `/health` et `/auth/*` exigent une session |
| Autorisation | L'organisation active est déduite de la session ; toute ressource d'une autre organisation renvoie **404** (pas 403, pour ne pas révéler son existence) |
| Erreurs | `application/problem+json` (RFC 9457) : `type`, `title`, `status`, `detail`, `request_id` |
| Pagination | Par curseur : `?limit=` (max 100) et `?cursor=` ; réponse `{items, next_cursor}` |
| Traitements longs | `202 Accepted` + `{job_id}` ; suivi par endpoint de statut |
| Idempotence | En-tête `Idempotency-Key` accepté sur les `POST` qui lancent un job |
| Traçabilité | En-tête `X-Request-ID` (généré si absent), présent dans les logs |
| Téléchargements | URL signées valables 5 minutes, émises après contrôle d'autorisation |
| Uploads | Taille max configurable (défaut 50 Mo/fichier), types vérifiés sur le contenu réel |

## Implémenté dans le prototype (Discovery)

Source : `backend/app/routes.py` ; types du frontend générés depuis l'OpenAPI
(`make api-schema` -> `frontend/src/lib/api/openapi.json`, vérifié par un test).

| Méthode | Route | Réponse |
|---|---|---|
| GET | `/health` | `Health` |
| GET | `/dashboard` | `DashboardOut` : volumes, priorités (score global ≥ 0,6), échéances à 14 jours, fenêtre des données |
| GET | `/companies/me` | `CompanyProfile` : profil, provenance, compétences sourcées, références |
| GET | `/recommendations` | `RecommendationPage` (dernière exécution réussie, curseur par rang) |
| GET | `/recommendations/{id}` | `RecommendationDetail` : `MatchScore` + explication sourcée |
| POST | `/matches/run` | `202` + `MatchJob` ; exécution en tâche de fond |
| GET | `/matches/{job_id}` | `MatchRunInfo` (statut `queued` / `running` / `succeeded` / `failed`) |
| POST | `/feedback` | `201` + `FeedbackOut` |
| GET | `/opportunities` | `OpportunityPage` (pipeline, curseur par date) |
| POST | `/opportunities/{tender_id}/save` | `201` créé, `200` si déjà présent |
| PATCH | `/opportunities/{id}` | `Opportunity` (statut du pipeline, notes) |
| GET | `/tenders/{id}` | `TenderDetail` |

Simplifications du prototype : pas d'authentification ; l'organisation courante
est `DEMO_ORGANIZATION_ID` ou l'unique organisation en base (`backend/app/deps.py`).
Les dépôts filtrent déjà par organisation : l'isolation est testée
(`backend/tests/test_api_integration.py`). `/dashboard`, `/companies/me` et
`/matches/{job_id}` complètent le contrat cible ci-dessous.

## Endpoints (contrat cible)

### Système et authentification

| Méthode | Route | Description |
|---|---|---|
| GET | `/health` | Santé (base, stockage) |
| POST | `/auth/register` | Création de compte + organisation |
| POST | `/auth/login` · `/auth/logout` | Session |
| GET | `/auth/me` | Utilisateur et organisation active |
| GET/POST | `/organizations/members` | Membres et invitations (rôle `owner`) |

### Marchés

| Méthode | Route | Description |
|---|---|---|
| GET | `/tenders` | Recherche, filtres (secteur, zone, dates, montants, CPV), tri, pagination |
| GET | `/tenders/{id}` | Fiche, version courante, lien officiel |
| GET | `/tenders/{id}/documents` | Liens publics vers les documents |
| GET | `/tenders/{id}/requirements` | Besoins extraits de l'avis (Discovery), avec sources |

### Entreprise

| Méthode | Route | Description |
|---|---|---|
| GET/PUT | `/companies/{id}` | Profil (dont enrichissement SIRENE) |
| GET/POST/PATCH | `/companies/{id}/skills` | Compétences ; validation des suggestions IA |
| GET/POST/PATCH | `/companies/{id}/references` | Références |
| GET/POST | `/companies/{id}/documents` | Base documentaire (upload, expiration) |
| GET/PUT | `/companies/{id}/preferences` | Critères de prospection |

### Discovery

| Méthode | Route | Description |
|---|---|---|
| GET | `/recommendations` | Opportunités classées pour l'entreprise, `MatchScore` décomposé |
| GET | `/recommendations/{id}` | Détail + explication RAG avec citations |
| POST | `/matches/run` | Relance du matching (job) |
| POST | `/feedback` | Retour utilisateur sur une recommandation |
| POST | `/opportunities/{tender_id}/save` | Ajout au pipeline |
| PATCH | `/opportunities/{id}` | Statut du pipeline, notes, relance |

### Bid Assistant

| Méthode | Route | Description |
|---|---|---|
| POST | `/applications` | Créer un dossier pour un marché |
| GET | `/applications` · `/applications/{id}` | Liste et détail (statut, avancement) |
| PATCH | `/applications/{id}` | Titre ; transition de statut contrôlée |
| POST | `/applications/{id}/documents` | Import DCE (PDF, DOCX, XLSX, TXT, ZIP) |
| POST | `/applications/{id}/analyze` | Job : parsing, classification, extraction |
| GET | `/applications/{id}/requirements` | Exigences et critères extraits |
| PATCH | `/applications/{id}/requirements/{requirement_id}` | Correction et validation humaine |
| GET | `/applications/{id}/compliance` | Matrice de conformité (export CSV/XLSX via `?format=`) |
| POST | `/applications/{id}/generate` | Job : génération (complète ou sections ciblées) |
| GET | `/applications/{id}/generation-status` | État du dernier job (`JobStatus`, erreurs, tokens) |
| GET | `/applications/{id}/generated-documents` | Documents générés et versions |
| PATCH | `/applications/{id}/generated-documents/{document_id}` | Édition de sections (nouvelle version, `origin=human_edited`) |
| POST | `/applications/{id}/validate` | Contrôles + validation utilisateur → `ExportReadiness` |
| POST | `/applications/{id}/export` | Job : ZIP dépôt + ZIP interne |
| GET | `/applications/{id}/download?package=submission\|internal` | URL signée temporaire |

## Règles métier exposées par l'API

- Une regénération qui toucherait une section `human_edited` ou `human_validated`
  renvoie **409** sauf si `confirm_overwrite=true`.
- `POST /export` sur un dossier non `validated` renvoie **409**.
- Les réponses ne contiennent jamais d'indicateur « conforme » ou « éligible ».
