# Plan de déploiement AWS — TenderGraph AI

> Rédigé le 01/12/2026 à partir du dépôt (`infrastructure/terraform/`, ADR-0006/0008/0009/0020,
> `04-cout-aws.md`) et des deux schémas cibles (fonctionnel et technique AWS).
> **Rien n'est créé sur AWS** sans relecture du `terraform plan` par l'équipe.
> Les coûts des services absents de `pricing/eu-west-3.json` sont des **ordres de grandeur**
> à relire avec `scripts/aws_prices.py` avant toute décision (règle du projet).

## État au 06/12/2026 : démonstration déployée (palier 1)

| Élément | Valeur |
|---|---|
| Site | https://tendergraphai.duckdns.org (sous-domaine DuckDNS gratuit vers l'Elastic IP ; certificat Let's Encrypt renouvelé par Caddy ; HTTP redirigé vers HTTPS) |
| Instance | `i-09f18cfe13e295995`, `m7i-flex.large` (t3.large refusé en Free Plan, ADR-0020 amendé) |
| Adresse fixe | Elastic IP `13.39.1.162` (ADR-0021) |
| Secrets | SSM Parameter Store `/tendergraph/dev/*` |
| Données | base de dev restaurée (9 489 avis, 200 recommandations), lake 176 Mo ; modèle entraîné absent (`data/models` à récupérer : classement de repli en attendant) |
| Compte de démonstration | `demo@tendergraph.local`, mot de passe dans `/tendergraph/dev/DEMO_USER_PASSWORD` |
| Sauvegarde | `s3://tendergraph-dev-backup-235665523304` (testée) |
| Alertes | budget 15 $/mois et alarme d'état, e-mail confirmé |
| Déploiement continu | workflow « Deploy » (lancé à la main), variables GitHub renseignées |

Vérifié : HTTPS et redirection, connexion (cookie `Secure`, `HttpOnly`), origine étrangère
refusée (403), ports 22/5432/9092/8000/3000 fermés, journaux CloudWatch par conteneur,
bucket non public. Restent : le modèle entraîné, la recette
fonctionnelle dans le navigateur et l'annotation humaine.

Corrections faites pendant le déploiement : type d'instance éligible au Free Plan, plugin
buildx installé par cloud-init (requis par `docker compose build`).

Utilisation : `aws ec2 start-instances` / `stop-instances --instance-ids i-09f18cfe13e295995
--profile tendergraph` ; éteinte, l'Elastic IP, le disque et les sauvegardes restent facturés (≈ 6,60 $/mois :
3,65 + 2,78 + 0,14).

## 1. Principe : deux paliers

| Palier | Objectif | Architecture | Coût |
|---|---|---|---|
| **1. Démonstration** | Mettre en ligne en HTTPS le prototype tel qu'il tourne aujourd'hui, pour la soutenance | ADR-0020 : une instance EC2 `t3.large`, toute la pile en Docker Compose, sauvegardes S3 | ≈ 7 $/mois en allumage à la demande |
| **2. Architecture cible** | Remplacer pas à pas des conteneurs par des services managés du schéma technique | Un module Terraform par service, `enable_<service> = false` par défaut, un ADR et un chiffrage chacun | Selon les services retenus (section 5) |

Le palier 1 est le seul nécessaire pour la démonstration. Le palier 2 dépend surtout de
**travail de code** (S3, Bedrock, Lambda) plus que de Terraform : il ne faut pas le lancer
avant que le palier 1 tourne.

## 2. Ce que devient chaque service du schéma technique

