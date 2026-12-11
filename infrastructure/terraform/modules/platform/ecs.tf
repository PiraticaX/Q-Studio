resource "aws_ecs_cluster" "this" {
  name = local.name
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
  tags = var.tags
}

resource "aws_cloudwatch_log_group" "svc" {
  for_each          = toset(["api", "worker", "web", "migrate", "db-bootstrap"])
  name              = "/qstudio/${local.name}/${each.key}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.app.arn
  tags              = var.tags
}

locals {
  secret = { for k, s in aws_secretsmanager_secret.app : k => s.arn }
  log_cfg = { for k, g in aws_cloudwatch_log_group.svc : k => {
    logDriver = "awslogs"
    options   = { "awslogs-group" = g.name, "awslogs-region" = local.region, "awslogs-stream-prefix" = k }
  } }
  image = { for k, r in aws_ecr_repository.this : k => "${r.repository_url}:${var.image_tag}" }

  common_env = [
    { name = "QSTUDIO_ENV", value = var.environment == "production" ? "production" : "staging" },
    { name = "QSTUDIO_PUBLIC_URL", value = "https://${local.fqdn}" },
    { name = "QSTUDIO_COOKIE_SECURE", value = "true" },
    { name = "QSTUDIO_TRUST_PROXY", value = "true" },
    # Email/password accounts use one-time verification at registration; Google
    # remains an additional sign-in method, not an exclusive production gate.
    { name = "QSTUDIO_GOOGLE_ONLY_AUTH", value = "false" },
    { name = "QSTUDIO_SERVE_WEB", value = "false" },
    { name = "QSTUDIO_STORAGE_BACKEND", value = "s3" },
    { name = "QSTUDIO_S3_BUCKET", value = aws_s3_bucket.objects.id },
    { name = "AWS_REGION", value = local.region },
    { name = "QSTUDIO_EMAIL_BACKEND", value = var.smtp_host == "" ? "console" : "smtp" },
    { name = "QSTUDIO_EMAIL_FROM", value = var.email_from },
    { name = "QSTUDIO_CONTACT_EMAIL", value = "info@qiris.in" },
    { name = "SMTP_HOST", value = var.smtp_host },
    { name = "SMTP_PORT", value = "587" },
    { name = "QSTUDIO_LOG_LEVEL", value = "INFO" },
  ]
  integration_secrets = [for k in ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "ANTHROPIC_API_KEY", "STRIPE_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET", "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"] :
  { name = k, valueFrom = "${local.secret["integrations"]}:${k}::" }]
  smtp_secrets = [
    { name = "SMTP_USER", valueFrom = "${local.secret["smtp"]}:username::" },
    { name = "SMTP_PASSWORD", valueFrom = "${local.secret["smtp"]}:password::" },
  ]
}

# ------------------------------------------------------------------- API
resource "aws_ecs_task_definition" "api" {
  family                   = "${local.name}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.api_cpu
  memory                   = var.api_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.api.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([{
    name         = "api"
    image        = local.image["api"]
    essential    = true
    portMappings = [{ containerPort = 8000, protocol = "tcp" }]
    environment  = local.common_env
    secrets = concat([
      { name = "DATABASE_URL", valueFrom = local.secret["database-url-app"] },
      { name = "QSTUDIO_SECRET_KEY", valueFrom = local.secret["secret-key"] },
    ], local.smtp_secrets, local.integration_secrets)
    logConfiguration = local.log_cfg["api"]
    linuxParameters  = { initProcessEnabled = true, capabilities = { drop = ["ALL"] } }
    user             = "qstudio"
    healthCheck = {
      command  = ["CMD", "python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]
      interval = 30, timeout = 5, retries = 3, startPeriod = 20
    }
  }])
  tags = var.tags
}

resource "aws_ecs_service" "api" {
  name                               = "api"
  cluster                            = aws_ecs_cluster.this.id
  task_definition                    = aws_ecs_task_definition.api.arn
  desired_count                      = var.api_desired
  launch_type                        = "FARGATE"
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  health_check_grace_period_seconds  = 30
  enable_execute_command             = false
  propagate_tags                     = "SERVICE"
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [aws_security_group.api.id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "api"
    container_port   = 8000
  }
  depends_on = [aws_lb_listener_rule.api]
  lifecycle {
    ignore_changes = [desired_count]
  }
  tags = var.tags
}

# ---------------------------------------------------------------- worker
resource "aws_ecs_task_definition" "worker" {
  family                   = "${local.name}-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.worker_cpu
  memory                   = var.worker_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.worker.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([{
    name        = "worker"
    image       = local.image["worker"]
    essential   = true
    environment = concat(local.common_env, [
      { name = "QSTUDIO_SANDBOX_MEMORY_MB", value = tostring(var.sandbox_memory_mb) },
      { name = "QSTUDIO_SANDBOX_CPU_SECONDS", value = "600" },
    ])
    secrets = [
      { name = "WORKER_DATABASE_URL", valueFrom = local.secret["database-url-worker"] },
      { name = "DATABASE_URL", valueFrom = local.secret["database-url-worker"] },
      { name = "QSTUDIO_SECRET_KEY", valueFrom = local.secret["secret-key"] },
    ]
    logConfiguration = local.log_cfg["worker"]
    # Runs as root only to drop each sandboxed job to uid 65534; all other capabilities are dropped.
    linuxParameters = {
      initProcessEnabled = true
      capabilities       = { drop = ["NET_RAW", "MKNOD", "AUDIT_WRITE", "SETFCAP", "SETPCAP", "NET_BIND_SERVICE", "SYS_CHROOT", "FSETID"] }
    }
    stopTimeout = 60
  }])
  tags = var.tags
}

resource "aws_ecs_service" "worker" {
  name            = "worker"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.worker.arn
  desired_count   = var.worker_desired
  launch_type     = "FARGATE"
  propagate_tags  = "SERVICE"
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [aws_security_group.worker.id]
    assign_public_ip = false
  }
  lifecycle {
    ignore_changes = [desired_count]
  }
  tags = var.tags
}

