# Backup and restore

What holds state, how it is protected, and how to get it back. Targets for production:
**RPO ≤ 5 minutes** (data loss) and **RTO ≤ 1 hour** (time to restore service).

| Store | What it holds | Protection | Restore |
|---|---|---|---|
| PostgreSQL (RDS) | Everything authoritative: organisations, shipments, trips, invoices, ledger, audit log, GPS history | Automated backups + transaction logs (point-in-time restore), 14-day window in production, Multi-AZ standby, deletion protection, final snapshot | Point-in-time restore to a new instance (below) |
| S3 documents bucket | Uploaded documents, proof-of-delivery photos | Versioning + lifecycle rules; encrypted; public access blocked | Restore a previous object version |
| Kafka (MSK) | In-flight events (7-day retention) | 3 brokers, replication factor 3, `min.insync.replicas=2` | Not restored: the outbox in Postgres is the source of truth. Unpublished rows are re-sent; consumers are idempotent |
| Redis (ElastiCache) | Latest vehicle positions, rate-limit counters, caches | Replica + automatic failover in production; daily snapshots | Not needed: positions refill from the next GPS fix (or Postgres history); counters reset harmlessly |

## Production: point-in-time restore (RDS)

Restore never overwrites the running database: it creates a new instance, which you then point the app at.

```bash
# 1. Pick the moment just before the incident (UTC). Check the restorable window:
aws rds describe-db-instances --db-instance-identifier roados-production \
  --query 'DBInstances[0].LatestRestorableTime'

# 2. Restore to a new instance in the same subnet group / security group
aws rds restore-db-instance-to-point-in-time \
  --source-db-instance-identifier roados-production \
  --target-db-instance-identifier roados-production-restore-$(date -u +%Y%m%d%H%M) \
  --restore-time 2026-12-17T05:40:00Z \
  --db-subnet-group-name roados-production --vpc-security-group-ids <rds-sg-id> --multi-az
aws rds wait db-instance-available --db-instance-identifier <new-id>

# 3. Verify on the new instance (row counts, latest shipment, alembic version) BEFORE switching
# 4. Switch: update DATABASE_URL in Secrets Manager (roados-production/app), let External Secrets sync,
#    then: kubectl -n roados rollout restart deploy/roados-api deploy/roados-tracking deploy/roados-worker
# 5. Keep the old instance (stopped) until the restore is confirmed good; then delete with a final snapshot.
```

After a restore to an earlier time, events published after that point may already have reached consumers
(e-mails sent, notifications created). That is expected; the outbox and `processed_events` in the restored database
decide what is re-sent, and consumers ignore events they have already applied.

## Local / ad-hoc: logical backups

```bash
scripts/db-backup.sh                  # -> backups/roados-<UTC>.dump (pg_dump custom format, verified readable)
SKIP_GPS=1 scripts/db-backup.sh       # business data only, without GPS history
scripts/db-restore.sh backups/roados-<UTC>.dump            # into a NEW database "roados_restore"
CONFIRM_OVERWRITE=yes scripts/db-restore.sh <file> roados  # replace the live DB (stop the app first)
```

Take one before risky operations (manual data fixes, large migrations, `roados seed --reset`).

## Restore drills

A backup that has never been restored is not a backup. Run a drill quarterly (production: restore to a new RDS
instance and run the checks above; local: the commands below) and record it here.

| Date | Environment | Backup | Restore time | Result |
|---|---|---|---|---|
| 2026-12-17 | Local compose | 2.6 MB custom dump in 1.8 s | 4.6 s | Pass. Row counts identical for shipments (57), trips (33), invoices (12), ledger entries (170), GPS points (13 585), audit log (1 054); schema at alembic 0004 |
