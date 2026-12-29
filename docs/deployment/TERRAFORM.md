# Terraform guide

```
infrastructure/terraform/
  modules/
    network/   VPC, 2 public + 2 private subnets, IGW, optional single NAT gateway
    eks/       EKS control plane (KMS-encrypted secrets, audit logs), managed node group, core add-ons, OIDC provider
    rds/       PostgreSQL 16 (PostGIS enabled by migrations), private, encrypted, force SSL, random password
    redis/     ElastiCache Redis 7.1, TLS + at-rest encryption
    s3/        documents bucket: private, SSE, versioning, TLS-only policy, old-version expiry
    ecr/       immutable repositories, scan on push, keep last 20 images
    iam/       GitHub OIDC deploy role (repo/branch scoped) + EKS access entry; IRSA role for pods (S3 + secret)
    secrets/   Secrets Manager secret with DATABASE_URL, REDIS_URL, generated JWT_SECRET
  envs/staging/   wires the modules; variables with cost-aware defaults; outputs (kubeconfig command, role ARNs...)
```

Commands: `terraform fmt -recursive`, `terraform init -backend=false && terraform validate` (CI), `plan`, `apply`,
`destroy`. Add `envs/production` by copying `staging` and changing: `enable_nat=true`, on-demand nodes,
`multi_az=true`, `deletion_protection=true`, longer backups, restricted `eks_public_access_cidrs`.

Key variables (staging defaults): `enable_nat=false` (nodes in public subnets — demo only), `node_capacity_type=SPOT`,
`node_instance_types=["t3.large","t3a.large"]`, `node_desired=2`, `db_instance_class=db.t4g.micro`,
`redis_node_type=cache.t4g.micro`. The current staging site overrides the region (`ap-southeast-2`) and the nodes
(`ON_DEMAND`, `m7i-flex.large`), because its AWS account blocks Spot and larger instance types.

Kafka: no MSK. A single Redpanda broker runs inside the cluster (Helm `redpanda.enabled`), which is adequate for a
demo and avoids MSK's minimum cost. Switch `kafkaBootstrap` to an MSK/Confluent endpoint if durability across node
loss is required.
