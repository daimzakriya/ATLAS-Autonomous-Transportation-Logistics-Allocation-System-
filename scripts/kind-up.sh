#!/usr/bin/env bash
# Local Kubernetes demo: kind cluster (1 control plane + 2 workers), ingress-nginx, RoadOS via Helm.
# Usage: scripts/kind-up.sh   ->  http://roados.localhost:8088
set -euo pipefail
cd "$(dirname "$0")/.."
kind get clusters | grep -qx roados || kind create cluster --config infrastructure/kubernetes/kind-config.yaml
kubectl config use-context kind-roados
docker build -t roados/backend:local -f infrastructure/docker/backend.Dockerfile .
docker build -t roados/web:local -f infrastructure/docker/web.Dockerfile .
kind load docker-image roados/backend:local roados/web:local --name roados
kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/controller-v1.11.3/deploy/static/provider/kind/deploy.yaml
kubectl -n ingress-nginx rollout status deploy/ingress-nginx-controller --timeout=180s
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
kubectl -n kube-system patch deploy metrics-server --type=json -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]' || true
helm upgrade --install roados infrastructure/helm/roados -n roados --create-namespace --wait --timeout 10m
echo "RoadOS is up: http://roados.localhost:8088  (seed: kubectl -n roados exec deploy/roados-api -- roados seed --reset)"
