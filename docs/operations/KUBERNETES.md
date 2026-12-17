# Kubernetes operations

## Local cluster (kind)

`make kind` (`scripts/kind-up.sh`): creates a 3-node kind cluster `roados` (host port 8088 → ingress), builds and
loads the images, installs ingress-nginx and metrics-server, and installs the chart with the in-cluster demo data
plane (PostGIS, Redis, Redpanda, SeaweedFS, Mailpit). App: http://roados.localhost:8088. Seed:
`kubectl -n roados exec deploy/roados-api -- roados seed --reset`; create the simulator key secret:
`kubectl -n roados create secret generic roados-simulator --from-literal=SIMULATOR_API_KEY=<keys from .demo-keys.json>`.

## What the chart deploys

| Workload | Kind | Scaling / availability |
|---|---|---|
| roados-api | Deployment | HPA 2–6 @70% CPU, PDB minAvailable 1, startup/readiness/liveness probes, rolling update maxUnavailable 0 |
| roados-tracking | Deployment | HPA 2–8 @65% CPU, PDB minAvailable 1 |
| roados-worker | Deployment | 1 replica (consumer groups rebalance if scaled) |
| roados-web | Deployment | 2 replicas (nginx gateway + SPA) |
| roados-simulator | Deployment | optional |
| migrate | Job (Helm hook) | runs before every upgrade |
| demo data plane | StatefulSets | local only (`devDataPlane.enabled`) |

All pods: non-root, read-only root FS, dropped capabilities, resource requests/limits, NetworkPolicies, config
checksum annotation (config changes trigger a rollout). High availability is **not** claimed for the demo data plane
(single replicas) or the single Redpanda broker.

## Drills (`make drills` → `scripts/drill-k8s.sh`)

* Self-healing: delete a tracking pod → ReplicaSet replaces it; readiness gates traffic.
* Rolling deployment: `kubectl rollout restart deploy/roados-api` with zero unavailable pods.
* Horizontal scaling: generate load and watch `kubectl -n roados get hpa -w`.
* Config management: change a value in `values.yaml`, `helm upgrade` → checksum changes → rolling restart.

## Day-2 commands

```bash
kubectl -n roados get pods -o wide
kubectl -n roados logs deploy/roados-worker -f | jq .          # JSON logs with correlation_id
kubectl -n roados top pods
helm -n roados history roados && helm -n roados rollback roados <rev>
kubectl -n roados exec deploy/roados-api -- roados migrate
```
