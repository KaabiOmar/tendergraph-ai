# Modèle de classement entraîné à partir de zéro (Discovery)

> Généré par `python -m ai.evaluation.ranker_report` à partir de
> `data/training/results.json` et du modèle actif. Ne pas éditer à la main.

## Données (réelles)

| Élément | Valeur |
|---|---|
| Source | BOAMP, avis d'attribution (nature=ATTRIBUTION) |
| Étiquette positive | l'entreprise figure parmi les titulaires de l'avis d'attribution |
| Avis d'attribution exploités | 50755 (2024-12-02 → 2026-11-29) |
| Coupures temporelles | T1 = 2026-01-01, T2 = 2026-05-01 |
| train | 600 entreprises, 26787 couples, 2787 positifs ; candidats : positifs + 20 difficiles + 20 aléatoires (période : 9908 avis) |
| val | 150 entreprises, 6678 couples, 678 positifs ; candidats : positifs + 20 difficiles + 20 aléatoires (période : 9908 avis) |
| test | 250 entreprises, 3244250 couples, 1172 positifs ; candidats : tous les avis de la période (période : 12977 avis) |

Entraînement et validation : profil = marchés remportés avant T1, cibles dans [T1, T2). Test : profil avant T2, cibles après T2, entreprises disjointes, classement sur **tous** les avis de la période (comme en production).

Caractéristiques (16) : `bm25_log`, `dense_centroid`, `dense_max`, `cpv_group`, `cpv_division`, `cpv_missing`, `descriptor_share`, `descriptor_missing`, `geography`, `geography_missing`, `amount_gap`, `amount_missing`, `contract_type_match`, `contract_type_missing`, `text_missing`, `anchors_log`

## Résultats sur le test

| Méthode | P@5 | P@10 | R@10 | MRR | nDCG@10 | AUC |
|---|---|---|---|---|---|---|
| BM25 seul | 0.0728 | 0.058 | 0.1651 | 0.1949 | 0.1315 | 0.9333 |
| Cosinus e5 (centroïde) | 0.0944 | 0.0692 | 0.1945 | 0.2201 | 0.1567 | 0.9333 |
| Cosinus e5 (meilleure ancre) | 0.0744 | 0.0556 | 0.1619 | 0.2158 | 0.1384 | 0.9213 |
| Fusion RRF (moteur sans apprentissage) | 0.1024 | 0.0884 | 0.2586 | 0.2531 | 0.1926 | 0.9567 |
| **SGDClassifier log_loss (retenu)** {alpha: 0.0001} | 0.124 | 0.0984 | 0.311 | 0.3102 | 0.2363 | 0.9813 |
| Régression logistique {C: 1.0} | 0.1296 | 0.1004 | 0.3279 | 0.3205 | 0.2487 | 0.9822 |
| Forêt aléatoire {max_depth: 14} | 0.1104 | 0.0868 | 0.2912 | 0.2675 | 0.2082 | 0.9848 |

Écart de nDCG@10, SGD moins fusion RRF, par entreprise : moyenne +0.0438, IC 95 % bootstrap [+0.0189 ; +0.0693] ; SGD meilleur pour 100 entreprises, moins bon pour 52, égal pour 98.

Latence du modèle : 0.02 ms pour 1 000 candidats (hors calcul des caractéristiques).

Modèle actif : `ranker-sgd-20261129-ed9a24ab31ae` (empreinte `877a22abc0c5…`, run MLflow `df3835ca8af643a2833fa793978b48a5`).

## Pourquoi SGD et pas le meilleur score

La régression logistique est légèrement meilleure sur le test, mais l'écart est faible et elle ne sait pas apprendre de façon incrémentale. `SGDClassifier` (`partial_fit`) permet de personnaliser une copie du modèle par organisation à partir des retours, sans réentraîner le modèle global (§8.4.2).

## Limites (à dire en soutenance)

1. **Étiquette prudente** : « remporté par l'entreprise ». Un avis remporté par un autre n'est pas forcément hors sujet ; les précisions sont des bornes basses.
2. **Base de cibles très faible** : quelques marchés remportés parmi des milliers d'avis par entreprise ; P@10 = 0,10 signifie un marché réellement remporté dans le top 10 en moyenne.
3. **Rapprochement des titulaires par nom** (sans SIRET) : homonymes et graphies différentes possibles.
4. **Démarrage à froid** : une entreprise sans marché remporté n'a que ses prestations déclarées comme ancres, cas absent des données d'entraînement.
5. Capacité, effectif et préférences déclarées ne sont pas des caractéristiques : absentes des avis d'attribution, elles ne peuvent pas être apprises ici.
6. Pas encore d'annotation humaine indépendante (prévue par `docs/technical/evaluation.md`).
