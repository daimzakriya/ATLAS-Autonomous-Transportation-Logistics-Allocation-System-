# Amazon MSK (managed Kafka) for the ATLAS event bus and GPS stream.
# Clients connect with TLS + SASL/SCRAM-SHA-512 on port 9096; the SCRAM credentials live in Secrets Manager
# (MSK requires a secret named AmazonMSK_* encrypted with a customer-managed KMS key).
variable "name" { type = string }
variable "vpc_id" { type = string }
variable "subnet_ids" {
  type        = list(string)
  description = "One private subnet per AZ; broker count must be a multiple of this list's length."
}
variable "allowed_security_group_ids" { type = list(string) }
variable "kafka_version" {
  type    = string
  default = "3.6.0"
}
variable "broker_instance_type" {
  type    = string
  default = "kafka.t3.small"
}
variable "brokers_per_az" {
  type    = number
  default = 1
}
variable "volume_size_gb" {
  type    = number
  default = 50
}
variable "log_retention_hours" {
  type    = number
  default = 168
}
variable "tags" { type = map(string) }

locals {
  brokers            = length(var.subnet_ids) * var.brokers_per_az
  replication_factor = min(3, local.brokers)
  # tolerate one broker down for writes when there are 3+ replicas
  min_insync = local.replication_factor >= 3 ? 2 : 1
}

resource "aws_security_group" "msk" {
  name_prefix = "${var.name}-msk-"
  description = "ATLAS MSK brokers"
  vpc_id      = var.vpc_id
  tags        = var.tags
  lifecycle { create_before_destroy = true }
}

resource "aws_vpc_security_group_ingress_rule" "clients" {
  for_each                     = { for i, id in var.allowed_security_group_ids : tostring(i) => id } # static keys: IDs are unknown until apply
  security_group_id            = aws_security_group.msk.id
  referenced_security_group_id = each.value
  ip_protocol                  = "tcp"
  from_port                    = 9096
  to_port                      = 9096
  description                  = "Kafka TLS + SASL/SCRAM from the cluster"
}

resource "aws_kms_key" "scram" {
  description             = "${var.name} MSK SCRAM credentials"
  deletion_window_in_days = 7
  enable_key_rotation     = true
  tags                    = var.tags
}

resource "random_password" "kafka" {
  length  = 40
  special = false
}

resource "aws_secretsmanager_secret" "scram" {
  name                    = "AmazonMSK_${var.name}_app"
  kms_key_id              = aws_kms_key.scram.arn
  recovery_window_in_days = 7
  tags                    = var.tags
}

resource "aws_secretsmanager_secret_version" "scram" {
  secret_id     = aws_secretsmanager_secret.scram.id
  secret_string = jsonencode({ username = "roados", password = random_password.kafka.result })
}

resource "aws_msk_configuration" "this" {
  name              = "${var.name}-kafka"
  kafka_versions    = [var.kafka_version]
  server_properties = <<-PROPS
    auto.create.topics.enable=false
    default.replication.factor=${local.replication_factor}
    min.insync.replicas=${local.min_insync}
    num.partitions=3
    log.retention.hours=${var.log_retention_hours}
    unclean.leader.election.enable=false
  PROPS
}

resource "aws_cloudwatch_log_group" "msk" {
  name              = "/roados/${var.name}/msk"
  retention_in_days = 7
  tags              = var.tags
}

resource "aws_msk_cluster" "this" {
  cluster_name           = var.name
  kafka_version          = var.kafka_version
  number_of_broker_nodes = local.brokers

  broker_node_group_info {
    instance_type   = var.broker_instance_type
    client_subnets  = var.subnet_ids
    security_groups = [aws_security_group.msk.id]
    storage_info {
      ebs_storage_info { volume_size = var.volume_size_gb }
    }
  }

  client_authentication {
    sasl { scram = true }
    unauthenticated = false
  }

  encryption_info {
    encryption_in_transit {
      client_broker = "TLS"
      in_cluster    = true
    }
  }

  configuration_info {
    arn      = aws_msk_configuration.this.arn
    revision = aws_msk_configuration.this.latest_revision
  }

  logging_info {
    broker_logs {
      cloudwatch_logs {
        enabled   = true
        log_group = aws_cloudwatch_log_group.msk.name
      }
    }
  }

  tags = var.tags
}

resource "aws_msk_scram_secret_association" "this" {
  cluster_arn     = aws_msk_cluster.this.arn
  secret_arn_list = [aws_secretsmanager_secret.scram.arn]
  depends_on      = [aws_secretsmanager_secret_version.scram]
}

output "bootstrap_brokers" { value = aws_msk_cluster.this.bootstrap_brokers_sasl_scram }
output "username" { value = "roados" }
output "password" {
  value     = random_password.kafka.result
  sensitive = true
}
output "replication_factor" { value = local.replication_factor }
