# ADR-0004 — Monorepo Python géré par uv, dépendances par groupes

- Statut : proposé (Sprint 0)
- Décision : un `pyproject.toml` racine, Python 3.12, `uv.lock` versionné,
  groupes de dépendances par domaine ajoutés au sprint concerné.
- Conséquences : environnements identiques chez les trois développeurs et en
  CI (`uv sync --locked`). Les images Docker de chaque service installent
  uniquement leur groupe.
