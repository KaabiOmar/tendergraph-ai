# ADR-0017 — Production des pièces en trois modes, sans rien inventer

- Statut : accepté (30/11/2026).
- Contexte : §9.12, §9.16 et §12.4 : préparer les pièces d'une candidature
  (mémoire technique, formulaires DC1/DC2/DC4, acte d'engagement, bordereaux de
  prix) en respectant ce que l'acheteur impose, montrer d'où vient chaque
  information, garder l'historique, contrôler avant l'export et ne jamais
  promettre la conformité. Aucun LLM n'est branché à ce stade (ADR-0008 : interface
  prévue, modèle local non installé).
- Décision :
  - **Mode choisi pièce par pièce, dans un ordre fixe** (`bid_assistant/templates/resolver.py`) :
    1. *modèle imposé* : un fichier du DCE (ou un formulaire officiel importé)
       est rempli tel quel ; `.doc` converti en `.docx` par LibreOffice, l'original
       conservé ;
    2. *plan imposé* : les parties exigées par le règlement sont reprises à
       l'identique, numérotation comprise ;
    3. *trame TenderGraph* (versionnée, `memoire-…@1.0`) : seulement pour le mémoire
       technique et seulement si rien n'est imposé ; proposée selon le type de
       marché, l'utilisateur choisit.
  - **Bloqué plutôt que recréé** : DC1, DC2, DC4, acte d'engagement, BPU, DPGF,
    DQE ne sont jamais recréés (un faux formulaire officiel tromperait l'acheteur
    et l'utilisateur) ; un modèle PDF non modifiable ou un modèle annoncé comme
    obligatoire mais absent bloque aussi la pièce, avec la raison affichée.
  - **Rédaction par assemblage de données vérifiées** (`assemblage-v1`) : profil,
    prestations, références, certifications, avis. Chaque section cite ses
    sources ; ce qui manque devient « [À COMPLÉTER : …] » surligné. Une section
    sans source n'est qu'un champ à compléter (règle du schéma de sortie).
  - **Formulaires Word** : zones détectées (cellule voisine d'un libellé, pointillés,
    paragraphe suivant, contrôles de contenu, `{{…}}`/`[…]`/`«…»`), associées par
    synonymes à une donnée du profil ; **signature, date, lieu et cachet ne sont
    jamais remplis** (statut `never`) ; un prix est laissé vide et compte comme
    restant jusqu'à ce que l'entreprise le saisisse ; une zone non reconnue aussi
    (« Sans objet » si elle ne s'applique pas). Les « … » du texte ne sont pas des
    zones (citations juridiques). Une zone n'est « remplie » que si l'écriture a
    réellement eu lieu ; un modèle sans zone reconnue échoue au contrôle de fidélité. Contrôle de fidélité après
    remplissage : structure, styles, texte hors zones inchangé, écritures
    limitées aux zones.
  - **Bordereaux Excel** : seules les cellules de prix vides des lignes sont
    proposées, seules les valeurs saisies par l'entreprise y sont écrites ; une
    cellule non vide (valeur ou formule de l'acheteur) est refusée. Formules,
    feuilles, fusions, validations, protections et formats vérifiés identiques ;
    le recalcul des totaux reste « à vérifier par vous » (openpyxl ne calcule pas).
  - **Versions** : chaque génération ou correction écrit une version (la validation, elle, est horodatée avec son auteur)
    (octets dans le stockage privé, SHA-256, origine, note). Régénérer conserve les
    sections corrigées à la main, sauf demande explicite.
  - **Contrôles** à quatre issues — `passed`, `failed`, `not_verifiable`,
    `needs_human` — avec `blocking` : présence des pièces (validées), champs
    restants, fidélité, limite de pages mesurée sur le PDF (LibreOffice), formats,
    signatures, prix, avis modifié depuis l'analyse. Une pièce n'est validable
    qu'une fois sans « À COMPLÉTER ».
  - **Exports ZIP** : *prêt au dépôt* (pièces à déposer seulement, + PDF des
    pièces Word) refusé tant qu'un contrôle bloque ; *brouillon* toujours possible
    et nommé comme tel (`BROUILLON_…`, fichier LISEZMOI) ; *interne* (DCE, matrice,
    contrôles, versions, sources). Lien signé HMAC valable 15 minutes, limité à
    l'organisation. Le dépôt sur la plateforme de l'acheteur reste fait par
    l'utilisateur.
- Conséquences :
  - Les sorties sont sobres : le texte vient des faits saisis, pas d'une
    rédaction libre. Un LLM local pourra reformuler plus tard derrière la même
    interface, avec les mêmes sources et les mêmes contrôles.
  - Le dossier « prêt au dépôt » est refusé si une pièce exigée n'est pas validée
    ou si une conversion PDF échoue ; une limite de pages obligatoire non mesurée
    bloque aussi. Un nouveau fichier imposé (avis rectificatif) efface les saisies
    faites sur l'ancien plutôt que de les reporter à l'aveugle.
  - Fidélité des tableurs mesurée via openpyxl : ce qu'il ne lit pas (formes,
    macros d'un `.xlsm`, liens externes) n'est pas vérifié, d'où le contrôle
    visuel « à vérifier par vous ».
  - LibreOffice devient une dépendance du serveur (conversion `.doc`, PDF, nombre
    de pages) ; sans lui, la limite de pages est « non vérifiable », jamais
    supposée respectée.
  - Les formulaires officiels réels (DC1 2019, DC2 2023, DC4 2023) servent de jeux de
    test (`tests/fixtures/recorded/forms/`, téléchargés à la main le 01/12/2026). Ils
    ont imposé trois règles absentes des formulaires synthétiques : les mots
    génériques (« acheteur », « adresse », « lieu ») ne suffisent pas à reconnaître
    une donnée (« Adresse internet » = lien vers les justificatifs) ; le chiffre
    d'affaires est saisi par l'entreprise comme un prix ; les rubriques d'une autre
    entreprise (sous-traitant d'un DC4, mandataire d'un DC1) ne reçoivent jamais le
    profil. Les rubriques « A - Identification de l'acheteur » et « B - Objet de la
    consultation » sont reconnues à leur titre. Fidélité vérifiée sur les trois.
- Alternatives écartées : recréer les formulaires officiels depuis un gabarit
  maison (risque de version périmée et de faux document) ; générer avec un LLM
  distant (données privées hors de l'infrastructure, ADR-0008) ; convertir en PDF
  côté navigateur (pas de mesure fiable du nombre de pages).
