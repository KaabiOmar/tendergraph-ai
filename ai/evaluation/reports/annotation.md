# Évaluation humaine du classement (annotation)

> Généré par `python -m ai.evaluation.annotation_campaign report`. Ne pas éditer à la main.

Campagne : Classement Discovery — 20 entreprises, top 10 — 0 avis jugés sur 523, 0 annotateur(s).

Protocole : {"seed": 20261201, "depth": 10, "scale": "0 hors sujet, 1 adjacent, 2 pertinent, 3 cœur de métier", "split": "test (entreprises jamais vues à l'entraînement, avis publiés après T2)", "created": "2026-11-30T23:10:33.191881+00:00", "methods": {"bm25": "BM25 seul", "model": "Modèle entraîné", "hybrid_rrf": "Fusion RRF (moteur sans apprentissage)", "cosine_centroid": "Cosinus e5 (centroïde)"}, "companies": 20, "model_version": "1b07ce71-b002-4110-ac73-93bd8a7b1531"}

Échelle : 0 hors sujet, 1 adjacent, 2 pertinent, 3 cœur de métier ; pertinent = note ≥ 2 ;
note d'un avis = moyenne des annotateurs. Les avis non encore jugés sont ignorés.

| Méthode | Entreprises | P@5 | P@10 | MRR | nDCG@10 |
|---|---|---|---|---|---|
| BM25 seul | 0 | 0.0 | 0.0 | 0.0 | 0.0 |
| Cosinus e5 (centroïde) | 0 | 0.0 | 0.0 | 0.0 | 0.0 |
| Fusion RRF (moteur sans apprentissage) | 0 | 0.0 | 0.0 | 0.0 | 0.0 |
| Modèle entraîné | 0 | 0.0 | 0.0 | 0.0 | 0.0 |

## Accord entre annotateurs

Pas encore deux annotateurs sur les mêmes avis.

## Contrôle

Avis réellement remportés parmi les avis jugés : 0, dont 0 jugés pertinents (les annotateurs ne le savaient pas).

## LLM juge (claude-opus-5-5, grille-v1) — à part des notes humaines

Un modèle de langue a noté 523 avis à l'aveugle, avec la même grille et les mêmes
informations qu'un annotateur humain (`ai/evaluation/annotation_llm.py`). **Ce ne sont pas des
jugements humains** : ces chiffres mesurent l'avis d'un LLM, utile tant qu'aucune annotation humaine
ne les confirme ou ne les corrige.

| Méthode | Entreprises | P@5 | P@10 | MRR | nDCG@10 |
|---|---|---|---|---|---|
| BM25 seul | 20 | 0.6 | 0.55 | 0.893 | 0.622 |
| Cosinus e5 (centroïde) | 20 | 0.79 | 0.745 | 0.881 | 0.782 |
| Fusion RRF (moteur sans apprentissage) | 20 | 0.81 | 0.815 | 0.892 | 0.83 |
| Modèle entraîné | 20 | 0.89 | 0.87 | 0.967 | 0.867 |

Contrôle : 24 avis réellement remportés notés par le LLM, dont 23 jugés pertinents.

Accord avec les humains : aucun avis noté par les deux à ce jour.
