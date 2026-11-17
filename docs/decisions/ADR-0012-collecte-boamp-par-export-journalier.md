# ADR-0012 — Collecte BOAMP par export journalier

- Statut : accepté (17/11/2026)
- Contexte : l'endpoint `/records` de l'API Opendatasoft refuse `offset + limit > 10 000`
  (vérifié : `InvalidRESTParameterError`), alors que les 12 derniers mois comptent
  122 678 avis.
- Décision : le collecteur utilise `/exports/jsonl`, sans limite de fenêtre, avec
  une requête par jour de parution (maximum observé : 714 avis par jour). Les
  collectes ciblées (ex. attributions d'un titulaire) passent par un seul export
  filtré, rangé en bronze par date de parution.
- Conséquences : pas de pagination à gérer ; une journée en échec n'empêche pas
  les suivantes et apparaît dans le rapport d'exécution ; la reprise incrémentale
  repart du dernier jour collecté avec 2 jours de recouvrement, sans réémettre
  les avis inchangés (hash du contenu).
