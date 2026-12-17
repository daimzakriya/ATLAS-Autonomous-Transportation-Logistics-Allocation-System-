#!/usr/bin/env bash
# Restore a backup made by db-backup.sh into a database of the local stack.
#   scripts/db-restore.sh <file.dump> [target-db]
# The default target is a NEW database (roados_restore) so a restore never overwrites live data by accident;
# point the app at it with DATABASE_URL, or pass "roados" explicitly (with the app stopped) to replace the original.
set -euo pipefail
FILE="${1:?usage: db-restore.sh <file.dump> [target-db]}"
TARGET="${2:-roados_restore}"
CONTAINER="${PG_CONTAINER:-roados-postgres-1}"
psql() { docker exec -i "$CONTAINER" psql -U roados -v ON_ERROR_STOP=1 "$@"; }
if [ "$TARGET" = "roados" ] && [ "${CONFIRM_OVERWRITE:-}" != "yes" ]; then
  echo "Refusing to overwrite the live 'roados' database. Stop the app, then re-run with CONFIRM_OVERWRITE=yes." >&2
  exit 1
fi
psql -d postgres -c "DROP DATABASE IF EXISTS \"$TARGET\" WITH (FORCE)" -c "CREATE DATABASE \"$TARGET\""
psql -d "$TARGET" -c "CREATE EXTENSION IF NOT EXISTS postgis" -c "CREATE EXTENSION IF NOT EXISTS btree_gist" -c "CREATE EXTENSION IF NOT EXISTS pgcrypto" >/dev/null
docker exec -i "$CONTAINER" pg_restore -U roados -d "$TARGET" --no-owner --exit-on-error < "$FILE"
psql -d "$TARGET" -tA -c "SELECT 'restored ' || current_database() || ': ' ||
  (SELECT count(*) FROM shipments) || ' shipments, ' || (SELECT count(*) FROM trips) || ' trips, ' ||
  (SELECT count(*) FROM invoices) || ' invoices, alembic ' || (SELECT version_num FROM alembic_version)"
