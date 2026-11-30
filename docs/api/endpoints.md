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
| GET | `/tenders/{id}` | `TenderDetail` ; `terms` : conditions et critères lus dans l'avis (ADR-0019), `null` si l'avis n'en dit rien |

### Bid Assistant : analyse (implémentée)

| Méthode | Route | Réponse |
|---|---|---|
| POST | `/applications` | `201` + dossier (un seul par appel d'offres et par organisation : `200` et le dossier existant sinon) ; l'opportunité passe « candidature en préparation » |
| GET | `/applications` · `/applications/{id}` | Dossiers, statut du workflow, nombre de documents et d'exigences |
| POST | `/applications/{id}/documents` | Import multipart (PDF, DOCX, XLSX, TXT, ZIP ; 100 Mo par fichier) : original conservé, texte extrait avec page et section, type de pièce proposé ; archives contrôlées (chemins, bombes de décompression, imbrication) ; doublons par empreinte |
| PATCH | `/applications/{id}/documents/{file_id}` | Correction du type de pièce (méthode `human`) |
| GET · DELETE | `/applications/{id}/documents/{file_id}/content` · `/{file_id}` | Original à l'octet près ; suppression |
| POST | `/applications/{id}/analyze` | Extraction des exigences par règles ; garde ce qui a été validé, modifié ou saisi |
| GET · POST · PATCH | `/applications/{id}/requirements` | Exigences (pièce, plan imposé, contrainte, critère) avec extrait source ; validation, correction, rejet, saisie |
| GET | `/applications/{id}/compliance` · `.xlsx` | Matrice de conformité (statut proposé + justification, décision de l'utilisateur prioritaire) ; export Excel |

### Bid Assistant : production des pièces (implémentée, ADR-0017)

| Méthode | Route | Réponse |
|---|---|---|
| GET | `/applications/{id}/templates` | `TemplatesOut` : pour chaque pièce exigée, mode retenu (`imposed_file` > `imposed_plan` > `template`, sinon `blocked` avec la raison), exigence d'origine, plan, limite de pages, pièce déjà produite ; trames TenderGraph disponibles |
| POST | `/applications/{id}/generate` | `GeneratedOut` : `piece`, `template_code` (mode trame), `overwrite_human` (défaut : les sections corrigées à la main sont gardées) ; `409` si la pièce est bloquée |
| GET | `/applications/{id}/generation-status` | Avancement du dossier et des pièces |
| GET · PATCH | `/applications/{id}/generated-documents[/{doc}]` | Pièces produites : sections (contenu, sources, origine), zones du modèle (valeur, source, statut ; `never` pour signature, date, prix), contrôles de fidélité, versions ; `PATCH` : `sections`, `values` (prix HT saisis), `status` (`validated` refusé `409` tant qu'il reste « À COMPLÉTER ») |
| PATCH | `/applications/{id}/templates/{doc}/mapping` | Correction d'une zone d'un modèle imposé |
| GET | `/applications/{id}/generated-documents/{doc}/content?version=&pdf=` | Fichier (DOCX ou XLSX), une version donnée, ou aperçu PDF (LibreOffice) |
| POST | `/applications/{id}/validate` | `ChecksOut` : contrôles `passed` / `failed` / `not_verifiable` / `needs_human`, `blocking`, résumé ; `ready` n'est jamais une garantie de conformité |
| POST | `/applications/{id}/export` | `201` + `ExportOut` : `kind` `submission` (`409` si un contrôle bloque, sauf `draft: true` → `BROUILLON_…zip`) ou `internal` (DCE, matrice, contrôles, historique, sources) ; manifeste et empreintes |
| GET | `/applications/{id}/exports` · `/download/{export_id}?token=` | Exports ; téléchargement par lien signé valable 15 minutes, `403` si le jeton est faux ou expiré, `404` hors de l'organisation |

### Boucle de retour (implémentée, ADR-0016)

| Méthode | Route | Réponse |
|---|---|---|
| POST | `/feedback` | `202` + `FeedbackOut` (`received`) : `recommendation_id`, `label` et/ou `desired_score` (0-100), `reason_codes`, `comment`, `idempotency_key` ; même clé = même retour ; `429` au-delà de 30 retours/min/entreprise |
| GET | `/feedback/{id}` | État final : `applied` / `ignored` (motif) / `failed`, versions avant/après, `latency_ms`, changements (ancien et nouveau score, ancien et nouveau rang) |
| GET | `/feedback?recommendation_id=` | Historique (le plus récent d'abord) |
| POST | `/feedback/{id}/undo` | Annulation par rejeu des retours actifs ; idempotent |
| POST | `/feedback/{id}/retry` | Relance d'un retour en échec ; jamais appliqué deux fois |
| GET | `/recommendations/events` | Flux SSE `event: feedback` des retours traités de l'organisation |
| GET | `/recommendations/{id}/explanation` | Contributions du modèle courant (personnalisé ou global), versions, pertinence initiale et courante |

Les recommandations portent aussi `initial_rank`, `initial_overall`,
`personalized_version`, `user_judgment` et `user_desired_score`.

### Comptes et onboarding (implémentés)

| Méthode | Route | Réponse |
|---|---|---|
| POST | `/auth/signup` | `201` + `Me` ; crée l'utilisateur, l'organisation (rôle `owner`), une entreprise vide et la session |
| POST | `/auth/login` | `Me` ; `401` identifiants invalides, `429` après 5 échecs en 15 min |
| POST | `/auth/logout` | `204` ; session révoquée en base |
| GET | `/auth/me` | `Me` : utilisateur, organisation, rôle, état de l'onboarding |
| GET | `/companies/{id}/onboarding` | `OnboardingState` : les 10 étapes, provenance par champ, complétude |
| PATCH | `/companies/{id}/onboarding` | `{patch: {step, data}, current_step}` : remplace une étape (sauvegarde automatique idempotente) ; sans `patch`, ne fait que mémoriser l'étape |
| POST | `/companies/{id}/onboarding/complete` | `CompleteResult` : nouvelle version du profil si quelque chose a changé ; matching relancé seulement si une donnée lue par le moteur a changé ; `422` si le minimum manque |
| GET | `/companies/{id}/profile-completeness` | `Completeness` (pourcentage, minimum manquant, impact de chaque section) |
| GET | `/companies/{id}/profile-versions` | Historique des versions |
| GET | `/sirene/{siren}` | `SireneSuggestion` : champs publics proposés, rien n'est écrit |
| POST | `/companies/{id}/sirene/apply` | Applique les seuls champs confirmés, relus côté serveur ; provenance `sirene` ; garde le statut et les valeurs vues |
| GET | `/companies/{id}/sirene/check` | `SireneCheck` : dernier contrôle connu (sans appel à SIRENE) — statut administratif (`active: false` = cessée), écarts profil / SIRENE proposés |
| POST | `/companies/{id}/sirene/check` | Relit SIRENE pour le SIREN du profil ; ne modifie aucun champ ; `422` sans SIREN |
| GET | `/companies/{id}/award-candidates?name=` | Avis d'attribution BOAMP qui citent ce nom parmi les titulaires |
| POST | `/companies/{id}/award-imports` | Importe les avis choisis comme références `boamp_award` ; compétences déduites recalculées |
| DELETE | `/companies/{id}/references/{ref_id}` | `204` |
| POST | `/companies/{id}/documents` | `201` + `DocumentOut` (multipart, 10 Mo, type lu dans les octets) ; `409` doublon |
| GET | `/companies/{id}/documents/{doc_id}/content` | Le fichier, `Cache-Control: private, no-store` |
| DELETE | `/companies/{id}/documents/{doc_id}` | `204` |
| GET | `/taxonomy/descriptors` | Descripteurs BOAMP présents dans les avis (vocabulaire des domaines) |

Toutes les routes privées exigent le cookie de session `tg_session` (`401` sinon) ;
l'organisation vient de la session, jamais de la requête. Une ressource d'une autre
organisation répond `404`. Les écritures du profil exigent le rôle `owner` ou
`admin` (`403` pour `member`). Une requête non sûre dont l'en-tête `Origin` n'est
pas autorisé est refusée (`403`). Isolation, rôles, limitation et versions sont
testés dans `backend/tests/test_onboarding_integration.py`.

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

### Annotation (évaluation humaine du classement)

| Méthode | Route | Réponse |
|---|---|---|
| GET | `/annotation/campaigns` | Campagnes de l'organisation, avec mes notes, le total et le nombre d'annotateurs |
| GET | `/annotation/campaigns/{id}/task?item_id=` | Prochain avis non jugé par moi (ou celui demandé) : entreprise anonymisée, marchés antérieurs, avis ; jamais la méthode ni l'issue réelle |
| PUT | `/annotation/items/{item_id}/judgment` | Ma note 0-3 (+ commentaire), remplacée si elle existe ; renvoie l'avis suivant |
| GET | `/annotation/campaigns/{id}/report` | P@5, P@10, MRR, nDCG@10 par méthode sur les notes moyennes ; accord entre annotateurs ; contrôle sur les marchés remportés |
