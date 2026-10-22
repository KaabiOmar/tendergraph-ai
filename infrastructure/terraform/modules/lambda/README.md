# Module `lambda`

Collecteurs planifiés (EventBridge Scheduler → Lambda) écrivant en `bronze/`.
Kafka restant local au MVP, la Lambda écrit dans S3 ; un connecteur local
rejoue ces fichiers vers Kafka si nécessaire. À arbitrer lors de l'implémentation.
