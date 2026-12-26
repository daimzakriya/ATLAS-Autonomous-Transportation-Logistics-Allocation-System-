#!/usr/bin/env bash
set -euo pipefail
NAME=${NAME:-roados-staging}; REGION=${AWS_REGION:-ap-southeast-2}
aws rds start-db-instance --region "$REGION" --db-instance-identifier "$NAME" || true
aws rds wait db-instance-available --region "$REGION" --db-instance-identifier "$NAME"
aws eks update-nodegroup-config --region "$REGION" --cluster-name "$NAME" --nodegroup-name default --scaling-config minSize=0,maxSize=4,desiredSize=2
echo "Resuming; pods are rescheduled as nodes join (kubectl -n roados get pods -w)"
