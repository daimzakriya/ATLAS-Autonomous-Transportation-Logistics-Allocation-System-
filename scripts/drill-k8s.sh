#!/usr/bin/env bash
# Kubernetes failure drills (Scenario 6 / A): self-healing, rolling update, horizontal scaling.
set -euo pipefail
NS=roados
echo "== Self-healing: delete a tracking pod and watch the ReplicaSet replace it"
POD=$(kubectl -n $NS get pod -l app.kubernetes.io/name=roados-tracking -o jsonpath='{.items[0].metadata.name}')
kubectl -n $NS delete pod "$POD" --wait=false
kubectl -n $NS rollout status deploy/roados-tracking --timeout=120s
kubectl -n $NS get pods -l app.kubernetes.io/name=roados-tracking
echo "== Rolling deployment (maxUnavailable=0): restart the API without downtime"
kubectl -n $NS rollout restart deploy/roados-api && kubectl -n $NS rollout status deploy/roados-api --timeout=180s
echo "== Horizontal scaling: current HPA state (generate load with scripts/load.sh to see scale-out)"
kubectl -n $NS get hpa
