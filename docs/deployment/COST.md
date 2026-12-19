# Cost management

Everything ATLAS needs runs locally for free (Docker Compose, kind). Use AWS only for the cloud demonstration window.

## Expected AWS cost drivers (staging defaults, ap-south-1)

Figures are **approximate on-demand list prices** at the time of writing — confirm with the AWS Pricing Calculator;
free-tier eligibility depends on your account and is not assumed.

| Resource | Approx. | Notes |
|---|---|---|
| EKS control plane | ~USD 0.10/h (~73/month) | Billed while the cluster exists, even with 0 nodes |
| 2 × t3.large SPOT nodes (8 GiB, needed for the OSRM graph build) | ~USD 0.06/h total | Scale to 0 with `scripts/aws-pause.sh` |
| Application Load Balancer | ~USD 0.02–0.03/h + LCUs | Exists while the Ingress exists |
| RDS db.t4g.micro + 20 GB gp3 | ~USD 0.02/h + storage | Can be stopped for up to 7 days |
| ElastiCache cache.t4g.micro | ~USD 0.02/h | Cannot be stopped; destroy when idle |
| NAT gateway (if `enable_nat=true`) | ~USD 0.05–0.06/h + data | Disabled by default |
| EBS gp3 (Redpanda 5 GB, OSRM 10 GB, node disks) | ~USD 0.10/day | Kept while paused, so OSRM restarts without a rebuild |
| S3, ECR, Secrets Manager, CloudWatch | cents to a few dollars | log retention 7 days |

Rough total while running with defaults: **~USD 6–7 per day**; paused (nodes 0, RDS stopped): ~USD 3 per day
(EKS + ALB + Redis); destroyed: ~0 (only remote-state bucket if you created one).

## Controls

* `scripts/aws-pause.sh` — node group to 0, RDS stopped. `scripts/aws-resume.sh` reverses it.
* `scripts/aws-destroy.sh` — uninstalls the Helm release (removes the ALB first) and runs `terraform destroy`.
* Infrastructure workflow applies only on manual dispatch; nothing is provisioned automatically by CI.
* ECR lifecycle keeps 20 images; CloudWatch log retention 7 days; S3 expires old object versions after 30 days.
* Set an AWS Budget with an e-mail alert (e.g. USD 20) before applying.
