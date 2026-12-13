output "vpc_id" {
  description = "VPC identifier for HeatCheck reference deployment."
  value       = aws_vpc.main.id
}

output "ecs_cluster_name" {
  description = "ECS Fargate cluster name."
  value       = aws_ecs_cluster.main.name
}

output "rds_endpoint" {
  description = "RDS PostgreSQL 16 private endpoint."
  value       = aws_db_instance.postgres.endpoint
}

output "redis_primary_endpoint" {
  description = "ElastiCache Redis 7 TLS primary endpoint."
  value       = aws_elasticache_replication_group.redis.primary_endpoint_address
}
