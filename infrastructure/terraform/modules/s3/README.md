# Module `s3` — sauvegardes chiffrées

Un bucket `<prefix>-backup-<account_id>` : chiffrement SSE-S3, accès public bloqué,
HTTPS obligatoire, versionnement avec expiration des anciennes versions (14 jours
par défaut). L'instance y synchronise chaque nuit le Data Lake, un dump PostgreSQL
et les documents privés (ADR-0020). Le stockage applicatif reste local au
prototype : `storage/lake.py` et `storage/private_files.py` ne gèrent que `file://`.