# ------------------------------------------------------------------- web
resource "aws_ecs_task_definition" "web" {
  family                   = "${local.name}-web"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.web.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  container_definitions = jsonencode([{
    name             = "web"
    image            = local.image["web"]
    essential        = true
    portMappings     = [{ containerPort = 8080, protocol = "tcp" }]
    logConfiguration = local.log_cfg["web"]
  }])
  tags = var.tags
}

resource "aws_ecs_service" "web" {
  name                               = "web"
  cluster                            = aws_ecs_cluster.this.id
  task_definition                    = aws_ecs_task_definition.web.arn
  desired_count                      = var.web_desired
  launch_type                        = "FARGATE"
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  propagate_tags                     = "SERVICE"
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [aws_security_group.web.id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.web.arn
    container_name   = "web"
    container_port   = 8080
  }
  depends_on = [aws_lb_listener.https]
  tags       = var.tags
}

# ------------------------------------------------- one-off tasks (run-task)
resource "aws_ecs_task_definition" "migrate" {
  family                   = "${local.name}-migrate"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.api.arn
  container_definitions = jsonencode([{
    name             = "migrate"
    image            = local.image["api"]
    essential        = true
    command          = ["python", "-m", "qstudio_api.db.migrate", "up"]
    secrets          = [{ name = "MIGRATION_DATABASE_URL", valueFrom = local.secret["database-url-owner"] }]
    logConfiguration = local.log_cfg["migrate"]
  }])
  tags = var.tags
}

resource "aws_ecs_task_definition" "db_bootstrap" {
  family                   = "${local.name}-db-bootstrap"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.api.arn
  container_definitions = jsonencode([{
    name      = "db-bootstrap"
    image     = local.image["api"]
    essential = true
    command   = ["python", "-m", "qstudio_api.db.bootstrap"]
    secrets = [
      { name = "MASTER_DATABASE_URL", valueFrom = local.secret["db-master"] },
      { name = "QSTUDIO_DB_OWNER_PASSWORD", valueFrom = "${local.secret["db-role-passwords"]}:owner::" },
      { name = "QSTUDIO_DB_APP_PASSWORD", valueFrom = "${local.secret["db-role-passwords"]}:app::" },
      { name = "QSTUDIO_DB_WORKER_PASSWORD", valueFrom = "${local.secret["db-role-passwords"]}:worker::" },
    ]
    logConfiguration = local.log_cfg["db-bootstrap"]
  }])
  tags = var.tags
}

# ---------------------------------------------------------- auto-scaling
resource "aws_appautoscaling_target" "svc" {
  for_each           = { api = [var.api_desired, var.api_max], worker = [var.worker_desired, var.worker_max] }
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.this.name}/${each.key}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = each.value[0]
  max_capacity       = each.value[1]
  depends_on         = [aws_ecs_service.api, aws_ecs_service.worker]
}

resource "aws_appautoscaling_policy" "cpu" {
  for_each           = aws_appautoscaling_target.svc
  name               = "${local.name}-${each.key}-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = each.value.service_namespace
  resource_id        = each.value.resource_id
  scalable_dimension = each.value.scalable_dimension
  target_tracking_scaling_policy_configuration {
    target_value       = each.key == "worker" ? 70 : 60
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}
