# ADR-0010 — Authentification gérée par l'API

- Statut : proposé
- Décision : comptes gérés par FastAPI (Argon2, sessions en cookie HttpOnly),
  organisations et rôles en base. Amazon Cognito documenté comme alternative.
- Raison : développement local sans dépendance cloud, contrôle complet de
  l'isolation par organisation, testable en CI.
- Conséquences : responsabilité de la sécurité des mots de passe (hachage,
  limitation des tentatives, réinitialisation) à implémenter et tester.