| Service du schéma | Rôle | Palier 1 (démo) | Palier 2 : condition | Coût indicatif |
|---|---|---|---|---|
| VPC | Réseau | VPC par défaut, sans NAT Gateway | inchangé | 0 $ |
| EventBridge Scheduler | Déclenchement | Optionnel : allumage 8 h - 19 h (module `scheduler`) | Déclenche les Lambda collectrices | ≈ 0 $ |
| AWS Lambda (collecteurs) | Collecte BOAMP, TED, SIRENE | Conteneur `refresh` sur l'instance (`scripts/refresh.py`) | Data Lake S3 natif d'abord (§ 5.2) | ≈ 0 $ (offre gratuite) |
| Amazon MSK | Streaming Kafka | Kafka en conteneur | **Déconseillé** | ≥ 70 $/mois (2 brokers minimum) |
| AWS Glue (Spark) | ETL bronze → silver | Spark local dans le conteneur `refresh` | Data Lake S3 natif d'abord | ≈ 0,44 $/DPU-h, 2 DPU minimum : quelques $/mois en batch quotidien |
| Amazon S3 (Data Lake) | bronze/silver/gold/documents | **Sauvegardes seulement** : le code ne gère que `file://` | Implémenter `s3://` dans `storage/` (§ 5.2) | ≈ 0,024 $/Go-mois |
| Amazon Textract | OCR des DCE | Analyse locale (pypdf, OCR local, ADR-0009) | **Indisponible en Free Plan** | — |
| Amazon Bedrock | LLM, embeddings | Aucun LLM utilisé (seule l'interface `LLMClient` existe) | Implémenter `BedrockLLMClient` (§ 5.3) | Facturé au token, plafond par job |
| Amazon RDS (PostgreSQL + pgvector) | Base de données | PostgreSQL + pgvector en conteneur | Optionnel, seulement si la base doit survivre à l'instance | ≈ 15 $/mois (db.t4g.micro + 20 Go) |
| ECS / EKS | Exécution de l'app | Docker Compose sur EC2 | **EKS déconseillé** ; ECS Fargate demande un Load Balancer | EKS ≈ 73 $/mois (plan de contrôle seul) ; ALB ≈ 20 $/mois |
| Amazon OpenSearch | Recherche hybride | pgvector + BM25 dans PostgreSQL (ADR-0002, ADR-0013) | **Redondant** avec pgvector | ≥ 30 $/mois |
| IAM | Accès | Fait (module `iam`) ; à compléter (§ 4, étape 2) | Un rôle ciblé par service | 0 $ |
| Secrets Manager | Secrets | **SSM Parameter Store** (SecureString, niveau standard) | Secrets Manager seulement si rotation automatique nécessaire | 0 $ (Secrets Manager : 0,40 $/secret/mois) |
| CloudWatch + SNS | Alertes, journaux | Fait (module `monitoring`) ; envoi des journaux à câbler | — | ≈ 0,40 $/mois |
| Terraform | IaC | Fait | — | 0 $ |
| GitHub Actions | CI/CD | CI faite ; **déploiement à écrire** | Construction des images dans la CI + ECR (§ 5.1) | 0 $ (dépôt public) |
| AWS Budgets | Suivi des coûts | Fait (`bootstrap/`) | — | 0 $ |
| S3 Glacier | Archivage | Inutile (< 10 Go) | Règle de cycle de vie si les volumes grossissent | ≈ 0 $ |

Pour le rapport et la soutenance : le schéma technique devient « l'architecture de
production », le palier 1 « la démonstration à coût borné », et ce tableau justifie
l'écart entre les deux.

## 3. Constats dans le dépôt (à corriger avant d'allumer l'instance)

1. **HTTPS obligatoire** : avec `SESSION_COOKIE_SECURE=true`, le navigateur n'envoie le
   cookie de session qu'en HTTPS. Sans certificat, la connexion à la démo ne marche pas.
2. **L'IP publique change à chaque démarrage** (pas d'Elastic IP, ADR-0020) : il faut un nom
   de domaine mis à jour au démarrage, ou payer une Elastic IP (étape 3).
3. ✅ `allowed_cidr` n'était pas exposé dans `environments/dev` : c'est corrigé (étape 2).
4. ✅ La sauvegarde n'incluait pas `data/models` (modèle de classement actif) : c'est corrigé.
5. ✅ Le log group CloudWatch restait vide : les conteneurs y écrivent désormais
   (`docker-compose.aws.yml`, droits IAM limités à ce log group).
6. ✅ T3 en mode « unlimited » par défaut : le choix est devenu explicite, avec la
   variable `cpu_credits`. Le défaut reste `unlimited` : en allumage à la demande, le
   surplus éventuel est minime. `standard` bride l'instance, sans surcoût.
7. ✅ Versions non figées : Compose est figé dans `cloud-init` (empreinte SHA-256
   vérifiée) et Terraform dans la CI (1.14.1).
8. ✅ `torch` tirait les bibliothèques CUDA : sous Linux, il vient maintenant de l'index CPU
   de PyTorch (`pyproject.toml`, `uv.lock`).
