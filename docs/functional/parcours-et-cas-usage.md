# Parcours utilisateur et cas d'usage

## Acteurs

| Acteur | Droits |
|---|---|
| Propriétaire de l'organisation | Tout, dont membres et validation des déclarations |
| Éditeur | Profil, opportunités, dossiers, édition des documents |
| Lecteur | Consultation |

## Parcours complet (§6 du cahier des charges)

1. Inscription : création du compte et de l'organisation.
2. Profil : SIREN → enrichissement SIRENE (indicatif) ; compétences, références,
   certifications, zones, préférences ; dépôt de documents. Les suggestions de
   l'IA sont listées « à valider » et ne servent qu'une fois validées.
3. Collecte continue des avis BOAMP et TED ; normalisation et enrichissement.
4. Recommandations classées, avec score décomposé et explication citant l'avis.
5. Sauvegarde dans le pipeline commercial (§11.8).
6. « Préparer une candidature » : création du dossier et import du DCE.
7. Analyse : classification des pièces, exigences, critères, contraintes de
   présentation, chacun relié à sa page source.
8. Validation humaine des exigences ; matrice de conformité calculée à partir de
   la base documentaire de l'entreprise.
9. Saisie des informations manquantes (dont les prix, toujours saisis par l'utilisateur).
10. Génération : mémoire technique dans le plan imposé, formulaires officiels
    préremplis avec des données validées, tableaux financiers dans le modèle fourni.
11. Revue : édition section par section, regénération ciblée, historique.
12. Contrôles : réussis, échoués, non automatisables, à vérifier humainement.
13. Validation explicite (déclarations, signatures, prix).
14. Export : dossier de dépôt et dossier interne. Le dépôt sur la plateforme
    officielle est fait par l'entreprise.

## Ce que la plateforme ne fait pas

- Garantir l'éligibilité, la conformité ou le succès d'une candidature.
- Déposer automatiquement une candidature.
- Signer ou déclarer à la place de l'entreprise.
- Proposer des prix, ou compléter une information absente par une estimation.
- Imiter un formulaire officiel quand l'original est disponible.

## Pages du frontend

| Page | Contenu principal |
|---|---|
| Authentification | Connexion, inscription, organisation, rôles |
| Dashboard | Opportunités nouvelles et recommandées, dossiers en cours, documents à compléter, échéances, activité |
| Opportunités | Recherche, filtres, tri, score, source officielle, sauvegarde |
| Fiche marché | Informations, documents, besoins, explication du matching, « Préparer une candidature » |
| Profil entreprise | Identité, compétences, références, certifications, documents, équipe, préférences |
| Bid Assistant | Dossiers, documents sources, exigences, matrice, manques, documents générés, export |
| Éditeur documentaire | Prévisualisation, édition par section, sources, historique, regénération, validation |
| Pipeline commercial | Statuts, notes, relances |
