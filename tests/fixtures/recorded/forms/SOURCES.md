# Formulaires officiels (jeux de test)

Formulaires vierges du ministère de l'Économie, Direction des affaires juridiques,
page « Formulaires de déclaration du candidat » (economie.gouv.fr/daj), téléchargés
à la main le 01/12/2026 (le site refuse les téléchargements automatisés). Documents
publics, non modifiés.

| Fichier | Formulaire | Version (propriétés du fichier) | SHA-256 |
|---|---|---|---|
| `DC1-2019.doc` | Lettre de candidature | enregistré le 30/12/2024 | `bc5ae02c2247194557f1801fd516f6215da8909b5f878cd8e20d1f0c92c5075a` |
| `Formulaire_DC2.doc` | Déclaration du candidat | enregistré le 21/11/2023 | `37254c287b1fa2cb195ff8c997a5249b8a2d5ddbea8ca45e98292b2aaa65d3d1` |
| `DC4_2023_Duree_contrat_sous_traitance.docx` | Déclaration de sous-traitance | 2023 | `b39e32506f672bfc4a37c7121a47e1b7b61eb39b3b73272ecc008945a2dd860a` |

Utilisés par `tests/unit/test_official_forms.py` (remplissage en mode « modèle
imposé », ADR-0017). Les `.doc` sont convertis par LibreOffice : leurs tests sont
ignorés si LibreOffice est absent.
