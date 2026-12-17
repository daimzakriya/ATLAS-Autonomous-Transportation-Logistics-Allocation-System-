#!/usr/bin/env bash
# Logical backup of the RoadOS database from the local docker compose stack.
#   scripts/db-backup.sh [output-dir]        -> <dir>/roados-<UTC timestamp>.dump (pg_dump custom format)
# On AWS, RDS automated backups + point-in-time restore are the primary mechanism (docs/operations/BACKUP_RESTORE.md);
# this script is for local stacks and for ad-hoc exports before risky operations.
set -euo pipefail
OUT_DIR="${1:-backups}"
CONTAINER="${PG_CONTAINER:-roados-postgres-1}"
DB="${PG_DB:-roados}"
mkdir -p "$OUT_DIR"
FILE="$OUT_DIR/roados-$(date -u +%Y%m%dT%H%M%SZ).dump"
# GPS history partitions are large and reproducible-from-devices only in the sense of "lost"; include them by default,
# set SKIP_GPS=1 to export business data only.
EXCLUDE=()
[ "${SKIP_GPS:-0}" = "1" ] && EXCLUDE=(--exclude-table-data='vehicle_locations*')
docker exec "$CONTAINER" pg_dump -U roados -d "$DB" --format=custom --compress=6 --no-owner "${EXCLUDE[@]}" > "$FILE"
docker exec -i "$CONTAINER" pg_restore --list < "$FILE" > /dev/null   # the archive must be readable
echo "backup written: $FILE ($(du -h "$FILE" | cut -f1))"
