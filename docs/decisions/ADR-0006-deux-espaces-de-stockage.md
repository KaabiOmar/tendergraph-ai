# ADR-0006 — Deux buckets S3 : Data Lake public et documents privés

- Statut : accepté
- Contexte : le cahier des charges place `applications/` dans l'arbre du Data
  Lake. Ces documents (attestations, références, offres) sont confidentiels.
- Décision : deux buckets distincts. Le bucket applications a des politiques IAM
  propres, un chiffrement dédié, des clés préfixées par organisation et un accès
  uniquement par URL signée courte.
- Conséquences : un rôle de traitement de données publiques n'a jamais accès aux
  documents privés ; cycle de vie et suppression RGPD gérés indépendamment.
