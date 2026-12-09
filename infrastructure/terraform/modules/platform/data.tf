# ---------------------------------------------------------------- PostgreSQL
resource "random_password" "db" {
  for_each         = toset(["master", "owner", "app", "worker"])
  length           = 32
  special          = true
  override_special = "-_~."
}

resource "aws_db_subnet_group" "this" {
  name       = "${local.name}-db"
  subnet_ids = var.private_subnet_ids
  tags       = var.tags
}

resource "aws_db_parameter_group" "this" {
  name   = "${local.name}-pg16"
  family = "postgres16"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }
  tags = var.tags
}

resource "aws_db_instance" "this" {
  identifier                      = "${local.name}-db"
  engine                          = "postgres"
  engine_version                  = "16"
  instance_class                  = var.db_instance_class
  allocated_storage               = var.db_allocated_storage
  max_allocated_storage           = var.db_max_allocated_storage
  storage_type                    = "gp3"
  storage_encrypted               = true
  kms_key_id                      = aws_kms_key.app.arn
  db_name                         = "postgres"
  username                        = "qstudio_master"
  password                        = random_password.db["master"].result
  db_subnet_group_name            = aws_db_subnet_group.this.name
  vpc_security_group_ids          = [aws_security_group.db.id]
  parameter_group_name            = aws_db_parameter_group.this.name
  publicly_accessible             = false
  multi_az                        = var.db_multi_az
  backup_retention_period         = var.db_backup_retention_days
  backup_window                   = "18:00-19:00"
  maintenance_window              = "sun:19:30-sun:20:30"
  copy_tags_to_snapshot           = true
  deletion_protection             = var.db_deletion_protection
  skip_final_snapshot             = false
  final_snapshot_identifier       = "${local.name}-db-final"
  performance_insights_enabled    = true
  performance_insights_kms_key_id = aws_kms_key.app.arn
  enabled_cloudwatch_logs_exports = ["postgresql"]
  auto_minor_version_upgrade      = true
  apply_immediately               = false
  tags                            = var.tags
}

locals {
  db_host = aws_db_instance.this.address
  dsn     = { for r in ["owner", "app", "worker"] : r => "postgresql://qstudio_${r}:${random_password.db[r].result}@${local.db_host}:5432/qstudio?sslmode=require" }
}

# ----------------------------------------------------------------- S3 objects
resource "aws_s3_bucket" "objects" {
  bucket = "${local.name}-objects-${local.account}"
  tags   = var.tags
}

resource "aws_s3_bucket_public_access_block" "objects" {
  bucket                  = aws_s3_bucket.objects.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "objects" {
  bucket = aws_s3_bucket.objects.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "objects" {
  bucket = aws_s3_bucket.objects.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.app.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_ownership_controls" "objects" {
  bucket = aws_s3_bucket.objects.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "objects" {
  bucket = aws_s3_bucket.objects.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

resource "aws_s3_bucket_policy" "objects" {
  bucket = aws_s3_bucket.objects.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.objects.arn, "${aws_s3_bucket.objects.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# ------------------------------------------------------------ Secrets Manager
resource "random_id" "secret_key" {
  byte_length = 32
}

resource "aws_secretsmanager_secret" "app" {
  for_each   = toset(["database-url-app", "database-url-worker", "database-url-owner", "db-master", "db-role-passwords", "secret-key", "smtp", "integrations"])
  name       = "${local.name}/${each.key}"
  kms_key_id = aws_kms_key.app.arn
  tags       = var.tags
}

resource "aws_secretsmanager_secret_version" "dsn" {
  for_each      = { app = "database-url-app", worker = "database-url-worker", owner = "database-url-owner" }
  secret_id     = aws_secretsmanager_secret.app[each.value].id
  secret_string = local.dsn[each.key]
}

resource "aws_secretsmanager_secret_version" "master" {
  secret_id     = aws_secretsmanager_secret.app["db-master"].id
  secret_string = "postgresql://qstudio_master:${random_password.db["master"].result}@${local.db_host}:5432/postgres?sslmode=require"
}

resource "aws_secretsmanager_secret_version" "role_passwords" {
  secret_id = aws_secretsmanager_secret.app["db-role-passwords"].id
  secret_string = jsonencode({
    owner  = random_password.db["owner"].result
    app    = random_password.db["app"].result
    worker = random_password.db["worker"].result
  })
}

resource "aws_secretsmanager_secret_version" "secret_key" {
  secret_id     = aws_secretsmanager_secret.app["secret-key"].id
  secret_string = random_id.secret_key.b64_std
}

# SMTP and third-party integration secrets are filled in by an operator (see AWS_DEPLOYMENT.md);
# placeholders keep the task definitions valid. Terraform ignores later manual changes.
resource "aws_secretsmanager_secret_version" "smtp" {
  secret_id     = aws_secretsmanager_secret.app["smtp"].id
  secret_string = jsonencode({ username = "", password = "" })
  lifecycle {
    ignore_changes = [secret_string]
  }
}

resource "aws_secretsmanager_secret_version" "integrations" {
  secret_id = aws_secretsmanager_secret.app["integrations"].id
  secret_string = jsonencode({
    GOOGLE_CLIENT_ID = "", GOOGLE_CLIENT_SECRET = "", ANTHROPIC_API_KEY = "", STRIPE_SECRET_KEY = "",
    STRIPE_WEBHOOK_SECRET = "", RAZORPAY_KEY_ID = "", RAZORPAY_KEY_SECRET = "", RAZORPAY_WEBHOOK_SECRET = ""
  })
  lifecycle {
    ignore_changes = [secret_string]
  }
}
