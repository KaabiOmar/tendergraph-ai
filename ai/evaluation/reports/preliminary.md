# Évaluation préliminaire du prototype (étiquette faible)

> **À lire avant les chiffres.** Ce n'est pas l'évaluation du projet. Elle sert
> uniquement à choisir entre des variantes simples pour la démonstration.
> L'évaluation de référence (attributions DECP, séparation temporelle,
> annotation manuelle, MLflow) est l'étape suivante, voir
> `docs/technical/evaluation.md`.

Reproduire : `uv run --env-file .env --group backend --group ai python -m ai.evaluation.preliminary`

## Protocole

| Élément | Valeur |
|---|---|
| Date | 17/11/2026 |
| Candidats | 5 888 appels d'offres BOAMP réels encore ouverts (collecte 19/10–17/11/2026) |
| Requêtes | 38 avis d'attribution BOAMP réellement remportés par ADIMEO (2017–2026) |
| « Pertinent » | L'avis porte un descripteur BOAMP `Informatique…`, `Logiciel`, `Site internet` ou `Progiciel` |
| Pertinents | 205 (taux de base 3,5 %) |
| Modèle dense | `intfloat/multilingual-e5-small`, sans entraînement |

## Résultats

| Méthode | P@10 | P@50 | P@100 |
|---|---|---|---|
| Mots-clés (recouvrement de termes) | 0,30 | 0,36 | 0,25 |
| BM25 (meilleur score sur les références) | 0,70 | 0,32 | 0,28 |
| Dense e5 (centroïde des références) | 0,30 | 0,22 | 0,17 |
| Dense e5 (meilleure référence) | 0,60 | 0,30 | 0,19 |
| Secteur (groupes CPV partagés) | 1,00 | 0,78 | 0,74 |
| RRF(BM25, dense) | 0,90 | 0,44 | 0,32 |
| **RRF(BM25, dense, secteur)** — retenu | **1,00** | **0,68** | **0,54** |

Mesures complémentaires :
- préfixes e5 : références en `query:` et avis en `passage:` donnent P@10 = 0,60,
  contre 0,20 avec `query:` des deux côtés (mesure du 17/11, même protocole) ;
- la similarité cosinus d'e5-small entre passages et références ne distingue
  pas les avis informatiques des autres (meilleur passage : médiane 0,887 contre
  0,885). D'où l'exigence d'un terme discriminant commun pour citer un passage.

## Limites (à ne pas omettre en soutenance)

1. **Étiquette faible et bruitée.** Les descripteurs sont saisis par l'acheteur
   et souvent incomplets. Des avis pertinents (« Refonte, développement,
   maintenance… internet ») sont comptés comme non pertinents.
2. **Circularité du signal secteur.** CPV et descripteurs viennent du même
   acheteur : le score de 0,78 du secteur seul est mécaniquement gonflé sur
   cette étiquette. Il ne prouve pas que le secteur trouve des opportunités
   *adjacentes*, ce qui est justement la valeur recherchée.
3. **Une seule entreprise**, et une seule date : aucun intervalle de confiance.
4. **Pertinent ≠ remporté.** Rien ici ne mesure la capacité à retrouver les
   marchés réellement gagnés : c'est l'objet de l'évaluation DECP.

## Choix pour le prototype

Fusion RRF (k = 60) de BM25, du centroïde dense et du secteur CPV -> score de
compétences relatif, combiné à la géographie et au délai (`ai/matching/`).
Aucun modèle entraîné : l'affinage du bi-encoder et le learning-to-rank sont
prévus à l'étape d'entraînement.
