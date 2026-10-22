# Contribuer à TenderGraph AI

## Branches

- `main` est protégée : pas de push direct, PR obligatoire, 1 review, CI verte.
- Nommage : `<type>/s<sprint>-<sujet>` — ex. `feat/s1-boamp-collector`,
  `fix/s2-kafka-dlq`, `infra/s0-tf-bootstrap`, `docs/s0-architecture`.

## Commits (Conventional Commits)

`<type>(<scope>): <résumé à l'impératif>`

Types : `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`, `infra`.
Scopes : `ingestion`, `kafka`, `spark`, `ai`, `backend`, `frontend`, `tf`, `ci`, `repo`.

Exemple : `feat(ingestion): add BOAMP incremental collector with pagination`

## Règles non négociables

1. Aucun secret dans Git (pre-commit + gitleaks bloquent les cas courants).
2. Aucune donnée synthétique présentée comme réelle. Les fixtures synthétiques
   vont dans `tests/fixtures/synthetic/` ; les réponses réelles enregistrées dans
   `tests/fixtures/recorded/` avec leur date et URL de collecte.
3. Aucun `terraform apply` sans plan partagé et accord explicite de l'équipe.
4. Ne jamais écrire « ça marche » sans la sortie réelle de la commande.
5. Tout ajout de service AWS est accompagné d'une estimation de coût.

## Contrats partagés

Les interfaces entre composants sont versionnées dans `docs/` et toute
modification passe par une PR relue par les deux autres membres :

- `docs/data/event-envelope.md` — format des messages Kafka (Omar)
- `docs/data/tender-schema.md` — schéma canonique d'un marché (Omar + Viet)
- `docs/api/openapi.yaml` — contrat de l'API REST (Viet)
