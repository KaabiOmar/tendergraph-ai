# ADR-0016 — Boucle de retour personnalisée, quasi instantanée

- Statut : accepté (29/11/2026).
- Contexte : §8.4.2 et §7.2.1 : un retour (avis, note 0-100, motifs) doit
  recalculer le classement de l'entreprise en p95 ≤ 2 s, sans réentraînement
  global ni appel LLM ni Spark dans le chemin interactif, avec Kafka pour
  l'audit et le rejeu, annulation, isolation entre entreprises.
- Décision :
  - **Chemin interactif** : `POST /feedback` enregistre le retour (score initial,
    note, motifs, caractéristiques, versions) et l'événement `feedback.received`
    dans l'outbox, dans une transaction ; une tâche de fond, sous verrou de
    l'entreprise, applique `partial_fit` une seule fois sur la **copie** du
    modèle propre à l'entreprise (`personalized_models`, poids en clair),
    recalcule les 100 recommandations préindexées de la dernière exécution,
    écrit `ranking.updated` dans l'outbox, puis `pg_notify` ; le flux SSE
    `/recommendations/events` (LISTEN PostgreSQL, valable avec plusieurs
    processus) prévient le navigateur.
  - **Étiquette** : avis, ou note ≤ 40 / ≥ 60 ; zone 41-59 et contradiction
    avis/note : conservées, sans apprentissage.
  - **Pas d'apprentissage η = 0,005, choisi sur la validation**
    (`ai/evaluation/reports/feedback_effect.md`). Un pas de 0,05 à 0,2 rendait
    l'effet spectaculaire sur l'avis jugé mais dégradait le classement des autres
    (nDCG@10 divisé par 10 après 10 retours) : les « non pertinent » portent sur
    des avis qui ressemblent aux marchés réellement remportés.
  - **Mise à jour ciblée** : ordonnée à l'origine et caractéristiques constantes
    pour l'entreprise figées ; les motifs restreignent les poids modifiables
    (« localisation » -> géographie). La liste est figée dans le retour pour que
    le rejeu soit exactement reproductible.
  - **Jugement explicite affiché à part** : un avis jugé « non pertinent » est
    placé après les autres (« écarté par vous ») ; son score reste celui du
    modèle, la note de l'utilisateur est montrée séparément.
  - **Annulation** : rejeu des retours actifs depuis le modèle global (point de
    reprise) ; aussi utilisé quand le modèle global change.
  - **Kafka** : transactional outbox + relais (`streaming/kafka/outbox_relay.py`),
    au moins une fois, clé `organization_id:company_id`, `feedback.dead-letter`
    après 5 échecs ; pas de texte libre dans les événements.
  - Protection : 30 retours par entreprise et par minute, clé d'idempotence,
    un même jugement sur un même avis n'est appris qu'une fois.
- Résultats mesurés : latence de bout en bout (envoi -> événement SSE) p50 302 ms,
  p95 472 ms, p99 553 ms pour 10 utilisateurs simultanés et 100 candidats
  (`ai/evaluation/reports/feedback_latency.md`) ; effet sur les avis non jugés :
  +0,027 nDCG@10 après 20 retours (IC 95 % [+0,002 ; +0,055]), non significatif
  à 5 et 10 retours, jamais négatif en moyenne.
- Robustesse (relecture indépendante, 11 points corrigés) : une connexion LISTEN
  partagée par processus pour le SSE (aucune connexion retenue par onglet) ;
  annulation validée avant la réponse ; mise à jour « échec » conditionnelle ;
  rejeu dans l'ordre d'application ; lectures du modèle personnalisé sans écriture
  hors verrou ; rattrapage des retours appliqués pendant un matching ; course sur
  la clé d'idempotence ; relais sans perte quand le broker est indisponible, ordre
  conservé par clé ; reconnexion automatique du flux côté navigateur.
- Conséquences : un processus `make outbox-relay` publie dans Kafka ; sans lui,
  le classement est quand même recalculé (le relais rattrape à son lancement).
  Limite : utilisateur simulé pour l'effet ; pas encore de vrais utilisateurs.
