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
de confiance et limites : `ai/evaluation/reports/ranker.md` (généré).

**Point 4 — annotation : outil prêt, notes à saisir par l'équipe** (01/12/2026).

- Campagne : 20 entreprises tirées du test (jamais vues à l'entraînement), les 10
  premiers avis de chaque méthode (BM25, cosinus e5, fusion RRF, modèle entraîné)
  réunis sans doublon (« pooling ») : **523 avis** à juger
  (`ai/evaluation/annotation_pool.py`). La liste des avis du test est reconstruite
  et vérifiée ligne à ligne contre `test.npz` avant usage.
- Aveugle : l'annotateur ne voit ni la méthode, ni le rang, ni si l'entreprise a
  remporté le marché. Les entreprises sont anonymisées (« Entreprise n° k »,
  identifiant haché avec un sel jamais conservé) et décrites par les intitulés de leurs marchés antérieurs :
  une entreprise individuelle porte le nom d'une personne. 9 avis sur 523 citent
  leur titulaire (marques, marchés sans mise en concurrence) ; l'entreprise jugée
  n'étant jamais nommée, cela ne révèle pas l'issue.
- Saisie : page « Annotation » de l'application (sans lien vers l'avis d'attribution, qui nomme le titulaire), touches 0 à 3, commentaire
  facultatif, retour possible sur une note. Une campagne appartient à une
  organisation ; chaque membre est un annotateur.
- Résultats : réservés aux responsables (owner, admin), sinon relire les résultats après chaque note révélerait l'issue d'un avis ; page « Résultats » et `ai/evaluation/reports/annotation.md`
  (P@5, P@10, MRR, nDCG@10 sur la note moyenne ; avis non jugés ignorés ; accord
  exact, à un point, sur « pertinent » et kappa de Cohen pondéré entre les deux
  annotateurs les plus actifs).

```bash
make annotation-campaign ORG="Démonstration TenderGraph"   # crée la campagne (≈ 1 min)
make annotation-report CAMPAIGN=<id>                       # écrit le rapport
```

**LLM juge (01/12/2026)** : faute d'annotateurs humains à ce stade, les 523 avis ont
été notés par un modèle de langue (Claude Opus 5.5) avec la même grille et les mêmes
informations qu'un humain, à l'aveugle (`ai/evaluation/annotation_llm.py`, grille
`grille-v1`). Ces notes sont rangées à part (`annotation_llm_judgments`) et présentées
comme telles : **ce ne sont pas des jugements humains**. Résultats et contrôle :
`ai/evaluation/reports/annotation.md`.

Reste possible : faire noter tout ou partie des avis par des personnes ; le rapport
calcule alors l'accord humain / LLM, qui dira si les notes du LLM sont fiables.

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
