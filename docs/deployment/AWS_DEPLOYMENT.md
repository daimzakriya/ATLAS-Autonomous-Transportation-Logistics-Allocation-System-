# AWS deployment

> Status: the Terraform and Helm code is validated (`terraform validate`, `helm lint`, kubeconform on the rendered
> manifests) and the Helm chart's behaviour was exercised locally, but **no AWS environment has been provisioned from
> this repository yet**. Follow these steps when you need the cloud demo, and destroy it afterwards (see `COST.md`).

## 1. One-off prerequisites

* AWS account, AWS CLI v2 logged in with an admin-capable profile, Terraform ≥ 1.6, kubectl, Helm 3.
* Region: `ap-south-1` (Mumbai) by default — nearest to Pakistan.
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
| Nodes | 2 × t3.medium Spot, public subnets | 3–12 × m6i.large on-demand, private subnets behind NAT |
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

## 5. Rollback

* Automatic: `--atomic` reverts a failed upgrade.
* Manual: `helm -n roados history roados` then `helm -n roados rollback roados <revision>`.
* Database migrations are additive in this codebase; if a migration must be reverted, run
  `kubectl -n roados exec deploy/roados-api -- alembic downgrade -1` **before** rolling the code back.

## 6. TLS and DNS

Request an ACM certificate for your host, add `alb.ingress.kubernetes.io/certificate-arn` to `ingress.annotations`
and point a Route 53 record (alias) at the ALB that the controller creates.
