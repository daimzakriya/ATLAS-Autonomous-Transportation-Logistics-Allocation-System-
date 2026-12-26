#!/usr/bin/env bash
# Stop paying for idle compute between demos: scale EKS nodes to 0 and stop RDS (RDS auto-starts after 7 days).
# The EKS control plane (~USD 0.10/h), NAT gateway (if enabled), ElastiCache and storage keep billing -
# use scripts/aws-destroy.sh to remove everything.
set -euo pipefail
NAME=${NAME:-roados-staging}; REGION=${AWS_REGION:-ap-southeast-2}
aws eks update-nodegroup-config --region "$REGION" --cluster-name "$NAME" --nodegroup-name default --scaling-config minSize=0,maxSize=4,desiredSize=0
aws rds stop-db-instance --region "$REGION" --db-instance-identifier "$NAME" || true
echo "Paused. Resume with scripts/aws-resume.sh"
