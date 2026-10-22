# C. Stratégie MVP

## Le plus petit produit démontrable

> Une PME réelle renseigne son SIREN et ses compétences ; TenderGraph lui
> présente les marchés BOAMP des derniers mois classés par pertinence, avec pour
> chacun une explication citant l'avis officiel ; on démontre, chiffres à
> l'appui, que le moteur retrouve des marchés pertinents que la recherche par
> mots-clés manque.

Tout ce qui ne sert pas cette phrase est hors MVP.

## Indispensable vs avancé

| Domaine | MVP (indispensable) | Avancé (après MVP) |
|---|---|---|
| Sources | BOAMP historique (12 mois) + incrémental ; TED limité aux acheteurs français | TED Europe entière, multilingue complet |
| Documents | Texte intégral des avis ; dépôt manuel de PDF par l'utilisateur | Collecte automatique des DCE |
| Kafka | 5 topics, enveloppe v1, idempotence, DLQ, rejeu | Schema Registry, compaction, métriques avancées |
| Spark | Batch historique + streaming incrémental, dédoublonnage intra-source | Dédoublonnage BOAMP↔TED probabiliste, Glue |
| IA | Extraction règles+NLP, BM25, embeddings, hybride, rerank, explications sourcées | Extraction LLM complète, apprentissage depuis le feedback, partenariats |
| Évaluation | Baseline vs 4 variantes, P@k, R@10, MRR, nDCG, MLflow | Évaluation des explications par annotateurs multiples |
| Frontend | Opportunités, Analyse IA, Profil entreprise, Pipeline (statuts + notes) | Dashboard riche, notifications |
| Cloud | S3 + budget + Lambda collecteur + OIDC + démo EC2 à la demande | Déploiement continu complet, Glue planifié |

## Premières données réelles à collecter (Sprint 1)

1. **BOAMP — 12 derniers mois** d'avis, puis l'incrémental quotidien.
   Périmètre initial large (services), le filtrage métier se fait en aval et
   son effet est mesuré.
2. **TED — avis avec acheteur français** sur la même période (permet d'étudier
   les doublons BOAMP↔TED).
3. **Avis d'attribution** (BOAMP/TED) et **données essentielles de la commande
   publique** (DECP, data.gouv.fr — format à vérifier au Sprint 1) : ils
   indiquent **quelle entreprise (SIRET) a remporté quel marché**.
4. **Recherche d'entreprises** pour les SIREN des profils évalués.

## Protocole d'évaluation sur données réelles

1. Sélectionner des entreprises du numérique ayant remporté plusieurs marchés
   publics (SIRET présents dans les attributions).
2. Construire leur profil **uniquement** à partir d'informations antérieures à
   une date T : attributions avant T, activité déclarée, description publique
   vérifiable (sources conservées).
3. Requête : avis publiés après T. Pertinents « certains » : les marchés que
   l'entreprise a effectivement remportés ou pour lesquels elle a été retenue.
4. Compléter par une **annotation manuelle** du top-20 de chaque méthode
   (grille : 0 hors sujet / 1 adjacent / 2 pertinent / 3 cœur de métier), deux
   annotateurs, accord inter-annotateurs mesuré.
5. Comparer : mots-clés, BM25, embeddings, embeddings+rerank, hybride+contraintes.

Limite assumée : un marché gagné prouve la pertinence, mais un marché non gagné
n'est pas forcément non pertinent ; le rappel mesuré sur les attributions est
donc une borne prudente. Ce protocole n'utilise aucune donnée synthétique.

## Ce qui ne pourra pas être affirmé sans pilote

Contrats remportés grâce à l'outil, ROI, chiffre d'affaires généré. Le rapport
présentera ces KPI comme « mesurables en phase pilote », avec le protocole.
