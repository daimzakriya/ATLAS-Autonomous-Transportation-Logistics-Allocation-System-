# Cost management

Everything ATLAS needs runs locally for free (Docker Compose, kind). Use AWS only for the cloud demonstration window.

## Expected AWS cost drivers (staging as deployed, Sydney `ap-southeast-2`)

Figures are **on-demand list prices from the AWS Price List, checked on 2026-12-30**, before tax. Free-tier credits depend
on your account and are not assumed; check the real spend in AWS Billing.

| Resource | Approx. | Notes |
|---|---|---|
| EKS control plane | USD 0.10/h (~73/month) | Billed while the cluster exists, even with 0 nodes |
| 2 × m7i-flex.large on-demand nodes (8 GiB, needed for the OSRM graph build) | USD 0.24/h total | Scale to 0 with `scripts/aws-pause.sh`. The Terraform default is t3.large Spot, which this AWS account cannot launch |
| Application Load Balancer | USD 0.025/h + LCUs | Exists while the Ingress exists |
| Public IPv4 addresses (2 load balancer, 2 nodes) | USD 0.02/h total | The 2 load balancer addresses stay while paused |
| RDS db.t4g.micro + 20 GB gp3 | USD 0.025/h + ~USD 0.09/day storage | Can be stopped for up to 7 days, then AWS restarts it |
| ElastiCache cache.t4g.micro | USD 0.024/h | Cannot be stopped; destroy when idle |
| NAT gateway (if `enable_nat=true`) | USD 0.059/h + data | Disabled by default |
| EBS gp3 (Redpanda 5 GB, OSRM 10 GB, 2 × 20 GB node disks) | ~USD 0.17/day | Redpanda and OSRM disks are kept while paused, so OSRM restarts without a rebuild |
| S3, ECR, Secrets Manager, CloudWatch | cents to a few dollars | log retention 7 days |

Rough total while running: **~USD 11 per day**; paused (nodes 0, RDS stopped): **~USD 4 per day**
(EKS + ALB + Redis + storage); destroyed: ~0 (only remote-state bucket if you created one).

## Controls

* `scripts/aws-pause.sh` — node group to 0, RDS stopped. `scripts/aws-resume.sh` reverses it.
* `scripts/aws-destroy.sh` — uninstalls the Helm release (removes the ALB first) and runs `terraform destroy`.
* Infrastructure workflow applies only on manual dispatch; nothing is provisioned automatically by CI.
* ECR lifecycle keeps 20 images; CloudWatch log retention 7 days; S3 expires old object versions after 30 days.
* Set an AWS Budget with an e-mail alert (e.g. USD 20) before applying.
