# ADR-0005 — Documents de consultation : import par l'utilisateur

- Statut : accepté (révisé avec l'ajout du Bid Assistant)
- Contexte : le Bid Assistant analyse les DCE. Ceux-ci sont hébergés sur des
  profils d'acheteurs hétérogènes, souvent derrière identification, avec des
  conditions d'utilisation propres.
- Décision : l'utilisateur importe les fichiers du DCE (ou une archive ZIP) dans
  son dossier ; la plateforme affiche les liens officiels. Pas d'automatisation
  de téléchargement sur les profils d'acheteurs sans étude des autorisations.
- Conséquences : le Bid Assistant fonctionne sur tout DCE, quelle que soit la
  plateforme. Les avis BOAMP/TED restent la base du RAG Discovery.
