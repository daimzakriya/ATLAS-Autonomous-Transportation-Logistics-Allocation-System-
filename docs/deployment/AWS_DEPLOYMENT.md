# AWS deployment

> Status: deployed and verified on 2026-12-19 (staging profile, ap-southeast-2): Terraform created all 60+ resources,
> the chart installed with migrations, seed data and the GPS simulator, OSRM served real road routes, and the app
> answered through the ALB. That run found and fixed several issues (migration job, `roados migrate` paths, ingress
> without TLS, annotation quoting, OSRM memory, GPS consumer metrics, EBS CSI permissions, RDS parameter drift).
>
> **Restricted ("free plan" / organization-managed) AWS accounts** may only allow some regions, block Spot and MSK,
> launch only Free Tier instance types (use `m7i-flex.large`), cap RDS backup retention at 1 day and lack the
> ElastiCache/RDS service-linked roles (`aws iam create-service-linked-role --aws-service-name elasticache.amazonaws.com`,
> same for `rds.amazonaws.com`). Put such settings in a local `terraform.tfvars` (git-ignored), e.g. `region`,
> `node_capacity_type = "ON_DEMAND"`, `node_instance_types`, `db_backup_retention_days`, `cluster_admin_role_arns`.

## 1. One-off prerequisites

* AWS account, AWS CLI v2 logged in with an admin-capable profile, Terraform ≥ 1.6, kubectl, Helm 3.
* Region: the current staging site runs in `ap-southeast-2` (Sydney). The Terraform default is `ap-south-1` (Mumbai, nearest
  to Pakistan); set `region` in `terraform.tfvars` to choose another.
* (Recommended) remote state: create an S3 bucket + DynamoDB lock table and uncomment the `backend "s3"` block in
  `infrastructure/terraform/envs/staging/versions.tf`.

## 2. Provision

```bash
cd infrastructure/terraform/envs/staging
cp terraform.tfvars.example terraform.tfvars   # set github_repository = "you/roados"
terraform init
terraform plan -out tfplan                     # review: VPC, EKS, node group, RDS, ElastiCache, S3, ECR, IAM, Secrets
terraform apply tfplan                         # ~20 min (EKS is the slow part)
$(terraform output -raw kubeconfig_command)
```

## 3. Cluster add-ons (once per cluster)

```bash
# AWS Load Balancer Controller (creates the ALB from the Ingress) - see AWS docs for its IRSA role
helm repo add eks https://aws.github.io/eks-charts
helm install aws-load-balancer-controller eks/aws-load-balancer-controller -n kube-system \
  --set clusterName=$(terraform output -raw cluster_name)
# metrics-server for the HPAs
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
# Secret "roados-secrets" from Secrets Manager (External Secrets Operator or manually for a short demo):
aws secretsmanager get-secret-value --secret-id $(terraform output -raw app_secret_name) --query SecretString --output text \
 | python -c "import json,sys;d=json.load(sys.stdin);print('\n'.join(f'{k}={v}' for k,v in d.items()))" > /tmp/roados.env
kubectl create namespace roados
kubectl -n roados create secret generic roados-secrets --from-env-file=/tmp/roados.env && rm /tmp/roados.env
```

## 4. Deploy

Set these GitHub repository variables (Settings → Variables): `AWS_REGION`, `EKS_CLUSTER_NAME`,
`AWS_DEPLOY_ROLE_ARN` (`github_deploy_role_arn` output), `APP_ROLE_ARN`, `DOCUMENTS_BUCKET`, `PUBLIC_HOST`.
Push to `main` (or run the **Deploy** workflow). It builds images tagged with the commit SHA, pushes them to ECR,
runs migrations as a Helm pre-upgrade hook and upgrades the release with `--atomic` (automatic rollback on failure),
then checks rollout status and readiness endpoints.

Manual equivalent:

```bash
helm upgrade --install roados infrastructure/helm/roados -n roados -f infrastructure/helm/roados/values-aws.yaml \
  --set image.backend.repository=<ecr>/roados-backend --set image.backend.tag=<sha> \
  --set image.web.repository=<ecr>/roados-web --set image.web.tag=<sha> \
  --set s3.bucket=<bucket> --set serviceAccount.annotations."eks\.amazonaws\.com/role-arn"=<app role> --atomic --wait
```

