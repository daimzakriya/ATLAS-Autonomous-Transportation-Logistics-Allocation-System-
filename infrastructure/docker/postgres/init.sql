-- Extensions required by RoadOS. Alembic also ensures these exist (idempotent).
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
-- Separate database for the automated test-suite so tests never touch demo data.
CREATE DATABASE roados_test OWNER roados;
\connect roados_test
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
