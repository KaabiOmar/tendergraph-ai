# ADR-0013 — Matching hybride sans entraînement pour le prototype de démonstration

- Statut : remplacé par l'ADR-0015 quand un modèle entraîné est actif (29/11/2026) ;
  reste le classement de repli sans modèle et la référence de comparaison.
- Contexte : le prototype doit être présenté sur des données réelles avant
  l'entraînement des modèles. Mesure préliminaire sur étiquette faible
  (`ai/evaluation/reports/preliminary.md`) : BM25 seul P@50 = 0,32 ; dense
  e5-small seul 0,22 à 0,30 ; RRF(BM25, dense) 0,44 ; RRF(BM25, dense, secteur
  CPV) 0,68. La similarité e5-small seule ne sépare pas les passages
  informatiques des autres.
- Décision : fusion RRF (k = 60) de BM25, du centroïde dense
  `intfloat/multilingual-e5-small` et des groupes CPV des marchés remportés, puis
  `MatchScore` décomposé (compétences relatives, géographie, délai ; administratif
  à `None`). Une citation exige proximité sémantique **et** terme discriminant
  commun, et ses positions sont vérifiées contre le texte de l'avis.
- Conséquences : classement explicable sans modèle entraîné ; le score de
  compétences est relatif à une exécution, pas absolu. Le signal secteur est en
  partie circulaire avec l'étiquette faible (CPV et descripteurs saisis par le
  même acheteur) : sa valeur réelle sera mesurée par l'évaluation DECP avec
  séparation temporelle, comme le bi-encoder affiné et le learning-to-rank.
