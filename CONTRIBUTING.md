# Contribuer à TenderGraph AI

Le dépôt n'est pas découpé par personne : chacun peut contribuer à tout
composant. La prochaine tâche se choisit dans
`docs/architecture/03-dependances-et-ordre-de-construction.md` parmi celles dont
les dépendances sont satisfaites.

## Branches

- `main` est protégée : pas de push direct, PR obligatoire, CI verte
  (et au moins une relecture dès que plusieurs personnes contribuent).
- Nommage : `<type>/<composant>-<sujet>` — ex. `feat/ingestion-boamp-collector`,
  `fix/kafka-dlq-offset`, `infra/tf-s3-module`, `docs/api-contract`.

## Commits (Conventional Commits)

`<type>(<scope>): <résumé à l'impératif>`

Types : `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`, `infra`.
Scopes : `ingestion`, `kafka`, `spark`, `storage`, `ai`, `bid`, `backend`,
`frontend`, `tf`, `ci`, `repo`.

## Règles non négociables

1. Aucun secret dans Git (pre-commit + gitleaks bloquent les cas courants).
2. Aucune donnée synthétique présentée comme réelle : fixtures synthétiques dans
   `tests/fixtures/synthetic/`, réponses réelles enregistrées dans
   `tests/fixtures/recorded/` avec date et URL de collecte.
3. Aucune information d'entreprise inventée (compétences, références,
   certifications, prix, déclarations).
4. Aucun `terraform apply` sans plan partagé et accord explicite.
5. Ne jamais écrire « ça marche » sans la sortie réelle de la commande.
6. Tout ajout de service AWS ou d'appel LLM payant est accompagné d'une estimation de coût.

## Contrats

Les interfaces entre composants sont listées dans `docs/technical/contrats.md`.
Les modifier impose de mettre à jour leurs tests et, pour les événements Kafka,
de régénérer les schémas (`make schemas`).
