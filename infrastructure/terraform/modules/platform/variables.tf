variable "name" {
  description = "Resource name prefix, e.g. qstudio-prod"
  type        = string
}
variable "environment" {
  description = "dev | staging | production"
  type        = string
}
variable "tags" {
  type    = map(string)
  default = {}
}
variable "vpc_id" { type = string }
variable "vpc_cidr" { type = string }
variable "public_subnet_ids" { type = list(string) }
variable "private_subnet_ids" { type = list(string) }

variable "domain_name" {
  description = "Public host name for the application, e.g. studio.example.com"
  type        = string
}
variable "hosted_zone_name" {
  description = "Route 53 public hosted zone that contains domain_name, e.g. example.com"
  type        = string
}

variable "image_tag" {
  description = "Container image tag deployed to ECS (git SHA or semantic version)"
  type        = string
}

# Database
variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}
variable "db_allocated_storage" {
  type    = number
  default = 20
}
variable "db_max_allocated_storage" {
  type    = number
  default = 100
}
variable "db_multi_az" {
  type    = bool
  default = false
}
variable "db_backup_retention_days" {
  type    = number
  default = 7
}
variable "db_deletion_protection" {
  type    = bool
  default = true
}

# Compute sizing
variable "api_cpu" {
  type    = number
  default = 512
}
variable "api_memory" {
  type    = number
  default = 1024
}
variable "api_desired" {
  type    = number
  default = 1
}
variable "api_max" {
  type    = number
  default = 4
}
variable "worker_cpu" {
  type    = number
  default = 1024
}
variable "worker_memory" {
  type    = number
  default = 4096
}
variable "worker_desired" {
  type    = number
  default = 1
}
variable "worker_max" {
  type    = number
  default = 4
}
variable "web_desired" {
  type    = number
  default = 1
}
variable "log_retention_days" {
  type    = number
  default = 30
}

# Application configuration (non-secret)
variable "email_from" {
  type    = string
  default = "Q-Studio <no-reply@example.com>"
}
variable "smtp_host" {
  description = "SMTP host, e.g. email-smtp.ap-south-1.amazonaws.com (Amazon SES). Empty = console backend (not allowed in production)."
  type        = string
  default     = ""
}
variable "alarm_email" {
  description = "Email address subscribed to CloudWatch alarm notifications (confirmation required)"
  type        = string
  default     = ""
}
variable "waf_rate_limit" {
  description = "Requests per 5 minutes per client IP before WAF blocks"
  type        = number
  default     = 2000
}
variable "sandbox_memory_mb" {
  type    = number
  default = 2048
}

variable "provider_assume_role_arns" {
  description = "IAM role ARNs (e.g. Amazon Braket execution roles) the worker may assume. Empty = none."
  type        = list(string)
  default     = []
}
