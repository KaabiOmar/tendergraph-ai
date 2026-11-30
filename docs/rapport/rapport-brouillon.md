# TenderGraph AI — rapport de Master (brouillon)

> **Brouillon préparé à partir du dépôt, à relire, compléter et s'approprier par
> l'équipe.** Tous les chiffres renvoient à un rapport généré ou à une mesure
> datée ; aucun n'est écrit de mémoire. Les passages marqués **[À RÉDIGER PAR
> L'ÉQUIPE]** demandent un regard que le code ne donne pas (contexte métier sourcé,
> valeur commerciale, organisation, apports personnels). Les marques **[À SOURCER]**
> signalent une affirmation à appuyer sur une référence externe.

## Résumé

TenderGraph AI aide une PME à **trouver** les appels d'offres publics qui lui
correspondent (cas d'usage Discovery) puis à **préparer** sa candidature (cas
d'usage Bid Assistant). La plateforme collecte les avis réels du BOAMP et de TED,
les normalise avec Kafka et Spark, les classe pour chaque entreprise avec un modèle
entraîné à partir de zéro sur plus de 50 000 attributions réelles, explique chaque
recommandation en citant l'avis, apprend des retours de l'utilisateur en moins
d'une demi-seconde, puis prépare les pièces du dossier sans jamais inventer une
information, un prix ou une signature.

Résultats mesurés :
- classement : nDCG@10 de 0,236 contre 0,193 pour le moteur sans apprentissage,
  écart +0,044, IC 95 % [+0,019 ; +0,069] sur 250 entreprises jamais vues
  (`ai/evaluation/reports/ranker.md`) ;
- boucle de retour : 472 ms au 95e centile de bout en bout, sous 10 utilisateurs
  simultanés (`feedback_latency.md`) ; +0,027 de nDCG@10 après 20 retours
  (`feedback_effect.md`) ;
- 344 tests automatisés (unitaires, intégration sur base réelle, bout en bout).

## 1. Contexte et problème

**[À RÉDIGER PAR L'ÉQUIPE]** — le poids de la commande publique, la part des PME,
le coût d'une réponse, les difficultés de veille **[À SOURCER]** (sources
possibles : Observatoire économique de la commande publique, données DECP).

Ce que le projet tranche : une PME ne manque pas d'avis, elle manque de **tri**
(lesquels valent une réponse) et de **temps** (préparer un dossier conforme). Deux
écueils à éviter : recommander sur des mots-clés (bruit) et générer des dossiers
« plausibles » (risque de non-conformité ou d'affirmations fausses).

## 2. Objectifs et périmètre

| Cas d'usage | Ce que fait la plateforme | Ce qu'elle ne fait pas |
|---|---|---|
| Discovery | Collecte, normalise, classe et explique les avis BOAMP et TED pour un profil d'entreprise ; apprend des retours | Garantir l'éligibilité ; prédire la probabilité de gain |
| Bid Assistant | Importe le DCE, extrait les exigences, calcule la matrice de conformité, prépare les pièces en trois modes, contrôle, exporte | Signer, inventer un prix, recréer un formulaire officiel, déposer à la place de l'entreprise |

Parcours complet : `docs/functional/parcours-et-cas-usage.md`.

## 3. Données

| Source | Usage | Volume réel | Référence |
|---|---|---|---|
| BOAMP (DILA, Opendatasoft) | Avis du jour, attributions | ≈ 14 000 avis collectés (30 jours + mises à jour), 50 755 attributions sur 24 mois pour l'entraînement | `docs/data/sources.md`, ADR-0012 |
| TED (Search API v3) | Avis européens, périmètre France | 6 889 avis en novembre 2026 ; 79 % des appels d'offres déjà au BOAMP, rattachés par identifiant eForms | ADR-0018 |
| API Recherche d'entreprises (SIRENE) | Préremplissage et contrôle du profil, statut administratif | à la demande | `docs/data/sources.md` |
| DCE importés par l'utilisateur | Bid Assistant | privés, par organisation | ADR-0005, ADR-0006 |

Règles : seul le bronze garde l'avis brut ; aucune donnée personnelle (contacts,
titulaires personnes physiques) ne sort du bronze ; un champ absent reste « Non
renseigné », jamais deviné (`docs/data/tender-schema.md`).

## 4. Architecture

```mermaid
flowchart LR
  B[BOAMP] & T[TED] --> C[Collecteurs] --> BR[(bronze/ brut)]
  C --> K[[Kafka tenders.raw.*]] --> S[Spark Structured Streaming] --> SV[(silver/ Parquet)]
  SV --> L[Chargement] --> P[(PostgreSQL + pgvector)]
  P --> M[Matching hybride + modèle] --> API[FastAPI]
  API --> F[Next.js]
  F -- retour --> API -- outbox --> K2[[Kafka feedback.*]]
  API -- SSE --> F
```

- Une même fonction de normalisation sert au batch et au streaming (rejeu
  identique) ; le schéma canonique est versionné (1.2) et vérifié contre le DDL Spark.
- Dédoublonnage BOAMP / TED exact par identifiant eForms, contrôlé à la main sur un
  échantillon (ADR-0018).
- Isolation par organisation sur toutes les données privées ; authentification par
  cookie de session (ADR-0010).
- Décisions d'architecture : 20 ADR dans `docs/decisions/` (liste en annexe).

## 5. Discovery

### 5.1 Matching et modèle

Le moteur combine BM25, similarité dense (multilingual-e5-small), proximité des
codes CPV, géographie, montant et type de marché. Un modèle de classement
(`SGDClassifier`) est entraîné **à partir de zéro** sur les attributions réelles :
étiquette positive = l'entreprise a remporté le marché ; découpage par date (T1 =
01/01/2026, T2 = 01/05/2026) et par entreprise (test sur 250 entreprises jamais
vues, classées sur les 12 977 avis de la période).

