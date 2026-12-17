output "cluster_name" { value = module.eks.cluster_name }
output "ecr_repositories" { value = module.ecr.repository_urls }
output "documents_bucket" { value = module.s3.bucket }
output "app_role_arn" { value = module.iam.app_role_arn }
output "github_deploy_role_arn" { value = module.iam.deploy_role_arn }
output "app_secret_name" { value = module.secrets.secret_name }
output "kubeconfig_command" { value = "aws eks update-kubeconfig --region ${var.region} --name ${module.eks.cluster_name}" }
output "kafka_bootstrap" { value = var.enable_msk ? module.msk[0].bootstrap_brokers : "in-cluster redpanda" }