9. Kafka garde ses journaux dans le conteneur. Ils sont perdus si le conteneur est recréé,
   mais pas s'il redémarre. La tâche `kafka-init` recrée les topics à chaque `up`.
10. ✅ `CORS_ORIGINS` doit contenir l'origine publique (`https://<domaine>`), sinon l'API
    refuse la connexion (403, `OriginCheckMiddleware`). `render-env.sh` la déduit de
    `DOMAIN`.

## 4. Palier 1 : étapes de déploiement

### Étape 0 — Prérequis (une fois, sur chaque poste)

- Compte AWS **Free Plan** ; noter la date de création et la date limite (6 mois) dans
  `docs/setup/aws-access.md`. **Ne pas créer d'AWS Organization** (bascule en Paid Plan).
- Trois utilisateurs IAM avec MFA, groupe `TenderGraph-Developers`.
- Outils : AWS CLI v2, **Session Manager plugin** (indispensable pour
  `aws ssm start-session`), Terraform (version figée pour toute l'équipe), Docker.
- Profil CLI :

  ```powershell
  aws configure --profile tendergraph
  ```

  ```powershell
  aws sts get-caller-identity --profile tendergraph
  ```

*Créé sur AWS : rien (hors utilisateurs IAM).*

### Étape 1 — Bootstrap (une fois)

```powershell
cd infrastructure/terraform/bootstrap
copy terraform.tfvars.example terraform.tfvars   # adapter les e-mails et le budget
terraform init
terraform plan -out tfplan                       # relecture en équipe
terraform apply tfplan
terraform output state_bucket_name
```

*Créé sur AWS :* bucket S3 `tendergraph-tfstate-<compte>-eu-west-3` (versionné, chiffré,
privé, HTTPS seul) et **budget mensuel** avec alertes e-mail (15 $ dans l'exemple).

Ensuite, copier `environments/dev/backend.hcl.example` en `backend.hcl` avec le nom du bucket.

### Étape 2 — Combler les manques du code (en local, gratuit) — ✅ fait le 02/12/2026

Tout a été testé sur un poste, sans rien créer sur AWS (répétition décrite en 2g).

**2a. Images Docker**

- `infrastructure/docker/python/Dockerfile` : une seule image pour l'API, les tâches et
  les boucles (`python:3.12-slim-bookworm`, groupes `backend`, `ingestion`, `streaming` et
  `ai`, `torch` CPU, Java 17 pour PySpark, LibreOffice pour l'export PDF, utilisateur non
  root `10001`). Environ 2,8 Go une fois décompressée. Liste blanche du contexte :
  `Dockerfile.dockerignore`.
- `frontend/Dockerfile` : sortie `standalone` (`next.config.ts`), `node:22.23.4-alpine`,
  ≈ 300 Mo.
- `pyproject.toml` / `uv.lock` : sous Linux, `torch` vient de l'index CPU de PyTorch
  (plus de bibliothèques CUDA). macOS et Windows ne changent pas.

**2b. `docker-compose.prod.yml`** (surcharge de `docker-compose.yml`)

| Service | Rôle | Remarques |
|---|---|---|
| `postgres`, `kafka` | existants | plus aucun port publié, noms de conteneurs gérés par Compose |
| `migrate` | `alembic upgrade head` | tâche unique, avant `api` |
| `kafka-init` | `streaming.kafka.create_topics` | tâche unique et idempotente, avant `api` |
| `api` | `uvicorn` derrière Caddy (`--proxy-headers`) | healthcheck `/api/v1/health` |
| `outbox-relay` | relais outbox → Kafka | en continu |
| `refresh` | collecte → Spark → Postgres → embeddings → matching | **profil `collect`** : ne tourne que sur demande (gourmand en CPU) |
| `frontend` | `node server.js` | appelle `api:8000` pour le rendu serveur |
| `caddy` | HTTPS, `/api/v1/*` → API, le reste → frontend | **seul** service publié (80/443) ; certificats gardés dans un volume |

- `./data` est monté dans `/app/data`, là où la sauvegarde nocturne le lit.
- Limites mémoire par service. Au repos, la pile occupe ≈ 750 Mio.
- `docker-compose.aws.yml` : journaux de tous les conteneurs vers CloudWatch (pilote
  `awslogs`), seulement sur l'instance.

**2c. `infrastructure/docker/caddy/Caddyfile`** : certificat Let's Encrypt automatique pour
`{$DOMAIN}` et redirection de HTTP vers HTTPS. L'API est servie sur la même origine, sans
passer par Next.js. Le défi HTTP-01 exige que le port 80 soit joignable depuis Internet :
garder `allowed_cidr = "0.0.0.0/0"`.

**2d. Secrets et déploiement sur l'instance**

- `infrastructure/deploy/render-env.sh` lit les paramètres sous `/tendergraph/dev`
  (étape 5) et écrit le `.env` en `chmod 600`. Il y ajoute `COMPOSE_FILE` (les trois
  fichiers Compose) et `CORS_ORIGINS=https://<DOMAIN>`, et refuse un mot de passe
  PostgreSQL non conforme.
- `infrastructure/deploy/deploy.sh` enchaîne `render-env.sh`, la remise en ordre des droits
  sur `data/`, puis `docker compose build --pull` et `up -d --wait`.

**2e. Corrections Terraform** (`terraform validate` OK)

- `environments/dev` : nouvelles variables `allowed_cidr` et `cpu_credits`, sorties
  `parameter_path` et `app_log_group`.
- `modules/iam` : politique `app-runtime` :
  - lecture de `parameter/tendergraph/dev/*` ;
  - `logs:CreateLogStream` et `logs:PutLogEvents` sur le seul log group de l'application.
- `modules/compute` : `credit_specification` ; Compose figé (`v5.7.2`, empreinte SHA-256
  vérifiée) ; `data/models` ajouté à la sauvegarde.
- `modules/monitoring` : nom du log group passé en variable.
- CI : Terraform figé en 1.14.1. Nouveaux contrôles : validation de la pile de production
  et construction des deux images.
- Reste à faire avec l'étape 3 : si l'option A est retenue,
  `route53:ChangeResourceRecordSets` limité à la zone, et un service de mise à jour du DNS
  au démarrage.

**2f. Workflow `.github/workflows/deploy.yml`** (lancé à la main : `workflow_dispatch`)

- OIDC vers le rôle `github_deploy_role_arn`, puis `ssm:SendCommand` :
  `git checkout <commit>` suivi de `infrastructure/deploy/deploy.sh`. Le workflow attend le
  résultat et affiche la sortie de la commande.
- Variables GitHub (non secrètes) : `AWS_DEPLOY_ROLE_ARN`, `DEMO_INSTANCE_ID`. Sans elles, le
  job est ignoré.
- Pièges :
  - ne **pas** ajouter `environment:` au job : le `sub` du jeton OIDC ne correspondrait plus
    à `repo:KaabiOmar/tendergraph-ai:ref:refs/heads/main` ;
  - le rôle ne peut pas allumer l'instance : elle doit être démarrée avant.

**2g. Répétition générale en local** (faite le 02/12/2026)

Avec un fichier d'environnement de répétition (hors du dépôt), contenant `DOMAIN=localhost`,
`CORS_ORIGINS=https://localhost:8443`, `HTTP_PORT=8080`, `HTTPS_PORT=8443`, un
`DATA_DIR` vide et des secrets générés :

```powershell
docker compose -p tg-repetition --env-file <fichier> -f docker-compose.yml -f docker-compose.prod.yml up -d --build --wait
```

Vérifié :
- HTTPS via Caddy (certificat local) et redirection de HTTP vers HTTPS ;
- inscription et connexion : cookie `HttpOnly; Secure; SameSite=Lax`, une origine
  étrangère est refusée (403) ;
- page protégée rendue par Next.js ;
- export PDF par LibreOffice et session Spark dans le conteneur ;
- restauration d'un dump de la base de dev (9 489 avis, 200 recommandations) par la
  procédure de l'étape 7.

Non vérifié en local : la collecte réelle (profil `collect`), les journaux CloudWatch et le
certificat Let's Encrypt, qui demandent l'instance et le domaine.

### Étape 3 — Décider l'accès HTTPS (décision d'équipe)

| Option | Principe | Coût | Avis |
|---|---|---|---|
| **A. Domaine + DNS mis à jour au démarrage** | Domaine (gratuit avec le GitHub Student Pack, sinon ≈ 10 €/an), zone Route 53, petit service systemd qui met à jour l'enregistrement A avec l'IP lue par IMDSv2 | 0,50 $/mois + domaine | **Recommandée** |
| B. Domaine + Elastic IP | IP fixe, enregistrement A statique | ≈ 3,65 $/mois, même instance éteinte (≈ 22 $ sur 6 mois) | Plus simple, mais coûte 1/5 du crédit |
| C. IP brute | Pas de nom | 0 $ | IP différente à chaque démarrage, pas de certificat stable : à écarter |

L'option retenue s'ajoute à `pricing/eu-west-3.json` et `scripts/aws_cost.py`, puis on
régénère `04-cout-aws.md`, avec un court ADR.

### Étape 4 — Créer l'environnement `dev`

`environments/dev/terraform.tfvars` (non versionné) :

```hcl
aws_profile                = "tendergraph"
enable_demo_instance       = true
enable_work_hours_schedule = false   # allumage à la main (≈ 7 $/mois)
alert_email                = "<adresse de l'équipe>"
github_repository          = "KaabiOmar/tendergraph-ai"
allowed_cidr               = "0.0.0.0/0"   # requis pour Let's Encrypt (défi HTTP-01)
cpu_credits                = "unlimited"   # ou "standard" (bridée, sans surcoût)
```

```powershell
cd infrastructure/terraform/environments/dev
terraform init -backend-config=backend.hcl
terraform plan -out tfplan        # relecture en équipe : nombre de ressources, types, aucun 0.0.0.0/0 inattendu
terraform apply tfplan
terraform output
```

*Créé sur AWS :*

- S3 : bucket de sauvegarde (chiffré, versionné, privé, HTTPS seul, anciennes versions expirées).
- IAM : rôle et profil d'instance (SSM, sauvegarde, Parameter Store, journaux) ; fournisseur
  OIDC GitHub et rôle `tendergraph-dev-github-deploy`.
- EC2 : groupe de sécurité 80/443, instance `t3.large` Amazon Linux 2023, disque gp3 30 Go
  chiffré, IMDSv2 imposé.
- CloudWatch / SNS : alarme de contrôle d'état, sujet SNS + abonnement e-mail, log group 14 jours.

Ensuite :

- **confirmer l'abonnement SNS** (lien reçu par e-mail) ;
- reporter `demo_instance_id` et `github_deploy_role_arn` dans les variables GitHub du dépôt ;
- option A : créer la zone Route 53 et pointer les serveurs DNS du registraire vers elle.

### Étape 5 — Déposer les secrets

Générer des valeurs **neuves** (ne pas réutiliser celles du `.env` local), par exemple avec
`python -c "import secrets; print(secrets.token_hex(32))"` :

```powershell
aws ssm put-parameter --profile tendergraph --type SecureString --name /tendergraph/dev/POSTGRES_PASSWORD --value "<valeur générée>"
```

| Paramètre | Type | Contenu |
|---|---|---|
| `POSTGRES_PASSWORD` | SecureString | ≥ 16 caractères parmi `A-Z a-z 0-9 - _` (inséré dans une URL) |
| `EXPORT_SIGNING_KEY` | SecureString | `secrets.token_hex(32)` |
| `DOMAIN` | String | nom public, ex. `demo.<domaine>` |
| `HTTP_USER_AGENT` | String | identification auprès des API publiques, avec l'adresse de l'équipe |
| `DEMO_USER_PASSWORD` | SecureString | facultatif : compte de connexion du profil de démonstration |
| `COMPOSE_PROFILES` | String | facultatif : `collect` lance la collecte planifiée |
| `REFRESH_EVERY_SECONDS` | String | facultatif : défaut 21600 (6 h) |

Aucune apostrophe dans les valeurs (refusée par `render-env.sh`).

### Étape 6 — Premier déploiement

```powershell
aws ssm start-session --profile tendergraph --target <demo_instance_id>
```

Sur l'instance :

```bash
sudo -i
cloud-init status --wait                    # Docker installé, minuteur de sauvegarde actif
git clone https://github.com/KaabiOmar/tendergraph-ai /opt/tendergraph/app   # dépôt public : pas d'identifiant
cd /opt/tendergraph/app
bash infrastructure/deploy/deploy.sh        # .env depuis Parameter Store, build, up --wait
```

Le premier build prend plusieurs minutes (téléchargement de PyTorch, Spark et LibreOffice).
Le `.env` contient `COMPOSE_FILE` : ensuite, `docker compose ps`, `logs`, `exec`… suffisent.

Les déploiements suivants passent par le workflow GitHub (étape 2f).

### Étape 7 — Données initiales

**Recommandé : restaurer depuis un poste à jour** (≈ 2,5 Go, quelques minutes), avec les
mêmes chemins que la sauvegarde nocturne, ce qui teste au passage la restauration :

1. Sur le poste : `pg_dump -Fc` de la base, puis envoi vers le bucket de sauvegarde
   (`postgres/postgres.dump`, `lake/`, `models/`, `private/` seulement pour les documents
   de démonstration).
2. Sur l'instance : `aws s3 cp` / `aws s3 sync` vers `/opt/tendergraph/app/data`, puis
   restauration dans une **base vide**. `pg_restore --clean` échoue sur un schéma déjà
   migré (ordre des contraintes), d'où la procédure suivante, testée en répétition :

   ```bash
   docker compose stop api outbox-relay frontend caddy
   docker compose exec -T postgres sh -c 'dropdb -U "$POSTGRES_USER" --force --if-exists "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
   docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < /opt/tendergraph/postgres.dump
   bash infrastructure/deploy/deploy.sh
   ```

La base de dev ne contient aucun compte utilisateur. Pour se connecter au profil de
démonstration, déposer `DEMO_USER_PASSWORD` (étape 5), puis relancer
`ai.profiles.from_awards` dans le conteneur `api`. Sinon, créer un compte par la page
d'inscription.

Alternative pour montrer la chaîne complète : relancer dans le conteneur `refresh` les
équivalents de `collect-backfill`, `ted-backfill`, `spark-batch`, `db-migrate`,
`db-load`, `index`, `demo-profile`, `train` (long et gourmand en CPU, constat 6).

### Étape 8 — Recette

- [ ] `https://<domaine>` : cadenas valide, redirection HTTP → HTTPS.
- [ ] Connexion au profil de démonstration (cookie `Secure` accepté).
- [ ] `/api/v1/health` répond via le proxy du frontend.
- [ ] Recommandations, assistant de candidature (import DCE → matrice → export), page d'annotation.
- [ ] `systemctl start tendergraph-backup`, puis `aws s3 ls` du bucket : dump, lake, models, private.
- [ ] Alarme CloudWatch à l'état OK ; e-mail SNS confirmé ; journaux visibles dans CloudWatch.
- [ ] Sécurité : port 22 fermé, PostgreSQL et Kafka injoignables depuis Internet, bucket non public.
- [ ] Budget visible dans AWS Budgets ; coût du jour dans Cost Explorer.

### Étape 9 — Exploitation

- Allumer / éteindre :

  ```powershell
  aws ec2 start-instances --profile tendergraph --instance-ids <id>
  ```

  ```powershell
  aws ec2 stop-instances --profile tendergraph --instance-ids <id>
  ```

  Avec l'option A, l'enregistrement DNS se met à jour au démarrage.
- Éteinte, seuls le disque et S3 sont facturés (≈ 3 $/mois).
- Après la soutenance : `terraform destroy` dans `environments/dev` (après une dernière
  sauvegarde) ; le bootstrap reste (quelques centimes).

## 5. Palier 2 : vers l'architecture cible

Chaque évolution suit les règles du projet : module `infrastructure/terraform/modules/<service>/`,
variable `enable_<service> = false` par défaut, IAM ciblé (jamais `*`, sauf les actions AWS qui
n'acceptent pas de ressource, comme `ecr:GetAuthorizationToken`), prix dans
`pricing/eu-west-3.json` et `scripts/aws_cost.py`, ADR. Ordre conseillé :

### 5.1 ECR et images construites dans la CI (≈ 1 $/mois)

Les images sont construites sur les runners GitHub (gratuits pour un dépôt public),
poussées dans ECR, et l'instance ne fait plus que `docker compose pull`. Gain : déploiements
plus rapides, plus de crédit CPU consommé par les builds, images identiques à celles testées.
*Créer :* dépôts ECR avec règle de cycle de vie (garder les 3 dernières images) ; droits
`ecr:*Push*` pour le rôle GitHub, `ecr:BatchGetImage` pour l'instance.

### 5.2 Data Lake S3 natif (quelques centimes par mois) — prérequis du reste

- Code : gérer `s3://` dans `storage/lake.py`, `storage/private_files.py` (URL signées
  courtes, ADR-0006) et le magasin de modèles ; Spark en `s3a://` (`hadoop-aws`).
- *Créer :* bucket **datalake** (bronze/silver/gold) et bucket **applications** (privé,
  chiffré, clés préfixées par organisation), deux politiques IAM distinctes.
- Effet : l'instance devient remplaçable sans restauration du lake.

### 5.3 Amazon Bedrock (au token)

- Code : `BedrockLLMClient` (API Converse de `bedrock-runtime`) derrière `ai.interfaces.LLMClient`,
  plafond de tokens par job, journalisation de l'usage (ADR-0008).
- AWS : activer l'accès au modèle choisi dans la console Bedrock (vérifier la disponibilité en
  `eu-west-3` ou par profil d'inférence inter-régions européen, et l'accès en Free Plan) ;
  `bedrock:InvokeModel` limité aux ARN des modèles retenus.
- Usages : extraction des exigences, rédaction du mémoire technique, explication des recommandations.

### 5.4 Lambda collectrices + EventBridge Scheduler (≈ 0 $)

- Code : collecteurs BOAMP/TED/SIRENE empaquetés en Lambda, écriture directe en S3 bronze.
  Une Lambda hors VPC ne peut pas joindre le Kafka de l'instance (souvent éteinte) : la
  publication passe par S3 (lecture batch de bronze), pas par Kafka.
- *Créer :* fonctions Lambda, planifications EventBridge, rôle d'exécution limité au préfixe
  `bronze/`, journaux CloudWatch.

### 5.5 AWS Glue pour Spark (quelques $/mois)

- Job Glue bronze → silver, Data Catalog. Facturé à la minute (2 DPU minimum).
- Effet de bord intéressant : si Spark **et** Kafka quittent l'instance, la mémoire
  nécessaire baisse et une `t3.medium` peut suffire (≈ −11 $/mois en jours ouvrés, à mesurer).

### 5.6 À ne pas déployer dans le budget actuel

| Service | Pourquoi |
|---|---|
| Amazon MSK | ≥ 70 $/mois ; Kafka en conteneur ou suppression de Kafka une fois les Lambda en place |
| OpenSearch | Fait doublon avec pgvector + BM25 ; ≥ 30 $/mois |
| EKS | ≈ 73 $/mois pour le seul plan de contrôle |
| ECS Fargate + ALB | Load Balancer facturé en continu (≈ 20 $/mois) en plus des tâches |
| RDS 24/7 | ≈ 15 $/mois ; un arrêt manuel ne dure que 7 jours (redémarrage automatique) |
| Textract | Indisponible en Free Plan (ADR-0009) |
| NAT Gateway | ≈ 35 $/mois + données ; inutile avec le VPC par défaut |

Si l'équipe veut un jour ces services, la bascule en Paid Plan les rend disponibles :
vérifier dans la console ce que deviennent les crédits restants **avant** de basculer.

## 6. Récapitulatif

| # | Étape | Où | Crée sur AWS |
|---|---|---|---|
| 0 | Prérequis, profils CLI, plugin SSM | Postes | — |
| 1 | Bootstrap | Terraform | Bucket d'état, budget |
| 2 | Dockerfiles, Compose prod, Caddy, secrets, corrections Terraform, workflow | Dépôt (local) | — |
| 3 | Choix HTTPS (domaine) | Équipe | (Route 53 si option A) |
| 4 | Environnement `dev` | Terraform | S3, IAM, OIDC, EC2, SG, CloudWatch, SNS |
| 5 | Secrets | CLI | Paramètres SSM |
| 6 | Premier déploiement | Session Manager | — |
| 7 | Données initiales | S3 + instance | — |
| 8 | Recette | Navigateur, CLI | — |
| 9 | Exploitation, puis `destroy` | CLI | — |
| 2.x | ECR, S3 natif, Bedrock, Lambda, Glue | Un module + un ADR chacun | Selon décision |
