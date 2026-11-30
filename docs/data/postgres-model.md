# Modèle de données PostgreSQL

Source de vérité : `storage/database/models.py` ; migrations Alembic dans
`storage/database/migrations/` (`make db-migrate`). Ce document couvre le
sous-ensemble implémenté (Discovery, comptes, onboarding) ; les tables du Bid
Assistant (`applications`, `generation_jobs`, ...) viendront avec leur composant.

## Tables publiques (avis officiels, partagés)

| Table | Rôle | Clés et index |
|---|---|---|
| `tenders` | Dernière version de chaque avis (schéma canonique), BOAMP ou TED | `tender_uid` unique ; `search_tsv` (GIN, config `fr_unaccent`) ; `embedding vector(384)` (HNSW, cosinus) ; `notice_identifier` (index) et `duplicate_of_id` : un avis TED déjà publié au BOAMP pointe vers l'avis BOAMP et sort du matching (ADR-0018) ; `terms` (JSONB) : conditions et critères lus dans l'avis (ADR-0019) |
| `tender_versions` | Historique `(tender_id, version_hash, collected_at)` | unique `(tender_id, version_hash)` |
| `tender_chunks` | Passages citables du titre et de la description, avec positions exactes | unique `(tender_id, chunk_index)` ; `embedding` HNSW |

`search_tsv` est une colonne générée : titre (poids A) + description (poids B)
avec la configuration `fr_unaccent` (français + suppression des accents), créée
par la migration.

## Tables privées (toujours filtrées par `organization_id`)

| Table | Rôle |
|---|---|
| `organizations` | Organisation cliente |
| `companies` | Entreprise de l'organisation ; `profile_source` dit d'où vient le profil |
| `company_skills` | Compétences avec `kind` (`descriptor`, `cpv`, `declared`), `source`, `occurrences`, `validated` |
| `company_references` | Marchés remportés (références vérifiables) + embedding en mode requête |
| `company_preferences` | Zones, montants, délai minimal avant date limite |
| `match_runs` | Une exécution du matching : méthode, modèle, paramètres, statut |
| `recommendations` | Résultat classé : `MatchScore` décomposé + explication (JSON) |
| `saved_opportunities` | Pipeline commercial (statut, notes) |
| `feedback_events` | Retour (FeedbackEvents) : avis, note, motifs, score initial, caractéristiques, caractéristiques apprises, versions avant/après, statut, changements, latence ; unique `(organization_id, idempotency_key)` |
| `personalized_models` | Poids du modèle personnalisé d'une entreprise (PersonalizedWeights) : coefficients, ordonnée à l'origine, version (verrou optimiste), modèle global de référence |
| `outbox_events` | Transactional outbox vers Kafka : sujet, clé, charge utile versionnée, publication, tentatives, dead-letter |
| `company_services` | Prestations déclarées (livrables, technologies, mots-clés) + embedding en mode requête : ancres du matching |
| `company_locations` | Siège, agences, zones d'intervention (département, rayon) ; `source` `declared` ou `sirene` |
| `company_certifications` | Certifications, dates d'obtention et d'expiration, document justificatif |
| `company_documents` | Documents privés : métadonnées et empreinte SHA-256 ; le fichier est dans le stockage privé (ADR-0006), jamais dans le Data Lake |
| `profile_versions` | Instantané JSON du profil à chaque validation, empreinte complète et empreinte des seules données lues par le moteur |

