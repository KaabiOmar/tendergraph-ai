# Accès AWS de l'équipe

## Règles

- Jamais de clé AWS dans le code, dans `.env`, dans un message ou dans GitHub.
- MFA activé pour les trois utilisateurs IAM (vérifier dans IAM → Utilisateurs).
- Région de travail : `eu-west-3`.
- **Ne pas rejoindre ni créer d'AWS Organization** : sur un compte Free Plan,
  cela bascule le compte en Paid Plan et met fin aux crédits Free Tier.
- Aucun `terraform apply` sans accord explicite de l'équipe sur le plan.

## Profil CLI nommé

```bash
aws configure --profile tendergraph
# Region: eu-west-3 · Output: json
aws sts get-caller-identity --profile tendergraph
```

Les clés restent dans `~/.aws/credentials`, hors du dépôt. Pour aller plus loin,
on peut exiger le MFA pour les actions sensibles via une session temporaire
(`aws sts get-session-token --serial-number ... --token-code ...`).

## Permissions nécessaires au bootstrap

Le groupe `TenderGraph-Developers` doit permettre, pour la personne qui exécute
le bootstrap : création/configuration d'un bucket S3 préfixé `tendergraph-`,
`budgets:*` sur les budgets du compte, `sts:GetCallerIdentity`. Si le groupe
n'a pas ces droits, l'erreur `AccessDenied` le dira explicitement au `plan` ou
à l'`apply`.

## Échéance du Free Plan

Le compte Free Plan est fermé automatiquement **6 mois après sa création** ou à
épuisement des crédits. Noter ici la date de création du compte et la date
limite qui en découle : `____________`.
