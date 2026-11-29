# ADR-0015 — Modèle de classement entraîné à partir de zéro sur les attributions BOAMP

- Statut : accepté (29/11/2026). Remplace le classement de l'ADR-0013 quand un
  modèle est actif ; la fusion RRF reste le repli sans modèle.
- Contexte : le cahier des charges (§3.1, §8.4.1) exige un modèle supervisé
  entraîné sur des données réelles, sans poids préentraînés, qui alimente
  réellement les recommandations, avec apprentissage incrémental par
  organisation (§8.4.2).
- Données : avis d'attribution BOAMP (24 mois, ~50 000 avis avec titulaire).
  Étiquette : « l'entreprise figure parmi les titulaires ». Choisies plutôt que
  les DECP parce qu'elles ont la même forme que les appels d'offres du produit
  (titre, description, descripteurs, CPV, départements) : les caractéristiques
  sont calculées par le même code qu'en production (`ai/ranking/features.py`).
- Décision : `SGDClassifier(loss="log_loss")` après standardisation, sur 16
  caractéristiques (BM25, cosinus e5 au centroïde et à l'ancre la plus proche,
  CPV, descripteurs, géographie, écart de montant, type de marché, indicateurs de
  données manquantes, richesse du profil). Embeddings e5 utilisés comme
  caractéristiques seulement. Séparation par date (T1 = 01/01/2026, T2 =
  01/05/2026) et par entreprise (partition stable), test sur tous les avis de la
  période. Hyperparamètres choisis sur la validation ; suivi MLflow.
- Résultat mesuré (`ai/evaluation/reports/ranker.md`) : nDCG@10 0,236 contre
  0,193 pour la fusion RRF, écart +0,044 (IC 95 % bootstrap [+0,019 ; +0,069]).
  La régression logistique fait un peu mieux (0,249) mais n'a pas de
  `partial_fit` ; la forêt aléatoire fait moins bien (0,208).
- Score affiché : `skills` = indice de pertinence du modèle (0-100) ; global =
  0,85 x pertinence + 0,15 x faisabilité du délai (la géographie est déjà une
  caractéristique). Ce n'est ni une probabilité de gain ni une éligibilité.
- Exploitation : registre `ranking_model_versions` (une version active, retour
  arrière), fichiers vérifiés par empreinte SHA-256 avant chargement (joblib),
  version du modèle inscrite dans chaque exécution et chaque explication.
- Conséquences : un modèle doit être réentraîné si `FEATURES_VERSION` change
  (refusé au chargement sinon). Limites dans le rapport : étiquette prudente,
  rapprochement des titulaires par nom, démarrage à froid, capacité déclarée
  non apprise, pas encore d'annotation humaine.
