# Frontend — TenderGraph AI

Interface (en français) du prototype « Opportunity Discovery » : découverte d'avis BOAMP
pertinents pour les compétences d'une PME. Next.js 16 (App Router, Cache Components),
React 19, TypeScript strict, Tailwind CSS 4.

Toutes les données viennent de l'API FastAPI (`/api/v1`) : aucune donnée fictive dans l'application.
Les parcours sont décrits dans `docs/functional/parcours-et-cas-usage.md` et le contrat d'API
dans `docs/api/endpoints.md`.

## Prérequis

- Node.js ≥ 20 et npm.
- L'API démarrée sur `http://localhost:8000` (Swagger : http://localhost:8000/docs). Le CORS de l'API
  autorise `http://localhost:3000`.

## Installation et lancement

```bash
cd frontend
npm install
cp .env.example .env.local   # optionnel : seulement si l'API n'est pas sur http://localhost:8000
npm run dev                  # http://localhost:3000
```

## Variable d'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` | URL de base de l'API, sans `/api/v1`. Utilisée par les Server Components et par le navigateur (actions). |

Aucun fichier `.env` n'est versionné ; seul `.env.example` l'est.

## Scripts npm

| Script | Effet |
|---|---|
| `npm run dev` | Serveur de développement sur le port 3000. |
| `npm run build` | Build de production (échoue si une lecture dynamique n'est pas sous `<Suspense>`). |
| `npm run start` | Sert le build de production sur le port 3000. |
| `npm run lint` | ESLint (`eslint-config-next`). |
| `npm run typecheck` | `next typegen` puis `tsc --noEmit`. |
| `npm run gen:api` | Régénère `src/lib/api/schema.d.ts` depuis le contrat OpenAPI. |
| `npm run check` | `gen:api` + `lint` + `typecheck` + `build` — à faire passer avant de livrer. |

## Types de l'API

- `src/lib/api/openapi.json` est **généré par le backend** : ne jamais le modifier à la main.
  Quand le contrat change, recopier le fichier exporté par le backend puis lancer `npm run gen:api`.
- `src/lib/api/schema.d.ts` est produit par `openapi-typescript` (7.x) à partir de ce contrat.
- `src/lib/api/client.ts` expose un client typé `openapi-fetch` (0.17.x) et des alias de types
  (`RecommendationItem`, `Opportunity`…) dérivés du schéma généré — aucun type d'API n'est écrit à la main.
  Seule exception : la forme `Problem` (`application/problem+json` : `type`, `title`, `status`, `detail`,
  `request_id`), absente du contrat OpenAPI, lue de façon défensive par `settle()`.

## Pages

| Route | Contenu | Endpoints |
|---|---|---|
| `/` | Vue d'ensemble : indicateurs (avis ouverts, nouveaux sur 7 jours, recommandations, prioritaires avec le seuil, pipeline, montant estimé des 10 premières déclaré par l'acheteur avec le nombre d'avis sans montant), échéances sous 14 jours, top 5, fenêtre de données, dernier matching et bouton « Relancer le matching ». | `GET /dashboard`, `POST /matches/run`, `GET /matches/{job_id}` |
| `/opportunites` | Recommandations paginées par curseur (« Charger plus »), filtres locaux (département, date limite, texte), tri (score global, date limite), score décomposé, passages cités, lien vers l'avis officiel, ajout au pipeline. | `GET /recommendations`, `POST /opportunities/{tender_id}/save` |
| `/opportunites/[id]` | Analyse d'une recommandation : en-tête de l'avis, score décomposé (administratif = « À vérifier »), passages cités tels que renvoyés avec leur référence remportée, description complète avec passages et termes communs surlignés, compétences partagées, points à vérifier, avis « Pertinent / Pas pertinent », ajout au pipeline. | `GET /recommendations/{id}`, `POST /feedback`, `POST /opportunities/{tender_id}/save` |
| `/profil` | Profil de l'entreprise : bandeau de provenance (`profile_source`), compétences par type (descripteurs BOAMP / codes CPV) avec source et état de validation, références remportées. | `GET /companies/me` |
| `/pipeline` | « Marchés suivis » (pipeline commercial) regroupés par statut (Nouveau → Écarté), changement de statut et notes. | `GET /opportunities`, `PATCH /opportunities/{id}` |

États communs : squelettes de chargement (`<Suspense>`), erreurs de l'API affichées avec `title`, `detail`
et `request_id`, page `not-found` (recommandation inconnue ou route absente), `error.tsx` en dernier recours.

## Règles d'affichage

- Un score est une **pertinence relative**, jamais une probabilité de gain ni une garantie d'éligibilité ;
  la mention est affichée à côté des scores.
- Une information absente est affichée « Non renseigné » ou « À vérifier », jamais devinée.
- Dates au format français (fuseau Europe/Paris), montants en euros via `Intl.NumberFormat('fr-FR')`.
- Surlignage : un passage n'est surligné que si `texte[char_start:char_end]` est identique au texte cité.
  Les positions des termes communs portent sur le texte `titre + "\n" + description` analysé par le moteur
  (`ai/matching/engine.py`) ; un terme non retrouvé à sa position n'est pas surligné.

## Structure

```
src/
  app/                     routes (App Router) : page, loading, error, not-found
    opportunites/[id]/     analyse d'une recommandation
    pipeline/  profil/
  components/              UI serveur (ui, score, highlighted-text) et client (actions, explorer, pipeline-board, nav)
  lib/
    api/openapi.json       contrat (généré par le backend)
    api/schema.d.ts        types générés (npm run gen:api)
    api/client.ts          client openapi-fetch + gestion des erreurs problem+json
    format.ts  labels.ts   formats fr-FR et libellés
```
