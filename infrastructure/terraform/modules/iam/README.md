# Module `iam`

- Rôle de l'instance : Session Manager (pas de SSH, pas de port 22) et lecture /
  écriture du seul bucket de sauvegarde. Aucune clé IAM sur la machine.
- Optionnel (`github_repository`) : fournisseur OIDC GitHub et rôle assumable
  uniquement depuis `repo:<propriétaire>/<dépôt>:ref:refs/heads/main`, limité à
  `ssm:SendCommand` sur les instances taguées `Project=TenderGraph-AI`. Aucune clé
  IAM personnelle dans GitHub.
