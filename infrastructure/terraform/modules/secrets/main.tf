# Application secret in AWS Secrets Manager; synced into the cluster as Secret "roados-secrets" (see deployment guide).
variable "name" { type = string }
variable "database_url" {
  type      = string
  sensitive = true
}
variable "redis_url" {
  type      = string
  sensitive = true
}
variable "kafka_bootstrap" {
  type        = string
  default     = ""
  description = "Amazon MSK SASL/SCRAM bootstrap brokers; empty = in-cluster Redpanda (staging)."
}
variable "kafka_username" {
  type    = string
  default = ""
}
variable "kafka_password" {
  type      = string
  default   = ""
  sensitive = true
}
variable "tags" { type = map(string) }

resource "random_password" "jwt" {
  length  = 64
  special = false
}

resource "aws_secretsmanager_secret" "this" {
  name                    = "${var.name}/app"
  recovery_window_in_days = 7
  tags                    = var.tags
}

resource "aws_secretsmanager_secret_version" "this" {
  secret_id = aws_secretsmanager_secret.this.id
  secret_string = jsonencode(merge({
    DATABASE_URL = var.database_url
    REDIS_URL    = var.redis_url
    JWT_SECRET   = random_password.jwt.result
    }, var.kafka_bootstrap == "" ? {} : {
    # Amazon MSK over TLS + SASL/SCRAM (see modules/msk)
    KAFKA_BOOTSTRAP_SERVERS = var.kafka_bootstrap
    KAFKA_SASL_USERNAME     = var.kafka_username
    KAFKA_SASL_PASSWORD     = var.kafka_password
  }))
}

output "secret_arn" { value = aws_secretsmanager_secret.this.arn }
output "secret_name" { value = aws_secretsmanager_secret.this.name }