`companies` garde aussi le dernier contrôle SIRENE (`sirene_active`,
`sirene_checked_at`, `sirene_snapshot` : valeurs publiques vues, comparées au profil
sans appel réseau ; mis à jour par l'application des champs SIRENE, le bouton
« Revérifier » et `make sirene-recheck`).
`companies` porte aussi l'identité (SIRET, NAF, taille, site, langues), les
domaines (descripteurs BOAMP), la capacité, `provenance` (champ -> source,
validation, date), l'étape d'onboarding et la version courante du profil.
`company_preferences` distingue exclusions, critères stricts (`strict_criteria`)
et préférences souples. Un champ inconnu reste `NULL`, jamais 0.
`company_references.origin` vaut `boamp_award` (avis officiel, validé) ou
`declared` (saisi par l'entreprise, non vérifié). `match_runs.profile_version`
relie chaque exécution à la version du profil utilisée.

## Bid Assistant (privé)

| Table | Rôle |
|---|---|
| `applications` | Dossier de candidature : appel d'offres (unique par organisation), statut du workflow |
| `application_files` | Fichier du DCE : nom, chemin dans l'archive, format lu dans les octets, empreinte (unique par dossier), clé du stockage privé, lisibilité et problèmes (OCR requis, protégé…), type de pièce, confiance et méthode |
| `document_blocks` | Texte extrait, dans l'ordre, avec page (PDF), section (DOCX) ou feuille (XLSX) : sert aux citations |
| `tender_requirements` | Exigence (TenderRequirements) : nature, catégorie, obligatoire, pièce attendue, données (plan, pondération, limite), source et extrait exact, confiance, méthode, statut, validée / modifiée / écartée |
| `generated_documents` | Pièce produite (une par pièce et par dossier) : mode, trame (`code@version`) ou fichier imposé, format, statut (`draft`/`validated`, par qui, quand), sections avec sources, zones du modèle, contrôles de fidélité, nombre de pages, version courante |
| `document_versions` | Chaque version : origine (`generated`, `regenerated`, `filled` : modèle imposé rempli, y compris après saisie de prix, `human_edit`), note, clé du stockage privé, SHA-256, taille, auteur |
| `application_exports` | Export ZIP : type (`submission`/`internal`), brouillon ou non, manifeste (chemin, empreinte, rôle), résumé des contrôles au moment de l'export, clé du stockage privé |

## Modèles de classement (global)

| Table | Rôle |
|---|---|
| `ranking_model_versions` | Version entraînée : type, chemin dans `MODEL_STORE_URI`, empreinte SHA-256, version des caractéristiques, métriques, données, run MLflow ; une seule ligne `active` (index unique partiel), `activated_at` pour le retour arrière |

`recommendations` garde les valeurs initiales du modèle global (`initial_rank`,
`initial_score_*`), le vecteur de caractéristiques (RankingFeatures) et la version
personnalisée qui a calculé le score courant.

`company_references` garde aussi le montant estimé et le type de marché de
l'avis (caractéristiques du modèle).

## Comptes (privé)

| Table | Rôle |
|---|---|
| `users` | Adresse (unique, minuscules), empreinte Argon2id du mot de passe |
| `organization_members` | Rôle de l'utilisateur dans l'organisation (`owner`, `admin`, `member`) |
| `user_sessions` | Empreinte SHA-256 du jeton, organisation active, expiration, révocation |
| `login_attempts` | Échecs de connexion (limitation par adresse) |
| `audit_logs` | Journal des actions (connexion, profil, documents) |

Toutes les tables ont des identifiants UUID et des dates `created_at` /
`updated_at` (sauf les journaux immuables : versions, passages, recommandations,
retours).

## Simplifications du prototype

- Le profil de démonstration est déduit des marchés publics remportés par une
  entreprise réelle (`ai/profiles/from_awards.py`), présenté comme tel.

## Annotation (privé, par organisation)

| Table | Rôle |
|---|---|
| `annotation_campaigns` | Campagne : nom, protocole de construction (entreprises, profondeur, méthodes, version du modèle) |
| `annotation_items` | Avis à juger pour une entreprise anonymisée (`company_ref` haché, libellé « Entreprise n° k »), profil (marchés antérieurs), avis, rang de chaque méthode et issue réelle (cachés aux annotateurs), ordre de présentation |
| `annotation_judgments` | Note 0-3 d'un annotateur (une par avis et par personne, `CHECK` 0-3), commentaire |
| `annotation_llm_judgments` | Note 0-3 d'un LLM juge (modèle, version de grille, justification), **à part** des notes humaines : les mesures humaines n'en dépendent jamais |