| Méthode (test) | P@10 | R@10 | MRR | nDCG@10 |
|---|---|---|---|---|
| BM25 seul | 0,058 | 0,165 | 0,195 | 0,132 |
| Cosinus e5 | 0,069 | 0,195 | 0,220 | 0,157 |
| Fusion RRF (sans apprentissage) | 0,088 | 0,259 | 0,253 | 0,193 |
| **SGD retenu** | **0,098** | **0,311** | **0,310** | **0,236** |

Source : `ai/evaluation/reports/ranker.md` (MLflow, IC bootstrap). La régression
logistique fait légèrement mieux mais n'apprend pas de façon incrémentale ; SGD est
retenu pour personnaliser le modèle par organisation (ADR-0015).

Limite principale : l'étiquette « remporté » est prudente (un marché remporté par
un autre n'est pas forcément hors sujet). D'où l'évaluation humaine (§ 8).

### 5.2 Explicabilité

Chaque recommandation affiche un score décomposé, les passages de l'avis qui la
justifient (citations vérifiées), les compétences partagées, et désormais **ce que
dit l'avis** : critères d'attribution pondérés, pièces citées, durée, marché
réservé, visite obligatoire (ADR-0019). Sur le profil de démonstration, 49 des 100
premières recommandations affichent les critères de l'avis. Aucune pondération
n'est inventée : un jeu lu dans du texte n'est gardé que s'il totalise 100 %.

### 5.3 Boucle de retour

Un avis « pertinent / non pertinent » ou une note met à jour une copie du modèle
propre à l'organisation (`partial_fit`, pas d'apprentissage 0,005), recalcule le
classement et le pousse au navigateur (SSE), avec Kafka pour l'audit et le rejeu
(ADR-0016).

| Mesure | p50 | p95 | p99 |
|---|---|---|---|
| Retour envoyé → classement reçu (ms) | 302 | 472 | 553 |

