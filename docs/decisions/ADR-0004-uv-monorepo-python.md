# ADR-0004 — Monorepo Python géré par uv, dépendances par groupes

- Statut : accepté
- Décision : un `pyproject.toml` racine, Python 3.12, `uv.lock` versionné,
  groupes de dépendances par domaine ajoutés avec le composant concerné.
- Conséquences : environnements identiques chez les trois développeurs et en
  CI (`uv sync --locked`). Les images Docker de chaque service installent
  uniquement leur groupe.
