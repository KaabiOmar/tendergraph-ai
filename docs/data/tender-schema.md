# Schéma canonique d'un marché (`silver/tenders`)

Source de vérité : `streaming/normalization/canonical.py` (`CanonicalTender`, et
son équivalent Spark `SPARK_DDL`, vérifié par un test).

## Organisation

| Chemin | Contenu |
|---|---|
| `silver/tenders/versions/source={boamp,ted}/` | Une ligne par `(tender_uid, version_hash)` ; la première collecte fait foi |
| `silver/tenders/latest/` | Vue « dernière version » : une ligne par `tender_uid` + `version_number` |
| `silver/tenders/_rejected/` | Lignes non normalisables (erreur + brut), jamais perdues |

Produit par :
- `streaming.spark.batch_job` : reconstruction complète depuis `bronze/{boamp,ted}/` ;
- `streaming.spark.stream_job` : incrémental depuis `tenders.raw.{boamp,ted}`
  (Structured Streaming, `availableNow` ou toutes les 30 s), qui publie aussi les
  nouvelles versions sur `tenders.normalized`.

Les deux appellent les mêmes fonctions : `streaming.normalization.boamp.normalize_boamp`
et `streaming.normalization.ted.normalize_ted`, choisies selon la source.

Version du schéma : **1.2** (1.1 : `notice_identifier` ; 1.2 : `terms_json`). Un changement de schéma
impose une reconstruction complète (`make spark-batch`) avant de reprendre le flux.

## Champs

| Champ | Type | Origine BOAMP | Règle |
|---|---|---|---|
| `tender_uid` | str | `boamp:` + `idweb` | Stable |
| `version_hash` | sha256 | avis brut complet | = `TenderEvent.content_hash` |
| `collected_at` | timestamp UTC | rapport de collecte / événement | |
| `notice_type` | str | `nature` | `APPEL_OFFRE`, `ATTRIBUTION`, `RECTIFICATIF`... |
| `payload_format` | str | racine de `donnees` | `EFORMS`, `FNSimple`, `MAPA`, ... |
| `title` | str | `objet` | Obligatoire |
| `description` | str ? | textes de `donnees` (voir `docs/data/sources.md`) | Dédoublonnés, sans e-mail ni téléphone, 20 000 caractères max |
| `buyer_name` | str ? | `nomacheteur` | Organisme public |
| `published_on` | date | `dateparution` | Obligatoire |
| `deadline_at` | timestamp UTC ? | `datelimitereponse` | Sans fuseau : lu comme UTC |
| `departments` | list[str] | `code_departement` | |
| `cpv_codes` | list[str] | CPV de `donnees` | 8 chiffres, suffixe de contrôle retiré |
| `descriptors` | list[str] | `descripteur_libelle` | Descripteurs BOAMP |
| `contract_types` | list[str] | `type_marche` | `SERVICES`, `TRAVAUX`, `FOURNITURES` |
| `procedure` | str ? | `procedure_libelle` | |
| `estimated_amount_eur` | float ? | valeur estimée de `donnees` | Absent = `None`, jamais estimé |
| `linked_notices` | list[str] | `annonce_lie` | Lien rectificatif / attribution ↔ avis initial |
| `official_url` | str ? | `url_avis` | |

| `notice_identifier` | str ? | `cbc:ID` (`notice-id`) des avis eForms | UUID minuscule ; le même sur TED (`notice-identifier`) : sert au dédoublonnage |
| `terms_json` | str ? (JSON) | critères et conditions de `donnees` (BOAMP) ou des champs `award-criterion-*`… (TED) | `NoticeTerms` (ADR-0019) : critères d'attribution pondérés, sélection, pièces, durée, variantes, marché réservé, visite, garanties, lots ; `None` si l'avis n'en dit rien |

## Correspondance TED (`normalize_ted`)

| Champ | Origine TED | Règle |
|---|---|---|
| `tender_uid` | `ted:` + `publication-number` | Un rectificatif (`corr`) a son propre numéro |
| `notice_type` | `notice-type` | Traduit en nature BOAMP : `cn-*`, `pin-cfc-*`, `subco`, `qu-sy` -> `APPEL_OFFRE` ; `can-*` -> `ATTRIBUTION` ; `can-modif` -> `MODIFICATION` ; `veat` -> `EX_ANTE_VOLONTAIRE` ; `pin-*`, `pmc` -> `PRE-INFORMATION` ; `corr` -> `RECTIFICATIF` ; type inconnu gardé tel quel |
| `payload_format` | `notice-type` | Type eForms d'origine |
| `title` | `title-proc` (sinon premier `title-lot`) | Français, sinon anglais, sinon première langue |
| `description` | `description-proc`, `title-lot`, `description-lot` | Comme BOAMP : dédoublonné, nettoyé |
| `buyer_name` | `buyer-name` | Plusieurs acheteurs joints par « ; » |
| `deadline_at` | `deadline-receipt-tender-{date,time}-lot`, sinon `deadline-receipt-request-…` | Plus proche date des lots ; sans heure : minuit du jour (prudent) |
| `departments` | `place-of-performance-post-code-lot`, sinon NUTS 3 | Code postal pris seulement si tous les lieux sont en France ; NUTS 3 traduit par `data/nuts3_departments.json` (appris, voir ADR-0018) ; sinon vide |
| `cpv_codes` | `classification-cpv` | 8 chiffres |
| `contract_types` | `contract-nature` | `services`/`works`/`supplies` -> `SERVICES`/`TRAVAUX`/`FOURNITURES` |
| `procedure` | `procedure-type` | Libellés BOAMP (`open` -> « Procédure Ouverte »…) |
| `estimated_amount_eur` | `estimated-value-proc`, sinon somme de `estimated-value-lot` | En euros seulement, jamais converti |
| `descriptors`, `linked_notices` | — | Vides (pas d'équivalent TED) |
| `official_url` | — | `https://ted.europa.eu/fr/notice/-/detail/<numéro>` |

## Exclusions (RGPD)

Ne sont **jamais** recopiés : contacts (`nomContact`, `cac:Contact`...), e-mails,
téléphones, et les titulaires des avis d'attribution (une entreprise
individuelle porte le nom d'une personne). Le texte libre passe par
`ingestion.common.pii.scrub_text`.

## Couverture mesurée (9 698 avis réels, 19/10–17/11/2026, + 37 attributions ADIMEO)

| Format / nature | Avis | Avec description | Avec CPV |
|---|---|---|---|
| eForms / appel d'offres | 3 567 | 3 264 | 3 567 |
| FNSimple / appel d'offres | 2 576 | 2 234 | 2 478 |
| eForms / attribution | 1 945 | 1 786 | 1 945 |
| FNSimple / attribution | 514 | 421 | 484 |
| MAPA / appel d'offres | 476 | 374 | 0 |

Une description absente signifie le plus souvent que le texte de `donnees` est
identique au titre.

### TED (6 889 avis réels, 01–30/11/2026, acheteur ou lieu d'exécution en France)

| Champ | Tous avis | Appels d'offres (4 277) |
|---|---|---|
| Description | 90,9 % | 91,0 % |
| Date limite | — | 99,1 % |
| Département | 95,1 % | 94,7 % |
| CPV, type de marché, acheteur, identifiant eForms | 100 % | 100 % |
| Procédure | 98,7 % | 99,3 % |
| Montant estimé | 37,7 % | 38,5 % |

Aucun avis rejeté par la normalisation.
