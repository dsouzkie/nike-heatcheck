variable "aws_region" {
  description = "AWS region for the HeatCheck reference architecture (validated, not deployed)."
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "staging"
}

variable "vpc_cidr" {
  description = "CIDR block for the HeatCheck VPC."
  type        = string
  default     = "10.42.0.0/16"
}

variable "availability_zones" {
  description = "Two availability zones for high-availability private/public subnets."
  type        = list(string)
  default     = ["ap-south-1a", "ap-south-1b"]
}

variable "db_username" {
  description = "Master username for RDS PostgreSQL 16 (password managed by AWS Secrets Manager)."
  type        = string
  default     = "heatcheck_admin"
}

variable "core_api_image" {
  description = "Container image URI for core-api."
  type        = string
  default     = "ghcr.io/dsouzkie/heatcheck-core-api:0.1.0"
}

variable "ml_service_image" {
  description = "Container image URI for ml-service."
  type        = string
  default     = "ghcr.io/dsouzkie/heatcheck-ml-service:0.1.0"
}

variable "web_image" {
  description = "Container image URI for web."
  type        = string
  default     = "ghcr.io/dsouzkie/heatcheck-web:0.1.0"
}
