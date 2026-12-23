variable "region" {
  type    = string
  default = "ap-south-1" # Mumbai - nearest AWS region to Pakistan
}
variable "name" {
  type    = string
  default = "roados-production"
}
variable "github_repository" {
  type        = string
  description = "owner/repo allowed to deploy via GitHub OIDC"
}
variable "deploy_branch" {
  type    = string
  default = "main"
}
variable "node_instance_types" {
  type    = list(string)
  default = ["m6i.large"]
}
variable "node_capacity_type" {
  type    = string
  default = "ON_DEMAND"
}
variable "node_desired" {
  type    = number
  default = 3
}
variable "eks_public_access_cidrs" {
  type        = list(string)
  description = "Operator/CI CIDRs allowed to reach the Kubernetes API (no default: must be set)."
}
variable "db_instance_class" {
  type    = string
  default = "db.m6g.large"
}
variable "redis_node_type" {
  type    = string
  default = "cache.m6g.large"
}

variable "kafka_instance_type" {
  type        = string
  default     = "kafka.m5.large"
  description = "MSK broker size (3 brokers, one per AZ)."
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
