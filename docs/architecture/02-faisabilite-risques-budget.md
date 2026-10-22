# Faisabilité, risques et budget

## Verdict

Le périmètre complet (Discovery + Bid Assistant) est **réalisable mais dense**
pour trois personnes. Le Bid Assistant double à peu près la surface fonctionnelle :
parsing multi-formats, OCR, extraction, génération, rendu fidèle, contrôles,
édition et versions. La faisabilité repose sur quatre conditions.

1. **Une entreprise réelle qui autorise l'usage de ses informations.** Le cahier
   des charges interdit d'inventer compétences, références ou certifications. Sans
   entreprise partenaire (par exemple une structure d'alternance, avec accord
   écrit), le Bid Assistant ne peut être démontré qu'avec une entreprise de test
   explicitement synthétique — acceptable pour les tests techniques, pas comme
   preuve de valeur. **C'est le point le plus critique du projet.**
2. **Des DCE réels.** Les documents de consultation sont téléchargeables sur les
   profils d'acheteurs ; constituer manuellement un corpus de 20 à 30 DCE réels
   (avec URL et date) suffit pour l'évaluation.
3. **Un budget LLM maîtrisé.** Bedrock consomme les crédits AWS ; la génération
   de mémoires techniques est le poste le plus coûteux. Développement sur modèle
   local, Bedrock réservé à la démonstration et à l'évaluation finale, avec
   plafond de tokens par job.
4. **L'ordre de construction respecté** (`03-dependances-et-ordre-de-construction.md`) :
   une chaîne de bout en bout étroite avant d'élargir chaque bloc.

## Faits vérifiés (22/10/2026)

| Sujet | Constat | Conséquence |
|---|---|---|
| BOAMP | API Opendatasoft v2.1 sans clé, ~1,7 M avis depuis 2015, ~400/jour | Historique par tranches de dates (fenêtre de pagination limitée) |
| TED | Search API v3 anonyme, mode pagination ou itération | Syntaxe des requêtes expertes à valider |
| Recherche d'entreprises | 7 requêtes/s par IP | Limiteur de débit |
| Free Plan | Expire après 6 mois ou à épuisement des crédits, compte fermé | Tout doit être reproductible ; date d'expiration à connaître |
| Free Plan | Bedrock disponible ; Textract réservé au Paid Plan | OCR local |
| Formulaires | DC1/DC2/DC4 non obligatoires, DUME possible, version DAJ courante à défaut de demande de l'acheteur | Stocker les modèles officiels datés, ne jamais les imiter |

## Difficultés techniques principales

| Difficulté | Réponse |
|---|---|
| Schémas BOAMP hétérogènes (JSON sérialisé, versions multiples) | Parsing tolérant par version, validation, DLQ |
| Doublons BOAMP ↔ TED, rectificatifs | `tender_uid` stable, `content_hash`, versions en silver, rapprochement avec score de confiance |
| PDF scannés, protégés, tableaux | OCRmyPDF/Tesseract, détection des documents non exploitables, extraction de tableaux dédiée |
| Rendu fidèle DOCX/XLSX | Remplir le modèle d'origine (python-docx, openpyxl) plutôt que régénérer ; tests de conservation des formules et styles |
| Conversion DOCX → PDF | LibreOffice headless dans l'image du worker |
| Hallucinations | Génération ancrée RAG, sections non sourcées rejetées par schéma, champs manquants explicites |
| Injection de prompt via DCE | Contenu délimité, sorties validées par schéma, tests d'attaque |
| Fichiers malveillants | Limites de taille, vérification du type réel, protection zip bomb et path traversal, aucune exécution de macro |
| Isolation multi-organisations | Filtrage systématique dans les dépôts, clés de stockage préfixées, tests d'accès croisé |

## Risques

| Risque | Proba. | Impact | Mitigation |
|---|---|---|---|
| Pas d'entreprise partenaire | Élevée | Critique (UC2) | Démarcher tôt ; à défaut, entreprise de test synthétique déclarée comme telle et évaluation limitée à l'extraction sur DCE réels |
| Fermeture du compte Free Plan avant la soutenance | Selon date de création | Critique | Date notée, Terraform reproductible, décision sur le Paid Plan avant l'échéance |
| Épuisement des crédits par Bedrock | Moyenne | Élevé | Modèle local en dev, plafonds de tokens, budget brut avec alertes |
| Qualité d'extraction insuffisante sur DCE réels | Moyenne | Élevé | Approche hybride règles + LLM, validation humaine obligatoire, mesure honnête |
| Surcharge de périmètre | Élevée | Élevé | Chaîne verticale minimale d'abord, puis élargissement |
| Évolution des API publiques | Moyenne | Moyen | Réponses réelles enregistrées pour les tests, bronze rejouable |

## Budget AWS (~100 $ de crédits)

Ordres de grandeur à confirmer avec AWS Pricing Calculator avant chaque déploiement.

| Poste | Estimation | Commentaire |
|---|---|---|
| S3 (2 buckets) | < 3 $ | Quelques Go |
| Lambda + EventBridge Scheduler | ~0 $ | Sous les quotas gratuits |
| CloudWatch | < 3 $ | Rétention 7–14 jours |
| Bedrock | **10–30 $** | Dépend du modèle et du nombre de générations ; plafonné |
| EC2 de démonstration (à la demande) | 5–20 $ | Éteinte hors démo |
| Réserve | ≥ 30 $ | — |
