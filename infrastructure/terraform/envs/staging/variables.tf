variable "region" {
  type    = string
  default = "ap-south-1" # Mumbai - nearest AWS region to Pakistan
}
variable "name" {
  type    = string
  default = "roados-staging"
}
variable "github_repository" {
  type        = string
  description = "owner/repo allowed to deploy via GitHub OIDC"
}
variable "deploy_branch" {
  type    = string
  default = "main"
}
variable "enable_nat" {
  type        = bool
  default     = false
  description = "false = nodes in public subnets (no NAT cost, demo only); true = private nodes behind one NAT gateway"
}
variable "node_instance_types" {
  type    = list(string)
  default = ["t3.large", "t3a.large"] # 8 GiB: OSRM graph build needs >3 GiB; two types widen Spot capacity
}
variable "node_capacity_type" {
  type    = string
  default = "SPOT" # ~60-70% cheaper; acceptable for a demo cluster
}
variable "node_desired" {
  type    = number
  default = 2
}
variable "eks_public_access_cidrs" {
  type    = list(string)
  default = ["0.0.0.0/0"] # restrict to your IP for real use
}
variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}
variable "redis_node_type" {
  type    = string
  default = "cache.t4g.micro"
}

variable "enable_msk" {
  type        = bool
  default     = false
  description = "false = single in-cluster Redpanda (cheap, not durable - staging only); true = Amazon MSK."
}
variable "kafka_instance_type" {
  type        = string
  default     = "kafka.t3.small"
  description = "MSK broker size (2 brokers in staging, one per AZ)."
}
variable "db_backup_retention_days" {
  type        = number
  default     = 3
  description = "RDS automated backup retention. AWS free-plan accounts allow at most 1."
}
variable "cluster_admin_role_arns" {
  type        = list(string)
  default     = []
  description = "IAM role ARNs (with path) that get Kubernetes cluster-admin, e.g. the role you run Terraform with."
}
variable "github_oidc_subject" {
  type        = string
  default     = ""
  description = "GitHub OIDC subject for the repository when it uses the immutable format (owner@id/repo@id); empty = github_repository."
}
