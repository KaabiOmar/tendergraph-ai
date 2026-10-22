# A. Analyse de faisabilité

> Rédigée le 22/10/2026. Les informations sur les API et sur l'offre AWS ont été
> vérifiées à cette date ; elles devront être revérifiées au début du sprint
> qui les utilise.

## Verdict

Le projet est **faisable à trois en conservant toutes les exigences du Master**,
à condition d'accepter trois arbitrages :

1. **Les documents de consultation (DCE) ne sont pas collectés automatiquement
   au MVP.** Le RAG s'appuie sur le texte intégral des avis BOAMP/TED (déjà
   riche : objet, lots, critères, conditions) et sur les documents que
   l'utilisateur dépose lui-même.
2. **Le traitement lourd (Kafka, Spark, embeddings) tourne en local.** AWS sert
   au stockage (S3), à l'automatisation légère (Lambda, EventBridge), à la
   supervision et à l'hébergement ponctuel de la démonstration.
3. **La vérité terrain de l'évaluation vient des attributions réelles de
   marchés** (avis d'attribution, données essentielles de la commande publique),
   complétée par une annotation manuelle. Sans cela, il est impossible de
   mesurer le matching sur des données réelles.

## Ce qui a été vérifié

| Source | Accès | Constat |
|---|---|---|
| BOAMP | API Opendatasoft Explore v2.1, dataset `boamp`, sans clé | ~1,7 M d'avis depuis mars 2015, ~400 avis/jour ouvré, publication 2 fois/jour 7j/7. Pagination `/records` limitée à une fenêtre de 10 000 résultats → découpage par dates ou endpoint d'export pour l'historique. Le détail structuré de l'avis est exposé comme **chaîne JSON** dont la structure varie selon les versions de schéma. |
| TED | Search API v3 `POST /v3/notices/search`, anonyme | Langage de requête « expert », mode pagination (jusqu'à 15 000 avis par requête) ou mode itération par jeton pour tout récupérer. |
| Recherche d'entreprises | `GET /search`, ouvert, sans clé | 7 requêtes/s par IP. Entreprises non diffusibles exclues. Donne NAF, adresse, tranche d'effectif, dirigeants (à **ne pas** stocker). |
| AWS Free Plan | — | Expire au bout de **6 mois ou à épuisement des crédits** ; le compte est alors fermé. Certains services coûteux sont bloqués. Rejoindre AWS Organizations fait basculer le compte en offre payante. |

## Difficultés techniques

| # | Difficulté | Pourquoi c'est dur | Réponse proposée |
|---|---|---|---|
| D1 | Hétérogénéité des schémas BOAMP | Plusieurs versions de schéma, JSON imbriqué en chaîne, champs facultatifs | Parsing tolérant par version + validation de schéma + DLQ ; c'est ce qui justifie réellement l'étape Spark de normalisation |
| D2 | Harmonisation BOAMP ↔ TED et doublons | Les marchés au-dessus des seuils européens sont publiés sur les deux | Clé interne `source:id`, puis rapprochement (SIRET acheteur + date limite + similarité du titre), avec score de confiance — sujet de recherche du Sprint 3 |
| D3 | Versions d'avis (rectificatifs, prolongations) | Un même marché évolue après publication | Événements `tender.published` / `tender.updated`, hash de contenu, table versionnée en silver |
| D4 | Profils de compétences réels | Le code NAF ne dit presque rien des compétences | Combinaison : déclaratif validé par l'utilisateur + documents fournis + **historique d'attributions publiques** (preuve vérifiable) |
| D5 | Vérité terrain pour l'évaluation | Aucun jeu annoté n'existe | Protocole à split temporel sur les attributions réelles + annotation manuelle selon grille (voir 02-strategie-mvp.md) |
| D6 | Opportunités « adjacentes » | Un préfiltre par codes CPV élimine précisément ce qu'on veut trouver | Préfiltre large (famille de services) + rappel sémantique ; l'effet du préfiltre est lui-même une expérience mesurée |
| D7 | Coût des LLM | Extraction et explications RAG sur des milliers d'avis | Extraction par règles/NLP sur tout le corpus, LLM seulement sur le top-k recommandé et à la demande, avec cache. Budget LLM **hors crédits AWS** à décider |
| D8 | Embeddings sur CPU | Corpus potentiellement de centaines de milliers de textes | Modèle multilingue compact exécuté en local, calcul batch une fois par version d'avis, sur le périmètre filtré |
| D9 | Isolation multi-entreprises | Profils et pipeline commercial sont privés | `company_id` obligatoire sur toutes les tables privées, contrôle d'accès dans la couche service, tests d'autorisation dédiés |
| D10 | RGPD | Les avis contiennent des noms et e-mails de contacts ; SIRENE contient des dirigeants | Minimisation : ces champs restent en bronze (accès restreint, rétention courte) et ne passent jamais en silver/gold |

## Dépendances critiques

```text
Contrat d'événement Kafka ─┐
Schéma canonique marché ───┼─► Spark ETL ─► Postgres/pgvector ─► Matching ─► API ─► Frontend
Collecteurs réels ─────────┘                       ▲
Profils entreprises réels ─────────────────────────┘
Jeu d'évaluation (attributions réelles) ─► choix du modèle de matching
Bootstrap Terraform (state + budget) ─► tout déploiement AWS
```

Les trois contrats (événement Kafka, schéma canonique, API) sont la condition du
travail en parallèle : tant qu'ils ne sont pas figés en v1, les trois
développeurs se bloquent mutuellement.

## Risques

| Risque | Proba. | Impact | Mitigation |
|---|---|---|---|
| **Fermeture du compte Free Plan avant la soutenance** (6 mois après création) | Selon date de création | Critique | Connaître la date exacte ; tout est reproductible par Terraform + recollecte ; décision d'équipe sur un passage au Paid Plan avec budget, avant l'échéance |
| Dépassement des crédits | Faible si règles suivies | Élevé | Budget brut (hors crédits) avec alertes, pas de ressource permanente, `destroy` après chaque démo |
| Changement / indisponibilité d'une API publique | Moyenne | Moyen | Réponses réelles enregistrées pour les tests, collecteurs avec retry/backoff, bronze immuable rejouable |
| Évaluation non concluante (IA ≈ baseline) | Moyenne | Moyen | C'est un résultat valable s'il est mesuré honnêtement ; prévoir l'analyse des cas où l'IA aide (opportunités adjacentes) |
| Pas d'entreprise pilote réelle | Élevée | Moyen | Profils construits depuis des données publiques vérifiables (attributions) ; KPI commerciaux présentés comme non mesurables sans pilote |
| Charge machine locale (Kafka + Spark + Postgres + modèle) | Moyenne | Moyen | Services démarrés à la demande (profils compose), 16 Go RAM recommandés, Spark en `local[2]` |
| Surcharge de périmètre (20 livrables) | Élevée | Élevé | MVP strict ; partenariats, DCE et boucle de feedback apprenante hors MVP |

## Compatibilité avec ~100 $ de crédits

Ordres de grandeur **à confirmer avec AWS Pricing Calculator** (tarifs eu-west-3
légèrement supérieurs à us-east-1) :

| Poste | Estimation sur la durée du projet | Commentaire |
|---|---|---|
| S3 (state + Data Lake, quelques Go) | < 2 $ | Parquet compressé, cycle de vie sur bronze |
| Lambda + EventBridge Scheduler | ~0 $ | Volumes très inférieurs aux quotas toujours gratuits |
| CloudWatch Logs | < 3 $ | Rétention 7–14 jours |
| Glue Spark (démo ponctuelle, optionnel) | ~1–5 $ | Facturation au DPU-heure, min. 2 DPU : quelques exécutions courtes seulement |
| Hébergement démo (1 EC2 + docker compose, allumée uniquement en démo) | 5–20 $ | Une IPv4 publique coûte ~3,6 $/mois si elle reste allouée |
| **Réserve de sécurité** | ≥ 40 $ | Non consommée = marge |

**Services exclus** (coût mensuel incompatible) : Amazon MSK (~70 $/mois et
plus pour le plus petit cluster provisionné, bien davantage en serverless),
OpenSearch managé (~25–30 $/mois minimum), NAT Gateway (~33 $/mois + trafic),
Load Balancer permanent (~16 $/mois), Redshift, EMR permanent, RDS allumé en
continu (~12–15 $/mois) — RDS reste envisageable quelques jours pour la démo.