### Staging vs production

| | Staging (`envs/staging`, `values-aws.yaml`) | Production (`envs/production`, `+ values-production.yaml`) |
|---|---|---|
| Kafka | One in-cluster Redpanda pod (dev mode: no replication; cheap, not durable). `enable_msk = true` switches to MSK | Amazon MSK, 3 brokers in 3 AZs, TLS + SASL/SCRAM, replication 3, `min.insync.replicas` 2 |
| PostgreSQL | RDS single-AZ, 3-day backups | RDS Multi-AZ, 14-day point-in-time restore, Performance Insights, deletion protection |
| Redis | One node | Primary + replica, automatic failover |
| Nodes | 2 × m7i-flex.large on-demand as deployed (Terraform default: 2 × t3.large Spot), public subnets | 3–12 × m6i.large on-demand, private subnets behind NAT |
| Routing | OSRM in the cluster, 1 replica | OSRM, 2 replicas on different nodes |
| App | 2 API, 2 tracking, 2 workers | 3+ API, 3+ tracking (HTTP) + 3 GPS consumers, 2 workers (leader-elected), simulator off |

Production deploy:

```bash
helm upgrade --install roados infrastructure/helm/roados -n roados --atomic --timeout 10m \
  -f infrastructure/helm/roados/values-aws.yaml -f infrastructure/helm/roados/values-production.yaml \
  --set image.backend.tag=$SHA --set image.web.tag=$SHA
```

The app secret (synced from Secrets Manager) then also carries `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_SASL_USERNAME` and
`KAFKA_SASL_PASSWORD`, written by Terraform from the MSK module. The services refuse to start in staging/production
with development secrets. Backups and restores: `docs/operations/BACKUP_RESTORE.md`.

### Road routing (OSRM) and disks

Both AWS profiles run OSRM in the cluster (`templates/osrm.yaml`) on the same OpenStreetMap extract for Pakistan as
docker compose locally, so routes and ETAs carry `ROAD_NETWORK` instead of `APPROXIMATE_CORRIDOR`.

- First start per replica: download (~160 MB from Geofabrik) and graph build (a few minutes, needs more than 3 GiB of memory, hence 8 GiB nodes); the graph (~2.5 GB)
  stays on the replica's own gp3 disk, so restarts are fast. Until a replica is ready the backend falls back to the
  corridor graph and labels routes `APPROXIMATE_CORRIDOR`. Nothing fails.
- Fresh map: bump `osrm.mapVersion`. The build runs in the new folder, then the old graph is deleted.
- Disks come from the `roados-gp3` StorageClass (encrypted gp3), created by the chart. The EBS CSI add-on gets
  its own IAM role from `terraform/modules/eks`; without it every PersistentVolumeClaim would stay Pending.
- Using an OSRM server outside the cluster instead: `--set osrm.enabled=false --set osrmUrl=http://host:5000`.

Check it after a deploy:

```bash
kubectl -n roados rollout status statefulset/roados-osrm --timeout 20m
kubectl -n roados logs statefulset/roados-osrm -c prepare | tail -3
kubectl -n roados exec deploy/roados-api -- python -c \
  "import urllib.request;print(urllib.request.urlopen('http://roados-osrm:5000/route/v1/driving/74.35,31.52;73.05,33.68').read()[:80])"
```

## 5. Rollback

* Automatic: `--atomic` reverts a failed upgrade.
* Manual: `helm -n roados history roados` then `helm -n roados rollback roados <revision>`.
* Database migrations are additive in this codebase; if a migration must be reverted, run
  `kubectl -n roados exec deploy/roados-api -- alembic downgrade -1` **before** rolling the code back.

## 6. TLS and DNS

Request an ACM certificate for your host, add `alb.ingress.kubernetes.io/certificate-arn` to `ingress.annotations`
and point a Route 53 record (alias) at the ALB that the controller creates.
