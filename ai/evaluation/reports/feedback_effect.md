# Effet des retours sur le classement (jugements indépendants)

> Généré par `python -m ai.evaluation.feedback_effect`. Ne pas éditer à la main.

Modèle global : `ranker-sgd-20261129-ed9a24ab31ae`. Personnalisation : η = 0.005, ordonnée à l'origine et caractéristiques constantes figées (mêmes réglages qu'en production).

Protocole : pour chaque entreprise du test (jamais vue à l'entraînement), un utilisateur simulé juge les K premiers avis d'après la vérité terrain (remporté ou non). Les métriques portent sur **les autres avis** de la période, jamais sur ceux qui ont servi à apprendre.

## Choix du pas η sur la validation

Écart moyen de nDCG@10 (après - avant) sur les avis non jugés, entreprises de validation classées sur tous les avis de leur période :

| η | K = 5 | K = 10 | K = 20 |
|---|---|---|---|
| 0.002 | +0.0018 [-0.0096 ; +0.0146] | +0.0049 [-0.0032 ; +0.0138] | -0.0027 [-0.0190 ; +0.0140] |
| 0.005 | +0.0046 [-0.0121 ; +0.0217] | +0.0054 [-0.0059 ; +0.0172] | -0.0038 [-0.0313 ; +0.0228] |
| 0.01 | -0.0007 [-0.0203 ; +0.0201] | -0.0126 [-0.0335 ; +0.0076] | -0.0277 [-0.0652 ; +0.0075] |
| 0.02 | -0.0118 [-0.0347 ; +0.0116] | -0.0286 [-0.0620 ; +0.0026] | -0.0659 [-0.1073 ; -0.0276] |
| 0.05 | -0.0601 [-0.0982 ; -0.0239] | -0.1006 [-0.1365 ; -0.0669] | -0.0859 [-0.1228 ; -0.0525] |

Meilleur η sur la validation (moyenne sur K) : **0.005** ; η utilisé en production : **0.005**.

## Résultat sur le test (η de la production)

| K avis jugés | Entreprises | Métrique | Avant | Après | Écart (IC 95 %) | Mieux / moins bien |
|---|---|---|---|---|---|---|
| 5 | 220 | nDCG@10 | 0.1569 | 0.1631 | +0.0062 [-0.0009 ; +0.0146] | 31 / 22 |
| 5 | 220 | P@10 | 0.0755 | 0.0755 | -0.0000 [-0.0023 ; +0.0023] | 3 / 3 |
| 5 | 220 | R@10 | 0.2312 | 0.2312 | -0.0000 [-0.0061 ; +0.0057] | 3 / 3 |
| 10 | 211 | nDCG@10 | 0.1346 | 0.1469 | +0.0123 [-0.0029 ; +0.0271] | 42 / 32 |
| 10 | 211 | P@10 | 0.0592 | 0.0621 | +0.0028 [-0.0024 ; +0.0081] | 17 / 10 |
| 10 | 211 | R@10 | 0.1802 | 0.2096 | +0.0294 [+0.0057 ; +0.0570] | 17 / 10 |
| 20 | 193 | nDCG@10 | 0.1025 | 0.1298 | +0.0274 [+0.0016 ; +0.0548] | 38 / 32 |
| 20 | 193 | P@10 | 0.044 | 0.0472 | +0.0031 [-0.0031 ; +0.0093] | 17 / 11 |
| 20 | 193 | R@10 | 0.1354 | 0.1744 | +0.0391 [+0.0075 ; +0.0721] | 17 / 11 |

## Limites

- Utilisateur simulé, honnête et cohérent avec la vérité terrain ; un vrai utilisateur juge la pertinence, pas le fait d'avoir remporté le marché.
- Les avis jugés sont presque tous des négatifs (peu de marchés remportés dans un top K) : on mesure surtout l'effet des « non pertinent ».
- Pas encore de mesure avec de vrais utilisateurs.
