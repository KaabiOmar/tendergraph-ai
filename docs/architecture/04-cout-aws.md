# Coût AWS de la démonstration (eu-west-3, Paris)

> Généré par `python -m scripts.aws_cost` à partir des prix publics AWS relus le 2026-11-30 (`infrastructure/terraform/pricing/eu-west-3.json`, SKU et date d'effet de chaque ligne). Ne pas éditer à la main. **Rien n'est créé sur AWS** sans accord explicite de l'équipe sur un `terraform plan`.

Architecture : ADR-0020 (une instance de démonstration, allumée aux heures de travail, sauvegardes chiffrées sur S3, pas de NAT Gateway, de Load Balancer ni de base managée).

## Démonstration allumée de 8 h à 19 h les jours ouvrés (≈ 239 h/mois)

| Poste | Volume | $/mois |
|---|---|---|
| S3 sauvegardes (Standard) | 6 Go-mois | 0.14 |
| EC2 t3.large (Linux, à la demande) | 239 h | 22.56 |
| IPv4 publique (seulement instance allumée) | 239 h | 1.20 |
| Disque EBS gp3 chiffré (même éteinte) | 30 Go-mois | 2.78 |
| CloudWatch : journaux ingérés | 0.5 Go | 0.30 |
| CloudWatch : alarme | 1 | 0.10 |
| EventBridge Scheduler | 44 appels | 0.00 |
| **Total** | | **27.08** |

Sur 6 mois : ≈ 163 $, pour un crédit d'environ 100 $ : le crédit couvre 3.7 mois. **Ce scénario dépasse le crédit** ; voir le scénario à la demande.

## Récapitulatif

| Scénario | $/mois | Mois couverts par 100 $ |
|---|---|---|
| Instance non créée (sauvegardes seules) | 0.14 | 694.4 mois |
| À la demande, ≈ 40 h/mois (tests, soutenances) | 7.30 | 13.7 mois |
| Jours ouvrés 8 h - 19 h (≈ 239 h/mois) | 27.08 | 3.7 mois |
| En continu (730 h/mois) | 75.89 | 1.3 mois |

Recommandation : créer l'instance sans le module `scheduler` (allumage à la main) tant que la démonstration n'a pas d'utilisateurs réguliers.

## Comparaisons

Allumée en continu (730 h/mois) :

| Poste | Volume | $/mois |
|---|---|---|
| S3 sauvegardes (Standard) | 6 Go-mois | 0.14 |
| EC2 t3.large (Linux, à la demande) | 730 h | 68.91 |
| IPv4 publique (seulement instance allumée) | 730 h | 3.65 |
| Disque EBS gp3 chiffré (même éteinte) | 30 Go-mois | 2.78 |
| CloudWatch : journaux ingérés | 0.5 Go | 0.30 |
| CloudWatch : alarme | 1 | 0.10 |
| EventBridge Scheduler | 44 appels | 0.00 |
| **Total** | | **75.89** |

Instance non créée (`enable_demo_instance = false`) : sauvegardes seules.

| Poste | Volume | $/mois |
|---|---|---|
| S3 sauvegardes (Standard) | 6 Go-mois | 0.14 |
| **Total** | | **0.14** |

Selon la taille d'instance ($/mois, tout compris) :

| Instance | 8 h - 19 h jours ouvrés | En continu | Mémoire |
|---|---|---|---|
| t3.medium | 15.80 | 41.43 | 4 Gio : insuffisant (pic mesuré ≈ 4,5 Gio) |
| t3.large | 27.08 | 75.89 | 8 Gio : retenu |
| t3.xlarge | 49.65 | 144.80 | 16 Gio |

## Hypothèses et limites

- Mois de 730 h ; 21.75 jours ouvrés en moyenne ; démonstration de 8 h à 19 h.
- Disque 30 Go : données mesurées le 01/12/2026 (Data Lake 1,8 Go, PostgreSQL 0,5 Go, jeu d'entraînement 0,1 Go) et images Docker.
- Mémoire mesurée : Kafka ≈ 0,9 Gio, PostgreSQL ≈ 0,3 Gio, Spark ≈ 1 Gio pendant une reconstruction, plus l'API, le modèle e5 et le frontend : pic ≈ 4,5 Gio.
- Sauvegardes : 3 Go par copie, 2 copies en moyenne (anciennes versions expirées à 14 jours).
- Journaux : 0.5 Go/mois envoyés à CloudWatch (hypothèse, à mesurer).
- Non chiffrés : transfert sortant vers Internet (quelques Go pour une démonstration ; prix non relu), e-mails SNS (absents du fichier de prix régional), taxes, un éventuel nom de domaine. Les offres gratuites (Free Tier) ne sont pas déduites : le chiffrage est un majorant.
- Aucun LLM sur AWS : le prototype n'en utilise pas (ADR-0008) ; Bedrock serait un poste à chiffrer à part.
- Budget mensuel et alertes e-mail : créés par `infrastructure/terraform/bootstrap`.
