locals {
  tags = { Project = "ATLAS", Environment = "production", ManagedBy = "terraform" }
  azs  = ["${var.region}a", "${var.region}b", "${var.region}c"] # 3 AZs: MSK/RDS/Redis survive an AZ loss
}

data "aws_caller_identity" "me" {}

module "network" {
  source     = "../../modules/network"
  name       = var.name
  cidr       = "10.50.0.0/16"
  azs        = local.azs
  enable_nat = true # private nodes only
  tags       = local.tags
}

module "eks" {
  source              = "../../modules/eks"
  name                = var.name
  kubernetes_version  = "1.36"
  subnet_ids          = concat(module.network.public_subnet_ids, module.network.private_subnet_ids)
  node_subnet_ids     = module.network.private_subnet_ids
  node_instance_types = var.node_instance_types
  node_capacity_type  = var.node_capacity_type
  node_desired        = var.node_desired
  node_min            = 3
  node_max            = 12
  public_access_cidrs = var.eks_public_access_cidrs
  admin_role_arns     = var.cluster_admin_role_arns
  tags                = local.tags
}

module "rds" {
  source                     = "../../modules/rds"
  name                       = var.name
  vpc_id                     = module.network.vpc_id
  subnet_ids                 = module.network.private_subnet_ids
  allowed_security_group_ids = [module.eks.cluster_security_group_id]
  instance_class             = var.db_instance_class
  allocated_storage          = 100
  multi_az                   = true
  backup_retention_days      = 14 # point-in-time restore window
  deletion_protection        = true
  performance_insights       = true
  tags                       = local.tags
}

module "redis" {
  source                     = "../../modules/redis"
  name                       = var.name
  vpc_id                     = module.network.vpc_id
  subnet_ids                 = module.network.private_subnet_ids
  allowed_security_group_ids = [module.eks.cluster_security_group_id]
  node_type                  = var.redis_node_type
  replicas                   = 1
  tags                       = local.tags
}

module "msk" {
  source                     = "../../modules/msk"
  name                       = var.name
  vpc_id                     = module.network.vpc_id
  subnet_ids                 = module.network.private_subnet_ids
  allowed_security_group_ids = [module.eks.cluster_security_group_id]
  broker_instance_type       = var.kafka_instance_type
  volume_size_gb             = 200
  tags                       = local.tags
}

module "s3" {
  source      = "../../modules/s3"
  bucket_name = "${var.name}-documents-${data.aws_caller_identity.me.account_id}"
  tags        = local.tags
}

module "ecr" {
  source       = "../../modules/ecr"
  repositories = ["roados-backend", "roados-web"]
  tags         = local.tags
}

module "secrets" {
  source          = "../../modules/secrets"
  name            = var.name
  database_url    = "postgresql+psycopg://${module.rds.username}:${module.rds.password}@${module.rds.endpoint}:${module.rds.port}/roados?sslmode=require"
  redis_url       = module.redis.url
  kafka_bootstrap = module.msk.bootstrap_brokers
  kafka_username  = module.msk.username
  kafka_password  = module.msk.password
  tags            = local.tags
}

module "iam" {
  source              = "../../modules/iam"
  name                = var.name
  github_repository   = var.github_repository
  github_oidc_subject = var.github_oidc_subject
  deploy_branch       = var.deploy_branch
  ecr_repository_arns = module.ecr.repository_arns
  eks_cluster_name    = module.eks.cluster_name
  oidc_provider_arn   = module.eks.oidc_provider_arn
  oidc_issuer         = module.eks.oidc_issuer
  k8s_namespace       = "roados"
  s3_bucket_arn       = module.s3.arn
  secret_arn          = module.secrets.secret_arn
  tags                = local.tags
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/roados/production/app"
  retention_in_days = 90
}
