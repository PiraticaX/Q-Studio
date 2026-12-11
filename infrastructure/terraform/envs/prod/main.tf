# Q-Studio — production environment.
#   terraform init -backend-config=backend.hcl
#   terraform plan -var-file=terraform.tfvars -var="image_tag=<git-sha>"
terraform {
  required_version = ">= 1.6"
  backend "s3" {}
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.80" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = local.tags
  }
}

locals {
  name = "qstudio-prod"
  tags = {
    Application = "q-studio"
    Environment = "production"
    Owner       = var.owner_tag
    ManagedBy   = "terraform"
  }
}

module "network" {
  source             = "../../modules/network"
  name               = local.name
  region             = var.region
  cidr               = var.vpc_cidr
  az_count           = 3
  single_nat_gateway = false
  flow_logs          = true
  tags               = local.tags
}

module "platform" {
  source                   = "../../modules/platform"
  name                     = local.name
  environment              = "production"
  tags                     = local.tags
  vpc_id                   = module.network.vpc_id
  vpc_cidr                 = module.network.vpc_cidr
  public_subnet_ids        = module.network.public_subnet_ids
  private_subnet_ids       = module.network.private_subnet_ids
  domain_name              = var.domain_name
  hosted_zone_name         = var.hosted_zone_name
  image_tag                = var.image_tag
  db_instance_class        = "db.m7g.large"
  db_multi_az              = true
  db_deletion_protection   = true
  db_backup_retention_days = 14
  api_desired              = 2
  api_max                  = 8
  worker_desired           = 2
  worker_max               = 10
  worker_cpu               = 2048
  worker_memory            = 8192
  web_desired              = 2
  log_retention_days       = 90
  email_from               = var.email_from
  smtp_host                = var.smtp_host
  alarm_email              = var.alarm_email

  provider_assume_role_arns = var.provider_assume_role_arns
}

variable "region" {
  type    = string
  default = "ap-south-1"
}
variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}
variable "domain_name" { type = string }
variable "hosted_zone_name" { type = string }
variable "image_tag" { type = string }
variable "owner_tag" {
  type    = string
  default = "qiris"
}
variable "email_from" {
  type    = string
  default = "Q-Studio <no-reply@example.com>"
}
variable "smtp_host" {
  type    = string
  default = ""
}
variable "provider_assume_role_arns" {
  type    = list(string)
  # The production worker may assume the customer-owned Braket role after
  # validating its ExternalId. Override this per account when deploying a
  # different AWS account or role name.
  default = ["arn:aws:iam::637423207473:role/QStudioBraketExecution"]
}
variable "alarm_email" {
  type    = string
  default = ""
}

output "app_url" { value = module.platform.app_url }
output "ecr_repositories" { value = module.platform.ecr_repositories }
output "ecs_cluster" { value = module.platform.ecs_cluster }
output "private_subnet_ids" { value = module.network.private_subnet_ids }
output "api_security_group_id" { value = module.platform.api_security_group_id }
output "migrate_task_definition" { value = module.platform.migrate_task_definition }
output "db_bootstrap_task_definition" { value = module.platform.db_bootstrap_task_definition }
output "rds_endpoint" { value = module.platform.rds_endpoint }
output "objects_bucket" { value = module.platform.objects_bucket }
output "secret_arns" { value = module.platform.secret_arns }
output "worker_task_role_arn" { value = module.platform.worker_task_role_arn }
