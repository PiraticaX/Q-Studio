terraform {
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.80" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  name    = var.name                       # e.g. qstudio-prod
  account = data.aws_caller_identity.current.account_id
  region  = data.aws_region.current.name
  fqdn    = var.domain_name
}
