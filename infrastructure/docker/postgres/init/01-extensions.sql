-- Exécuté une seule fois, à la création du volume postgres_data.
-- Pour rejouer : docker compose down -v (DÉTRUIT les données locales).

CREATE EXTENSION IF NOT EXISTS vector;     -- recherche vectorielle (embeddings)
CREATE EXTENSION IF NOT EXISTS pg_trgm;    -- similarité de chaînes (dédoublonnage, recherche floue)
CREATE EXTENSION IF NOT EXISTS unaccent;   -- normalisation des accents pour la recherche plein texte FR

-- Les tables sont gérées par des migrations (Alembic) à partir du Sprint 4.
