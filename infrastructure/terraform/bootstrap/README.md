# Bootstrap Terraform

Crée les ressources nécessaires **avant** tout autre Terraform : le bucket du
state distant et le budget AWS. Ce dossier utilise un **state local** (il ne
peut pas stocker son state dans un bucket qui n'existe pas encore).

## Ressources (plan attendu : 8 à créer)

| Ressource | Rôle | Coût |
|---|---|---|
| `aws_s3_bucket.tfstate` + 6 ressources de configuration | State distant versionné, chiffré, privé, HTTPS | quelques centimes/mois |
| `aws_budgets_budget.monthly` | Alertes à 25/50/80/100 % + prévision | budgets sans action : non facturés (à revérifier sur la page tarifs AWS Budgets) |

## Procédure (une seule personne — Awatef — après accord de l'équipe)

```bash
cd infrastructure/terraform/bootstrap
cp terraform.tfvars.example terraform.tfvars   # adapter les e-mails
terraform init
terraform plan -out=bootstrap.tfplan            # RELIRE : compte, région, 8 ressources
# ⛔ STOP : partager la sortie du plan avec l'équipe avant d'appliquer
terraform apply bootstrap.tfplan
terraform output state_bucket_name
```

Chaque destinataire doit **confirmer l'abonnement** dans l'e-mail envoyé par AWS
Budgets, sinon aucune alerte n'arrive.

## Sauvegarde du state local du bootstrap (optionnel, recommandé)

Après l'apply, on peut migrer ce state dans le bucket lui-même : ajouter un bloc
`backend "s3"` avec `key = "bootstrap/terraform.tfstate"` puis
`terraform init -migrate-state`.

## Destruction (fin de projet uniquement)

1. Détruire d'abord tous les environnements (`environments/dev` : `terraform destroy`).
2. Retirer `prevent_destroy = true` dans `main.tf`.
3. Vider le bucket, versions comprises (console S3 → « Vider »).
4. `terraform destroy`.