Effet mesuré par un utilisateur simulé : nDCG@10 +0,027 [+0,002 ; +0,055] après 20
retours, sur les avis non jugés (`feedback_effect.md`).

## 6. Bid Assistant

1. Import du DCE (PDF, Word, Excel, ZIP contrôlé), extraction du texte avec page et
   section, classification des pièces.
2. Extraction des exigences par règles (pièces, plan imposé, contraintes,
   critères), chacune reliée à son extrait source ; validation humaine.
3. Matrice de conformité calculée à partir de la base documentaire de l'entreprise.
4. Production des pièces en trois modes, dans cet ordre : modèle imposé rempli tel
   quel (contrôles de fidélité), plan imposé suivi à la lettre, trame TenderGraph.
   Formulaires officiels jamais recréés ; signature, date et prix jamais remplis
   par l'outil ; ce qui manque reste « À COMPLÉTER » (ADR-0017).
5. Versions, contrôles avant dépôt (vérifié, non conforme, non vérifiable, à
   vérifier par vous), export ZIP « prêt au dépôt » refusé tant qu'un contrôle bloque.

Évaluation : les règles de non-invention sont couvertes par les tests ; la mesure
quantitative sur un corpus de DCE réels annotés (précision et rappel des exigences,
§ 16.2 du cahier des charges) **reste à faire** (`docs/technical/evaluation.md`).

## 7. Qualité, sécurité et données personnelles

- 344 tests ; CI GitHub Actions : lint et format Python, tests, frontend (types,
  lint, build), Terraform (fmt, validate), Docker Compose.
- Les étapes Bid Assistant, TED, conditions de l'avis et annotation ont reçu une
  relecture indépendante ; les défauts trouvés ont été corrigés avec un test
  (dédoublonnage, pondérations, fuites d'aveugle…).
- Secrets hors dépôt (détection automatique au commit), stockage privé chiffré,
  liens de téléchargement signés 15 minutes, isolation par organisation testée.
- RGPD : contacts et titulaires restent en bronze ; entreprises anonymisées dans
  l'annotation ; liste des dirigeants SIRENE jamais conservée.

## 8. Évaluation humaine

L'étiquette « marché remporté » est prudente : un avis remporté par un autre n'est
pas forcément hors sujet. Pour une mesure plus juste, une campagne de **523 avis**
(20 entreprises du test jamais vues à l'entraînement, 10 premiers avis de 4 méthodes,
sans doublon) a été notée de 0 à 3, à l'aveugle (ni méthode, ni issue réelle,
entreprise anonymisée).

Les notes ont été données par un **LLM juge** (Claude Opus 5.5), avec la grille et
les informations d'un annotateur humain. Ce ne sont pas des jugements humains : le
rapport les présente comme tels (`ai/evaluation/reports/annotation.md`).

| Méthode (LLM juge, 20 entreprises) | P@5 | P@10 | MRR | nDCG@10 |
|---|---|---|---|---|
| BM25 seul | 0,60 | 0,55 | 0,89 | 0,62 |
| Cosinus e5 | 0,79 | 0,75 | 0,88 | 0,78 |
| Fusion RRF (sans apprentissage) | 0,81 | 0,82 | 0,89 | 0,83 |
| **Modèle entraîné** | **0,89** | **0,87** | **0,97** | **0,87** |

Le classement des méthodes est le même qu'avec l'étiquette « remporté » (§ 5.1),
avec des précisions bien plus hautes : beaucoup d'avis non remportés sont pourtant
pertinents. Contrôle : 23 des 24 marchés réellement remportés présents dans la
campagne sont jugés pertinents par le LLM, qui ne le savait pas.

