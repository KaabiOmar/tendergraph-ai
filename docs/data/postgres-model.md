# Modèle de données PostgreSQL

Source de vérité : `storage/database/models.py` ; migrations Alembic dans
`storage/database/migrations/` (`make db-migrate`). Ce document couvre le
sous-ensemble implémenté pour le prototype Discovery ; les tables du Bid
Assistant (`applications`, `generation_jobs`, ...) et l'authentification
(`users`, `organization_members`) viendront avec leurs composants.

## Tables publiques (avis officiels, partagés)

| Table | Rôle | Clés et index |
|---|---|---|
| `tenders` | Dernière version de chaque avis (schéma canonique) | `tender_uid` unique ; `search_tsv` (GIN, config `fr_unaccent`) ; `embedding vector(384)` (HNSW, cosinus) |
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
| `feedback` | Retour utilisateur sur une recommandation |

Toutes les tables ont des identifiants UUID et des dates `created_at` /
`updated_at` (sauf les journaux immuables : versions, passages, recommandations,
retours).

## Simplifications du prototype

- Une seule organisation configurée (pas d'authentification) : voir l'API.
- Le profil de démonstration est déduit des marchés publics remportés par une
  entreprise réelle (`ai/profiles/from_awards.py`), présenté comme tel.
