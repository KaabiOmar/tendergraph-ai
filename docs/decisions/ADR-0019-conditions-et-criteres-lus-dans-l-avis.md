# ADR-0019 — Conditions et critères lus dans l'avis

- Statut : accepté (01/12/2026).
- Contexte : §5.4 et §7 : avant de candidater, une PME veut savoir comment les
  offres seront jugées et quelles pièces fournir. Le prototype affichait pour tout
  avis « critères d'éligibilité : non extraits, consulter le règlement ». Or les
  avis BOAMP et TED portent déjà une partie de ces informations, souvent
  structurées. Le règlement de consultation (DCE) n'est analysé qu'à la demande,
  dans le Bid Assistant (ADR-0017).
- Décision :
  - **Extraction par règles, sans LLM** (`ai/extraction/notice_terms.py`,
    `notice-terms-v1`), appelée par la normalisation (batch et streaming) ; le
    résultat (`NoticeTerms`) entre dans le schéma canonique 1.2 (`terms_json`) puis
    dans `tenders.terms` (JSONB).
  - **Ce qui est lu** : critères d'attribution (libellé, type prix / qualité / coût,
    pondération en % ou en points), critères de sélection (aptitude, capacité
    économique, capacité technique), pièces citées, durée, variantes, marché réservé,
    visite obligatoire, garanties, nombre de lots.
    - eForms (BOAMP et TED) : champs structurés (`AwardingCriterion`,
      `SelectionCriteria`, `PlannedPeriod`, `VariantConstraintCode`…) ; TED via les
      champs de la Search API (`award-criterion-*-lot`…), qui mettent les lots bout à
      bout : un lot se termine quand ses pondérations atteignent 100.
    - FNSimple et MAPA : champs dédiés (`criteresAttrib`, `capacite*`,
      `criterePondere`, `justifications`…).
  - **Rien d'inventé** :
    - champ structuré d'abord ; le texte libre n'est lu que si aucun critère
      structuré ne porte de pondération (jamais les deux : pas de doublons) ;
    - libellé structuré : nom court (`cbc:Name`) avant la description, numérotation
      de tête retirée ; un libellé sans mot (« 60 », « 47/60 ») ou identique pour
      tous les critères (« voir le règlement ») est remplacé par le type du critère
      (Prix, Qualité, Coût), dont la pondération est fiable ;
    - pondérations lues dans du texte : gardées seulement si le jeu est cohérent
      (tout en %, total 100 à 0,5 près, libellés distincts qui ne commencent pas par
      un fragment de phrase comme « du… », « soit… », « )… ») ; sinon le texte de
      l'avis est montré tel quel ;
    - TED : un lot se termine quand son total atteint 100 ou quand la liste
      recommence (retour du premier critère) ; un lot en % qui ne fait pas 100, ou
      coupé à un seul critère alors que l'avis en compte plusieurs, n'est pas montré.
    Un élément absent reste `None`. Une structure inattendue donne des termes vides,
    jamais le rejet de l'avis. Les pièces sont
    reconnues avec le vocabulaire du Bid Assistant (`PIECES`), pour parler des mêmes
    pièces de la recommandation au dossier.
  - **Affichage** : carte « Ce que dit l'avis » sur la page d'une opportunité ;
    dans « Points à vérifier », ce qui vient de l'avis est marqué « Extrait de
    l'avis », ce qui manque reste « À vérifier ». Le rappel « le règlement de
    consultation fait foi » est toujours affiché.
- Mesure (01/12/2026, 10 259 appels d'offres dédoublonnés, ouverts ou non) :
  - BOAMP (9 378) : critères 34 %, texte des critères seul 24 %, pièces citées
    23 %, durée 78 % ; TED seul (882) : critères 28 %, pièces 19 %, durée 78 %.
  - Relu sur tous les avis du bronze (13 847 BOAMP, 6 889 TED) après une revue
    indépendante : aucune exception ; plus de critère en double ; jeux en % de total
    différent de 100 : 2 avis eForms sur 5 165 (pondérations structurées saisies
    ainsi par l'acheteur), 0 côté TED.
  - Profil de démonstration : 49 des 100 premières recommandations affichent les
    critères d'attribution de l'avis (aucune auparavant).
- Conséquences :
  - Les conditions ne servent pas encore au classement : elles éclairent la
    décision, elles ne filtrent pas (un marché réservé ou une visite obligatoire est
    signalé, pas exclu).
  - Ajouter un champ au schéma canonique impose une reconstruction de `silver/`
    (`make spark-batch`) ; le chargeur recopie alors les champs ajoutés sur les avis
    inchangés sans invalider leurs embeddings.
- Alternatives écartées : LLM pour lire les avis (coût, latence, risque
  d'invention ; l'interface reste prévue, ADR-0008) ; afficher toute pondération
  trouvée dans le texte (un total à 85 % ou 170 % induirait en erreur).