Limites : 20 entreprises seulement (pas d'intervalle de confiance calculé) ; un LLM
juge n'est pas un humain. **[OPTIONNEL]** : faire noter une partie des avis par
l'équipe dans l'application ; le rapport calcule alors l'accord humain / LLM.

## 9. Infrastructure et coûts

Infrastructure en Terraform, validée mais **non créée** : une instance de
démonstration avec la pile Docker Compose, sauvegardes chiffrées sur S3, pas de NAT,
de Load Balancer ni de base managée (ADR-0020). Chiffrage à partir des prix publics
AWS (`docs/architecture/04-cout-aws.md`) :

| Scénario | $/mois | Mois couverts par 100 $ |
|---|---|---|
| À la demande (40 h) | 7,30 | 13,7 |
| Jours ouvrés 8 h - 19 h | 27,08 | 3,7 |
| En continu | 75,89 | 1,3 |

## 10. Valeur commerciale

**[À RÉDIGER PAR L'ÉQUIPE]** — pistes à instruire et à sourcer :
- cible (PME du numérique, de l'ingénierie, du BTP de second œuvre…) et taille du
  marché **[À SOURCER]** ;
- proposition de valeur mesurable : temps de veille économisé, taux de réponses
  pertinentes, préparation du dossier ;
- différenciation : classement appris sur les marchés réellement remportés,
  explications sourcées, refus d'inventer (argument de confiance) ;
- modèle économique (abonnement par organisation, palier « préparation de
  dossiers ») et coûts d'infrastructure (§ 9) ;
- concurrents et positionnement **[À SOURCER]**.

## 11. Limites et perspectives

- Étiquette d'entraînement prudente et rapprochement des titulaires par nom.
- Démarrage à froid d'une entreprise sans marché remporté.
- Avis TED sans descripteurs BOAMP : le filtre de secteurs ne s'y applique pas
  encore (ADR-0018).
- Pas de LLM : rédaction par assemblage de données vérifiées ; un modèle local
  pourrait reformuler derrière la même interface (ADR-0008), sous les mêmes
  contrôles.
- Data Lake et documents encore locaux : le passage à S3 natif conditionne des
  collecteurs serverless (ADR-0020).
- Évaluations à mener : vérification humaine du LLM juge (§ 8), corpus de DCE
  réels (§ 6).

## 12. Organisation de l'équipe

**[À RÉDIGER PAR L'ÉQUIPE]** — répartition, méthode de travail, apports de chacun.

## Annexes

### Décisions d'architecture

| ADR | Décision |
|---|---|
| 0001 | Kafka et Spark exécutés en local au MVP |
| 0002 | PostgreSQL + pgvector pour le transactionnel et le vectoriel |
| 0003 | State Terraform dans S3 avec verrouillage natif |
| 0004 | Monorepo Python géré par uv |
| 0005 | Documents de consultation importés par l'utilisateur |
| 0006 | Deux buckets S3 : Data Lake et documents privés |
| 0007 | File de jobs dans PostgreSQL |
| 0008 | Client LLM indépendant du fournisseur |
| 0009 | OCR local plutôt qu'Amazon Textract |
| 0010 | Authentification gérée par l'API |
| 0011 | Contrats en Pydantic, schémas générés |
| 0012 | Collecte BOAMP par export journalier |
| 0013 | Matching hybride sans entraînement (prototype) |
| 0014 | Profil de démonstration déduit de marchés remportés |
| 0015 | Modèle de classement entraîné à partir de zéro |
| 0016 | Boucle de retour personnalisée, quasi instantanée |
| 0017 | Production des pièces en trois modes, sans rien inventer |
| 0018 | Collecte TED et dédoublonnage avec le BOAMP |
| 0019 | Conditions et critères lus dans l'avis |
| 0020 | Hébergement de démonstration sur AWS à coût borné |

### Reproduire les chiffres

```bash
make test && make test-integration && make test-e2e
uv run --env-file .env --group ml python -m ai.evaluation.ranker_report
uv run python -m scripts.aws_cost
make annotation-report CAMPAIGN=<id>
```
