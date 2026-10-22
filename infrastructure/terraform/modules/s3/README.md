# Module `s3` — Data Lake et documents privés

Bucket `tendergraph-<env>-datalake-<account_id>` avec préfixes `bronze/`, `silver/`,
`gold/`, et un bucket distinct pour les documents privés des entreprises (ADR-0006). Chiffrement SSE-S3, blocage d'accès public, HTTPS only,
versioning sur `documents/` uniquement si justifié, règles de cycle de vie pour
borner le coût. Non implémenté.
