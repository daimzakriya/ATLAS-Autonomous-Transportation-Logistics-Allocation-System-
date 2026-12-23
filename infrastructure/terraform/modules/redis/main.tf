variable "name" { type = string }
variable "vpc_id" { type = string }
variable "subnet_ids" { type = list(string) }
variable "allowed_security_group_ids" { type = list(string) }
variable "node_type" { type = string }
variable "replicas" {
  type        = number
  default     = 0
  description = "Read replicas in other AZs; > 0 enables automatic failover (production)."
}
variable "tags" { type = map(string) }

resource "aws_elasticache_subnet_group" "this" {
  name       = var.name
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "redis" {
  name        = "${var.name}-redis"
  description = "RoadOS Redis - from EKS only" # original name kept: changing a security group description forces replacement
  vpc_id      = var.vpc_id
  tags        = var.tags
}

resource "aws_vpc_security_group_ingress_rule" "from_eks" {
  for_each                     = { for i, id in var.allowed_security_group_ids : tostring(i) => id } # static keys: IDs are unknown until apply
  security_group_id            = aws_security_group.redis.id
  referenced_security_group_id = each.value
  from_port                    = 6379
  to_port                      = 6379
  ip_protocol                  = "tcp"
}

resource "aws_elasticache_replication_group" "this" {
  replication_group_id       = var.name
  description                = "ATLAS cache (latest vehicle positions, rate limits, route cache)"
  engine                     = "redis"
  engine_version             = "7.1"
  node_type                  = var.node_type
  num_cache_clusters         = 1 + var.replicas
  port                       = 6379
  subnet_group_name          = aws_elasticache_subnet_group.this.name
  security_group_ids         = [aws_security_group.redis.id]
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  automatic_failover_enabled = var.replicas > 0
  multi_az_enabled           = var.replicas > 0
  snapshot_retention_limit   = var.replicas > 0 ? 7 : 0
  tags                       = var.tags
}

output "url" { value = "rediss://${aws_elasticache_replication_group.this.primary_endpoint_address}:6379/0" }
