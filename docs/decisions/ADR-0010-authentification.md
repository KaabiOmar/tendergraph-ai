# ADR-0010 — Authentification gérée par l'API

- Statut : accepté (implémenté le 29/11/2026)
- Décision : comptes gérés par FastAPI (Argon2, sessions en cookie HttpOnly),
  organisations et rôles en base. Amazon Cognito documenté comme alternative.
- Raison : développement local sans dépendance cloud, contrôle complet de
  l'isolation par organisation, testable en CI.
- Conséquences : responsabilité de la sécurité des mots de passe (hachage,
  limitation des tentatives, réinitialisation) à implémenter et tester.

## Mise en œuvre

- `backend/app/auth.py` : Argon2id (`argon2-cffi`), jeton de session de 256 bits
  dont seule l'empreinte SHA-256 est stockée (`user_sessions`), expiration
  `SESSION_TTL_DAYS`, révocation à la déconnexion.
- Cookie `tg_session` : `HttpOnly`, `SameSite=Lax`, `Secure` derrière HTTPS
  (`SESSION_COOKIE_SECURE`). Le frontend appelle l'API sur la même origine
  (réécriture Next.js), le cookie n'est jamais lisible par le JavaScript.
- Limitation : 5 échecs par adresse en 15 minutes -> `429` (`login_attempts`).
- CSRF : `SameSite=Lax` + refus des requêtes non sûres dont l'`Origin` n'est pas
  autorisée (`OriginCheckMiddleware`).
- Rôles `owner` / `admin` / `member` ; écrire le profil exige `owner` ou `admin`.
- Journal `audit_logs` : inscription, connexion, modifications du profil,
  documents.
- Non fait : invitations de membres, réinitialisation du mot de passe,
  vérification de l'adresse e-mail, MFA.
