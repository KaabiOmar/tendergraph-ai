# Sources de données

Chaque point ci-dessous a été vérifié sur la documentation **et** sur une vraie
réponse de l'API. Date de vérification indiquée.

## BOAMP — vérifié le 17/11/2026

| Point | Constat |
|---|---|
| Endpoint | `https://boamp-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/boamp`, sans clé |
| Volume | 1 727 301 avis au total ; **122 678** sur les 12 derniers mois ; 93 à 714 avis par jour |
| Pagination `/records` | `offset + limit` limité à 10 000 (`InvalidRESTParameterError`) |
| Export | `/exports/jsonl?where=...` sans limite : **utilisé par le collecteur**, une requête par jour |
| Filtre de date | `dateparution=date'AAAA-MM-JJ'` |
| Quota | En-têtes `X-RateLimit-Limit: 2000000` par jour ; le collecteur se limite à 2 requêtes/s |
| Version de schéma | `source_schema = 3.2.5` pour 100 % des avis des 12 derniers mois |
| Champ `donnees` | Chaîne JSON ; racine variable : `FNSimple`, `EFORMS`, `MAPA`, `DIVERS` (13/11/2026 : 168 / 138 / 28 / 1) |
| Natures | `APPEL_OFFRE`, `ATTRIBUTION`, `RECTIFICATIF`, `PRE-INFORMATION`, `ANNULATION` |
| Rectificatifs | Un rectificatif est un **avis distinct** (`idweb` propre), relié par `annonce_lie` ; ce n'est pas une nouvelle version du même `idweb` |
| Titulaire | Champ `titulaire` (liste) renseigné dans les avis `ATTRIBUTION` |
| Données personnelles | Noms, e-mails et téléphones de contacts dans `donnees` (`nomContact`, `adresseMailContact`, `cac:Contact`...) : restent en `bronze/` |

Champs de premier niveau utilisés : `idweb`, `objet`, `nomacheteur`,
`dateparution`, `datelimitereponse`, `code_departement`, `type_marche`,
`descripteur_libelle`, `nature`, `famille`, `procedure_libelle`, `titulaire`,
`annonce_lie`, `url_avis`.

Chemins utilisés dans `donnees` (texte, CPV, montant) :

| Format | Description | CPV | Montant |
|---|---|---|---|
| FNSimple | `initial/natureMarche/intitule`, `.../description`, `lots/lot[]/description` | `.../codeCPV/objetPrincipal/classPrincipale` | `.../valeurEstimee/valeur` |
| MAPA | `initial/description/objet`, `initial/caracteristiques/principales` | rarement présent | rarement présent |
| eForms | `ProcurementProject/cbc:Name`, `cbc:Description` (+ lots) | `cac:MainCommodityClassification/cbc:ItemClassificationCode` | `cac:RequestedTenderTotal/cbc:EstimatedOverallContractAmount` |

Réutilisation : données publiques de la DILA (licence ouverte), attribution
« BOAMP — DILA ».

## TED — vérifié le 30/11/2026, collecté

| Point | Constat |
|---|---|
| Endpoint | `POST https://api.ted.europa.eu/v3/notices/search`, anonyme, sans clé |
| Requête | Recherche experte ; périmètre `(organisation-country-buyer=FRA OR place-of-performance=FRA) AND publication-date=AAAAMMJJ` |
| Volume | 6 889 avis du 01 au 30/11/2026 (≈ 330 par jour ouvré ; aucune publication le week-end) ; 4 277 appels d'offres |
| Pagination | `page` + `limit` (250) ; `totalNoticeCount` donne le total ; le collecteur s'arrête quand tout est lu |
| Débit | Le collecteur se limite à 1 requête/s ; 30 jours collectés en 48 s |
| Identifiant | `publication-number` (`807294-2026`) ; `notice-identifier` = UUID eForms, **identique** au `cbc:ID` des avis BOAMP au format eForms (vérifié : BOAMP 26-110512 = TED 796000-2026) |
| Recouvrement BOAMP | 79 % des appels d'offres TED du 03 au 25/11 ont leur double au BOAMP (même UUID, 2 710 sur 3 422) : ils sont rattachés à l'avis BOAMP (ADR-0018) ; 22 % n'existent que sur TED |
| Lieu d'exécution | NUTS (`FRF23`) et code postal par lot ; pas de code département |
| Procédures restreintes / négociées | Pas de date limite des offres : `deadline-receipt-request-*` (demandes de participation) |
| Données personnelles | Aucun champ de contact demandé (liste fermée dans `ingestion/ted/client.py`) |
| Anomalie BOAMP observée | Pour quelques avis publiés aux deux, le champ `objet` du BOAMP porte un autre titre que son propre contenu eForms (ex. 26-107986) ; le texte eForms, lui, correspond à TED |

Réutilisation : © Union européenne, https://ted.europa.eu (réutilisation autorisée
avec mention de la source).

## API Recherche d'entreprises (SIRENE)

7 requêtes/s maximum par IP (le client se limite à 5). Le code NAF n'est pas une
preuve de compétence. Utilisée pour :
- le préremplissage de l'identité à l'onboarding (champs appliqués seulement s'ils
  sont cochés, relus côté serveur) ;
- le contrôle du profil : statut administratif (entreprise cessée signalée) et
  écarts entre le profil et SIRENE, proposés sur la page Profil, jamais appliqués
  d'office ; relecture hebdomadaire par `make sirene-recheck`.

La liste des dirigeants (données personnelles), présente dans la réponse, n'est jamais extraite ni conservée.

## DECP — étape d'entraînement ultérieure

Jeu « Données essentielles de la commande publique consolidées » (data.gouv.fr,
`608c055b35eb4e6ee20eb325`), à utiliser pour l'entraînement et l'évaluation.
Le prototype de démonstration ne l'utilise pas encore.
