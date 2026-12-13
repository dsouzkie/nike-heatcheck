# Data tier: RDS PostgreSQL 16 + ElastiCache Redis 7 in private subnets.
# Messaging note (ADR-0029): Production deployments can attach Amazon MSK Serverless
# or a self-managed Redpanda cluster in the private subnets for heatcheck.flags.v1.

resource "aws_db_subnet_group" "postgres" {
  name       = "heatcheck-${var.environment}-db-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "postgres" {
  identifier                  = "heatcheck-${var.environment}-pg"
  engine                      = "postgres"
  engine_version              = "16.4"
  instance_class              = "db.t4g.micro"
  allocated_storage           = 20
  max_allocated_storage       = 100
  db_name                     = "heatcheck"
  username                    = var.db_username
  manage_master_user_password = true
  db_subnet_group_name        = aws_db_subnet_group.postgres.name
  vpc_security_group_ids      = [aws_security_group.data_tier.id]
  publicly_accessible         = false
  storage_encrypted           = true
  backup_retention_period     = 7
  deletion_protection         = true
  skip_final_snapshot         = false
  final_snapshot_identifier   = "heatcheck-${var.environment}-pg-final"
  multi_az                    = true
}

resource "aws_elasticache_subnet_group" "redis" {
  name       = "heatcheck-${var.environment}-redis-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "redis" {
  replication_group_id       = "heatcheck-${var.environment}-redis"
  description                = "HeatCheck Redis 7 cache and sliding-window rate limiter"
  engine                     = "redis"
  engine_version             = "7.1"
  node_type                  = "cache.t4g.micro"
  num_cache_clusters         = 2
  automatic_failover_enabled = true
  subnet_group_name          = aws_elasticache_subnet_group.redis.name
  security_group_ids         = [aws_security_group.data_tier.id]
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
}
