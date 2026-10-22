# ADR-0007 — File de jobs dans PostgreSQL

- Statut : accepté
- Contexte : analyse, génération et export sont longs, doivent être suivis,
  relançables et reprendre après erreur.
- Options : Celery + Redis (service en plus), Kafka (pas d'acquittement par
  message ni de relance individuelle naturelle), table de jobs PostgreSQL.
- Décision : table `generation_jobs` + workers utilisant
  `SELECT … FOR UPDATE SKIP LOCKED`, tentatives bornées, verrou expirable.
- Conséquences : aucune infrastructure supplémentaire, historique requêtable ;
  à revoir seulement si le débit de jobs devient important.
