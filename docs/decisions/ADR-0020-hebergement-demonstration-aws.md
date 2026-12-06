# ADR-0020 — Hébergement de démonstration sur AWS à coût borné

- Statut : proposé (01/12/2026) — **rien n'est créé** tant que l'équipe n'a pas
  validé un `terraform plan` et le chiffrage (`docs/architecture/04-cout-aws.md`).
- Contexte : le compte AWS dispose d'environ 100 $ de crédits (Free Plan, 6 mois).
  Le prototype tourne en local avec Docker Compose (PostgreSQL + pgvector, Kafka,
  API, frontend, Spark pour la normalisation). Son Data Lake et ses documents privés
  sont des dossiers locaux (`file://`) ; les collecteurs publient sur Kafka.
- Décision :
  - **Une seule instance EC2** (`t3.large`, Amazon Linux 2023) qui fait tourner la
    même pile Docker Compose qu'en local. Dimensionnement mesuré : pic de mémoire
    ≈ 4,5 Gio (Kafka ≈ 0,9, PostgreSQL ≈ 0,3, Spark ≈ 1 pendant une reconstruction,
    API, modèle e5, frontend), données ≈ 2,5 Go : `t3.medium` (4 Gio) est trop juste.
  - **Pas de NAT Gateway, de Load Balancer, de base managée, d'Elastic IP** : VPC par
    défaut, IPv4 publique attribuée au démarrage (facturée seulement quand l'instance
    tourne), ports 80/443 seulement, aucun SSH (Session Manager), disque chiffré,
    IMDSv2 imposé.
  - **S3 pour les sauvegardes**, pas encore comme stockage applicatif (les deux
    buckets d'ADR-0006 restent la cible, quand le code saura écrire dans S3) : bucket
    chiffré, privé, HTTPS seul, versionné, anciennes versions expirées à 14 jours ;
    synchronisation chaque soir (Data Lake, dump PostgreSQL, documents privés).
  - **Allumage maîtrisé** : par défaut à la main ; en option, EventBridge Scheduler
    l'allume de 8 h à 19 h les jours ouvrés en appelant directement l'API EC2 (pas
    de Lambda).
  - **Alerte et budget** : alarme sur le contrôle d'état (pas d'alerte instance
    éteinte), e-mail SNS, journaux 14 jours ; budget mensuel dans `bootstrap/`.
  - **Déploiement** : rôle GitHub Actions par OIDC (aucune clé dans GitHub), limité à
    `ssm:SendCommand` sur l'instance taguée du projet.
  - **Sécurité par défaut** : `enable_demo_instance = false` ; un `plan` sans décision
    ne crée que le bucket de sauvegarde (≈ 0,14 $/mois).
- Coût (prix publics relus, `scripts/aws_prices.py` puis `scripts/aws_cost.py`) :
  ≈ 7 $/mois à la demande (40 h), ≈ 27 $/mois en jours ouvrés, ≈ 76 $/mois en
  continu. Seul le mode à la demande tient sur 6 mois avec 100 $.
- Conséquences :
  - Une panne de l'instance arrête la démonstration ; restauration depuis S3
    (dump + Data Lake) sur une nouvelle instance.
  - Les Lambda collectrices de l'architecture cible attendent un Data Lake S3 natif
    et une publication sans Kafka : chantier séparé, non nécessaire à la démonstration.
- Alternatives écartées : MSK et RDS (plusieurs dizaines de $ par mois chacun),
  ECS/Fargate avec Load Balancer (Load Balancer facturé en continu), Lambda
  collectrices dès maintenant (réécriture du stockage avant tout bénéfice).

## Amendements

- 06/12/2026 : un compte Free Plan refuse `t3.large` (« not eligible for Free Tier »).
  Instance retenue : `m7i-flex.large` (2 vCPU, 8 Gio, x86_64), seul type éligible avec
  assez de mémoire ; 0,1117 $/h à Paris contre 0,0944 $/h (chiffrage régénéré). Pas de
  crédits CPU sur ce type (`cpu_credits` ne s'applique qu'aux instances `t*`).
- 06/12/2026 : Elastic IP pour le nom de domaine et le HTTPS (ADR-0021).
- 06/12/2026 : le plugin buildx est installé par cloud-init (requis par
  `docker compose build`, absent du paquet docker d'Amazon Linux 2023).
