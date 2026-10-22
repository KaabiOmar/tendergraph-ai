# ADR-0001 — Kafka et Spark exécutés en local au MVP

- Statut : proposé (Sprint 0)
- Contexte : crédits AWS ~100 $, compte Free Plan. Amazon MSK et EMR
  permanents coûtent plusieurs dizaines de dollars par mois.
- Décision : Kafka (KRaft, mono-nœud) et Spark (PySpark `local[*]`) en Docker.
  AWS Glue Spark reste une option pour quelques exécutions de démonstration.
- Conséquences : pas de haute disponibilité ; la démonstration du pipeline se
  fait en local (ou enregistrée). L'architecture cible MSK/Glue est documentée
  et chiffrée sans être déployée.
