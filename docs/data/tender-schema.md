# Schéma canonique d'un marché (`silver/tenders`)

Source de vérité : `streaming/normalization/canonical.py` (`CanonicalTender`, et
son équivalent Spark `SPARK_DDL`, vérifié par un test).

## Organisation

| Chemin | Contenu |
|---|---|
| `silver/tenders/versions/source=boamp/` | Une ligne par `(tender_uid, version_hash)` ; la première collecte fait foi |
| `silver/tenders/latest/` | Vue « dernière version » : une ligne par `tender_uid` + `version_number` |
| `silver/tenders/_rejected/` | Lignes non normalisables (erreur + brut), jamais perdues |

Produit par :
- `streaming.spark.batch_job` : reconstruction complète depuis `bronze/boamp/` ;
- `streaming.spark.stream_job` : incrémental depuis `tenders.raw.boamp`
  (Structured Streaming, `availableNow` ou toutes les 30 s), qui publie aussi les
  nouvelles versions sur `tenders.normalized`.

Les deux appellent `streaming.normalization.boamp.normalize_boamp`.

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
