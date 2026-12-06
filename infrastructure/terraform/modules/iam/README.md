# Module `iam`

- Rôle de l'instance : Session Manager (pas de SSH, pas de port 22), lecture /
  écriture du seul bucket de sauvegarde, lecture des secrets sous `parameter_path`
  (SSM Parameter Store, `infrastructure/deploy/render-env.sh`) et écriture des
  journaux des conteneurs dans le seul log group de l'application. Aucune clé IAM
  sur la machine.
- Optionnel (`github_repository`) : fournisseur OIDC GitHub et rôle assumable
  uniquement depuis `repo:<propriétaire>/<dépôt>:ref:refs/heads/main`, limité à
  `ssm:SendCommand` sur les instances taguées `Project=TenderGraph-AI`. Aucune clé
  IAM personnelle dans GitHub.
