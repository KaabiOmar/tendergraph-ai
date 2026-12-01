# Tester « Préparer une candidature » (guide pas à pas)

Dossier de test : `docs/demo/dce-exemple/DCE_exemple.zip` (copie sur le Bureau :
`DCE_exemple_TenderGraph.zip`). Tout y est **fictif** : un marché de refonte du site
internet de la « Ville de Démo-sur-Loire ». Il contient :

| Fichier | Rôle dans un vrai marché | Ce qu'il permet de tester |
|---|---|---|
| `RC_Reglement_de_consultation.docx` | Règles de la consultation : pièces à fournir, plan du mémoire, critères | Extraction des exigences |
| `CCTP.docx` | Cahier des charges technique : ce qu'il faut réaliser | Classement des documents |
| `BPU.xlsx` | Bordereau de prix à remplir par l'entreprise | Saisie des prix, formules gardées |
| `DC1_lettre_de_candidature.doc` | Formulaire officiel de candidature | Remplissage d'un formulaire imposé |

Régénérer le dossier : `uv run python -m scripts.build_demo_dce`.

## Avant de commencer

1. Se connecter (compte de démonstration ou nouveau compte avec onboarding terminé).
2. Ouvrir **Opportunités**, choisir un avis, cliquer **« Préparer une candidature »**.
   Le dossier est rattaché à cet avis : l'acheteur et l'objet préremplis dans le DC1
   viennent de **cet avis**, pas du dossier fictif (dans la réalité, ce sont les mêmes).

## 1. Documents de la consultation

Importer le ZIP (ou les fichiers un par un). Pour chaque fichier :

| Champ | Signification |
|---|---|
| Nom, format, taille | Le fichier tel qu'importé ; l'original est gardé à l'identique |
| **Type** (liste) | Ce que l'outil pense que c'est (RC, CCTP, BPU, modèle de réponse…). À corriger s'il se trompe : le type décide de ce qui est lu comme règle et de ce qui est un modèle à remplir |
| Confiance | Certitude de ce classement |
| « Non exploitable » | Fichier illisible (PDF scanné sans OCR, protégé…) : il est gardé mais pas analysé |
| Supprimer | Retire le fichier du dossier |

Attendu : RC, CCTP, BPU et « Modèle de réponse / formulaire » pour le DC1.

## 2. Analyse des exigences

Bouton **« Analyser les documents »** : l'outil lit les règles (pas les formulaires à
remplir) et liste ce qu'elles exigent, chacun avec l'**extrait exact** du document et
sa page.

| Rubrique | Contenu | Attendu sur le dossier de test |
|---|---|---|
| Pièces demandées | Documents à fournir | DC1, DC2, Kbis, assurance, références, BPU, mémoire |
| Plan imposé | Parties du mémoire, dans l'ordre | 4 parties |
| Contraintes de présentation | Pages, format, dépôt | 20 pages, PDF, profil d'acheteur |
| Critères de jugement | Comment l'acheteur note | Valeur technique 60 %, Prix 40 % |

Actions sur chaque exigence :
- **Valider** : vous confirmez qu'elle est juste (une nouvelle analyse la garde) ;
- **Corriger** : modifier le texte ;
- **Rendre obligatoire / facultative** ;
- **Écarter** : fausse exigence (récupérable en bas de page) ;
- **Ajouter une exigence** : en saisir une que l'outil n'a pas trouvée.

Badges : *Obligatoire / Facultatif*, *Validée*, *Saisie* (ajoutée à la main), et le
niveau de confiance.

## 3. Matrice de conformité

Une ligne par exigence, avec un **statut** calculé à partir de la base documentaire de
l'entreprise (Profil) :

| Statut | Signification |
|---|---|
| Information disponible | Le document existe dans la base (ex. Kbis valide) |
| Document manquant | Pièce à fournir absente de la base |
| À compléter | Pièce à préparer dans le dossier (mémoire, formulaires, prix) |
| Préparée | Pièce produite et validée |
| À vérifier | Contrainte à contrôler (pages, format) |
| Identifiée | Information utile (critère de jugement) |

Sur une ligne « Document manquant », le lien **« Ajouter dans mes documents »** ouvre
l'étape Documents du profil : choisir le type (Kbis, attestation d'assurance…), la date
de validité, le fichier, puis « Téléverser ». En revenant sur le dossier, la ligne passe à
« Information disponible » (la matrice est recalculée à chaque affichage).

Le chiffre « bloquantes » compte les exigences obligatoires non couvertes.
Bouton **« Exporter (Excel) »** pour la matrice.

## 4. Pièces à produire

Pour chaque pièce, l'outil choisit un **mode**, dans cet ordre :

| Mode | Quand | Exemple du dossier de test |
|---|---|---|
| **Modèle imposé** | Un fichier à remplir est fourni | DC1, BPU : remplis tels quels |
| **Plan imposé** | Le règlement fixe les parties | Mémoire : les 4 parties dans l'ordre |
| **Trame TenderGraph** | Rien n'est imposé | Mémoire si le RC ne dit rien (choix de la trame) |
| **Bloqué** | Formulaire officiel absent | DC2 : à importer, jamais recréé |

**« Préparer »** produit la pièce, puis **« Ouvrir »** affiche l'éditeur :
- **Sections** (mémoire) : texte rédigé à partir du profil, avec ses **sources** ; ce qui
  manque est écrit « [À COMPLÉTER : …] » en surligné ;
- **Zones du modèle** (formulaire, prix) : valeur, **statut** (*Rempli* depuis le profil,
  *Saisi par vous*, *À compléter*, *Jamais rempli par l'outil* pour signature, date,
  prix, et blocs d'une autre entreprise), **source** ;
- **Fidélité au modèle** : vérifie que rien n'a changé hors des zones remplies ;
- **Télécharger** (Word / Excel) et **Aperçu PDF** ; **nombre de pages** mesuré ;
- **Enregistrer une nouvelle version** après correction ; **Historique** des versions ;
- **Valider la pièce** : refusé tant qu'il reste un « À COMPLÉTER » ou un prix vide.

À essayer : saisir les 5 prix du BPU (format « 1 250,50 » accepté), compléter les
sections du mémoire, puis valider.

## 5. Contrôles avant dépôt

**« Lancer les contrôles »** : chaque point est *Vérifié*, *Non conforme*, *Non
vérifiable* ou *À vérifier par vous* ; les points **Bloquants** empêchent l'export
« prêt au dépôt ». Les signatures et les prix restent toujours « à vérifier par vous ».

## 6. Export

| Bouton | Contenu |
|---|---|
| Dossier prêt au dépôt | Les pièces à déposer (+ PDF des pièces Word) ; refusé s'il reste un point bloquant |
| Brouillon du dossier | Même contenu, marqué « BROUILLON », toujours possible |
| Dossier interne | + le DCE, la matrice, les contrôles et l'historique |

Le lien de téléchargement est valable 15 minutes. Le dépôt sur la plateforme de
l'acheteur reste fait par vous.

## Ce que l'outil ne fait jamais

Signer, dater, inventer un prix, recréer un formulaire officiel, remplir le bloc d'une
autre entreprise (sous-traitant, mandataire), garantir la conformité du dossier.
