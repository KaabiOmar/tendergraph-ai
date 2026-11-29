# Protocole d'évaluation (données réelles uniquement)

## Discovery

**Vérité terrain** : les avis d'attribution BOAMP/TED et les données essentielles
de la commande publique (DECP) indiquent quelle entreprise a remporté quel marché.

1. Sélectionner des entreprises du numérique ayant remporté plusieurs marchés.
2. Construire leur profil à partir d'informations antérieures à une date T
   (attributions avant T, activité déclarée, descriptions publiques sourcées).
3. Requête sur les avis publiés après T ; pertinents certains = marchés remportés.
4. Annotation manuelle du top-20 de chaque méthode (0 hors sujet, 1 adjacent,
   2 pertinent, 3 cœur de métier), deux annotateurs, accord inter-annotateurs mesuré.
5. Méthodes comparées : mots-clés, BM25, embeddings, embeddings + rerank, hybride + contraintes.
6. Métriques : P@5, P@10, R@10, MRR, nDCG@10, latence ; suivi MLflow.

Limite : un marché non remporté n'est pas forcément non pertinent ; le rappel sur
attributions est une borne prudente.

État (29/11/2026) : points 1 à 3, 5 et 6 réalisés sur les avis d'attribution
BOAMP, toutes entreprises confondues (pas seulement le numérique), avec
séparation par date et par entreprise et suivi MLflow. Résultats, intervalles
de confiance et limites : `ai/evaluation/reports/ranker.md` (généré). Le
point 4 (annotation manuelle du top-20) reste à faire par l'équipe.

## Bid Assistant

**Corpus** : 20 à 30 DCE réels téléchargés sur des profils d'acheteurs publics,
avec URL, date et conditions d'accès consignées dans `docs/data/`.

| Mesure | Méthode |
|---|---|
| Classification documentaire | Type annoté manuellement par fichier → exactitude, matrice de confusion |
| Extraction des exigences | Annotation manuelle des exigences (référence) → précision, rappel, rappel des exigences obligatoires |
| Critères et pondérations | Exactitude ; aucune pondération inventée (taux attendu : 0) |
| Pièces manquantes | Taux de détection sur dossiers où des pièces sont volontairement retirées |
| Préremplissage | Champs corrects / champs préremplis, sur une entreprise autorisée |
| Citations | Part des citations vérifiables dans le document source ; part d'affirmations non sourcées |
| Fichiers générés | Validité DOCX/XLSX/PDF, conservation des formules et styles (tests automatiques) |
| Temps et corrections | Comparaison manuelle vs assistée sur des dossiers réels autorisés |

Les fixtures synthétiques servent uniquement aux tests techniques et sont
rangées dans `tests/fixtures/synthetic/`.
