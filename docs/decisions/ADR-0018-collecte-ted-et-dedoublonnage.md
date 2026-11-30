# ADR-0018 — Collecte TED et dédoublonnage avec le BOAMP

- Statut : accepté (30/11/2026).
- Contexte : §5 et §6.1 : TED (Journal officiel de l'UE) complète le BOAMP pour les
  marchés européens. Mais un marché français au-dessus des seuils européens est
  publié aux deux : sans dédoublonnage, il serait recommandé deux fois.
- Décision :
  - **Même chaîne que le BOAMP** : `ingestion/ted` (client Search API v3 + collecteur)
    réutilise le collecteur générique `ingestion/common/collector.py` (bronze brut,
    `tender.published` / `tender.updated` sur `tenders.raw.ted`, état, rapports) ;
    Spark normalise les deux topics avec la même fonction de partition, aiguillée par
    la source ; `scripts/refresh.py` collecte les deux sources à chaque passage.
  - **Périmètre** : acheteur français ou lieu d'exécution en France, tous types
    d'avis (comme le BOAMP).
  - **Vocabulaire BOAMP** : le type eForms est traduit en nature BOAMP
    (`cn-standard` -> `APPEL_OFFRE`...) et la procédure en libellé BOAMP, pour que le
    matching, les filtres et l'entraînement traitent les deux sources pareil ; le
    type d'origine reste dans `payload_format`.
  - **Département appris, pas recopié** : TED ne donne que des codes NUTS et des
    codes postaux. Le code postal du lieu d'exécution donne le département (Corse et
    outre-mer compris) ; à défaut, la table NUTS 3 -> département
    (`streaming/normalization/data/nuts3_departments.json`) est **apprise** par
    `scripts/build_nuts_departments.py` sur les avis qui portent les deux
    (1 292 avis BOAMP eForms, 4 042 avis TED ; 102 codes, accord ≥ 85 %, aucun code
    ambigu). Rien n'est deviné : sans l'un ni l'autre, le département reste vide.
  - **Dédoublonnage exact par identifiant eForms** : le schéma canonique passe en
    1.1 avec `notice_identifier` (UUID `cbc:ID` côté BOAMP, `notice-identifier` côté
    TED). Au chargement, un avis TED dont l'UUID existe au BOAMP **avec la même
    nature** reçoit `duplicate_of_id` et sort du matching (un rectificatif eForms
    garde l'identifiant de l'avis initial : un appel d'offres TED ne doit jamais
    pointer vers lui) ; le lien est recalculé à chaque chargement, car l'avis
    BOAMP peut arriver après.
  - **Changement de schéma** : le job streaming refuse de démarrer sur un
    `silver/` d'un schéma antérieur (les versions déjà connues ne seraient jamais
    renormalisées) et demande `make spark-batch` ; il lit le Parquet avec
    `mergeSchema`.
- Mesure (30/11/2026, BOAMP et TED à jour) : 5 477 avis TED rattachés à un avis
  BOAMP de même nature (3 395 appels d'offres) ; 79 % des appels d'offres TED du 03
  au 25/11 ont leur double au BOAMP. Sur un premier chargement (3 093 paires),
  toutes les paires partageaient au moins un code CPV. Sur 278 paires aux titres différents, un
  échantillon de 30 relu à la main ne contient aucune fausse fusion : les écarts
  viennent de titres reformulés, ou d'un `objet` BOAMP qui ne correspond pas à son
  propre contenu eForms (le contenu, lui, correspond à TED).
- Conséquences :
  - L'avis BOAMP est gardé quand les deux existent (source nationale, descripteurs
    BOAMP utilisés par le matching) ; le lien TED reste en base.
  - Les avis BOAMP hors eForms (FNSimple, MAPA) n'ont pas d'UUID : sous les seuils
    européens, ils ne sont normalement pas publiés sur TED. Un doublon résiduel
    reste possible et n'est pas fusionné sur une simple ressemblance de texte.
  - TED n'a pas de descripteurs BOAMP : pour un avis TED, le signal « secteur »
    (`ai/matching/sector.py`) vaut 0 et **l'exclusion de secteurs du profil ne
    s'applique pas** (`ai/matching/constraints.py` la teste sur les descripteurs) ;
    les autres signaux (texte, CPV, géographie, montant) s'appliquent. Limite
    connue, à lever par une correspondance CPV -> secteur.
- Alternatives écartées : dédoublonner sur le titre ou l'acheteur (titres reformulés
  d'une source à l'autre, faux positifs) ; table NUTS écrite à la main (non
  vérifiable) ; ne garder que TED pour les marchés européens (perd les descripteurs
  et l'avis national).
