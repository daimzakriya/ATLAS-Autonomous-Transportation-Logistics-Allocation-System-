# GitHub Actions OIDC deploy role (no long-lived AWS keys in GitHub) + IRSA role for the ATLAS pods.
variable "name" { type = string }
variable "github_repository" { type = string } # "owner/repo"
variable "github_oidc_subject" {
  type        = string
  default     = ""
  description = "Repository part of the GitHub OIDC sub claim. Empty = owner/repo. Repositories using GitHub's immutable subject format send owner@id/repo@id (gh api repos/OWNER/REPO/actions/oidc/customization/sub)."
}
locals { github_sub = var.github_oidc_subject != "" ? var.github_oidc_subject : var.github_repository }
variable "deploy_branch" { type = string }
variable "ecr_repository_arns" { type = list(string) }
variable "eks_cluster_name" { type = string }
variable "oidc_provider_arn" { type = string }
variable "oidc_issuer" { type = string }
variable "k8s_namespace" { type = string }
variable "s3_bucket_arn" { type = string }
variable "secret_arn" { type = string }
variable "tags" { type = map(string) }

data "aws_caller_identity" "me" {}

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
  tags            = var.tags
}

data "aws_iam_policy_document" "github_assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${local.github_sub}:ref:refs/heads/${var.deploy_branch}", "repo:${local.github_sub}:environment:*"]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name               = "${var.name}-github-deploy"
  assume_role_policy = data.aws_iam_policy_document.github_assume.json
  tags               = var.tags
}

data "aws_iam_policy_document" "deploy" {
  statement {
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    actions = ["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload",
    "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeImages"]
    resources = var.ecr_repository_arns
  }
  statement {
    actions   = ["eks:DescribeCluster"]
    resources = ["arn:aws:eks:*:${data.aws_caller_identity.me.account_id}:cluster/${var.eks_cluster_name}"]
  }
}

resource "aws_iam_role_policy" "deploy" {
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

# Lets the deploy role run `helm upgrade` in the cluster (EKS access entry, namespace-scoped admin).
resource "aws_eks_access_entry" "deploy" {
  cluster_name  = var.eks_cluster_name
  principal_arn = aws_iam_role.deploy.arn
  # Extra, narrow permissions the namespace-scoped admin policy lacks (monitoring CRDs, reading the
  # StorageClass): granted to this group by infrastructure/kubernetes/deploy-rbac.yaml.
  kubernetes_groups = ["roados-deployers"]
}

resource "aws_eks_access_policy_association" "deploy" {
  cluster_name  = var.eks_cluster_name
  principal_arn = aws_iam_role.deploy.arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSAdminPolicy"
  access_scope {
    type       = "namespace"
    namespaces = [var.k8s_namespace]
  }
}

data "aws_iam_policy_document" "app_assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [var.oidc_provider_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${var.oidc_issuer}:sub"
      values   = ["system:serviceaccount:${var.k8s_namespace}:roados"]
    }
  }
}

resource "aws_iam_role" "app" {
  name               = "${var.name}-app"
  assume_role_policy = data.aws_iam_policy_document.app_assume.json
  tags               = var.tags
}

data "aws_iam_policy_document" "app" {
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${var.s3_bucket_arn}/*"]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [var.s3_bucket_arn]
  }
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.secret_arn]
  }
}

resource "aws_iam_role_policy" "app" {
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app.json
}

output "deploy_role_arn" { value = aws_iam_role.deploy.arn }
output "app_role_arn" { value = aws_iam_role.app.arn }
