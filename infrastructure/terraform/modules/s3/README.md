# Module `s3` — Data Lake (Sprint 3)

Bucket `tendergraph-<env>-datalake-<account_id>` avec préfixes `bronze/`, `silver/`,
`gold/`, `documents/`. Chiffrement SSE-S3, blocage d'accès public, HTTPS only,
versioning sur `documents/` uniquement si justifié, règles de cycle de vie pour
borner le coût. Non implémenté au Sprint 0.
