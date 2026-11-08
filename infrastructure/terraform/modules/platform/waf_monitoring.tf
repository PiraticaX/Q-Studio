# ------------------------------------------------------------------- WAF
resource "aws_wafv2_web_acl" "this" {
  name  = "${local.name}-waf"
  scope = "REGIONAL"
  default_action {
    allow {}
  }
  rule {
    name     = "rate-limit-per-ip"
    priority = 1
    action {
      block {}
    }
    statement {
      rate_based_statement {
        limit              = var.waf_rate_limit
        aggregate_key_type = "IP"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "rate-limit"
      sampled_requests_enabled   = true
    }
  }
  rule {
    name     = "aws-common"
    priority = 2
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesCommonRuleSet"
        # Source uploads, imports and JSON circuits exceed the default 8 KB body inspection rule.
        rule_action_override {
          name = "SizeRestrictions_BODY"
          action_to_use {
            count {}
          }
        }
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "aws-common"
      sampled_requests_enabled   = true
    }
  }
  rule {
    name     = "aws-known-bad-inputs"
    priority = 3
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "known-bad-inputs"
      sampled_requests_enabled   = true
    }
  }
  rule {
    name     = "aws-ip-reputation"
    priority = 4
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesAmazonIpReputationList"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "ip-reputation"
      sampled_requests_enabled   = true
    }
  }
  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${local.name}-waf"
    sampled_requests_enabled   = true
  }
  tags = var.tags
}

resource "aws_wafv2_web_acl_association" "alb" {
  resource_arn = aws_lb.this.arn
  web_acl_arn  = aws_wafv2_web_acl.this.arn
}

# ------------------------------------------------------------- monitoring
resource "aws_sns_topic" "alarms" {
  name              = "${local.name}-alarms"
  kms_master_key_id = "alias/aws/sns"
  tags              = var.tags
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

locals {
  alarms = {
    alb_5xx = { ns = "AWS/ApplicationELB", metric = "HTTPCode_Target_5XX_Count", stat = "Sum", threshold = 10, cmp = "GreaterThanThreshold",
      dims = { LoadBalancer = aws_lb.this.arn_suffix }, desc = "API/web returned more than 10 5xx responses in 5 minutes" }
    api_unhealthy = { ns = "AWS/ApplicationELB", metric = "UnHealthyHostCount", stat = "Maximum", threshold = 0, cmp = "GreaterThanThreshold",
      dims = { LoadBalancer = aws_lb.this.arn_suffix, TargetGroup = aws_lb_target_group.api.arn_suffix }, desc = "Unhealthy API targets" }
    api_latency = { ns = "AWS/ApplicationELB", metric = "TargetResponseTime", stat = "Average", threshold = 2, cmp = "GreaterThanThreshold",
      dims = { LoadBalancer = aws_lb.this.arn_suffix, TargetGroup = aws_lb_target_group.api.arn_suffix }, desc = "Average API latency above 2 s" }
    db_cpu = { ns = "AWS/RDS", metric = "CPUUtilization", stat = "Average", threshold = 80, cmp = "GreaterThanThreshold",
      dims = { DBInstanceIdentifier = aws_db_instance.this.identifier }, desc = "RDS CPU above 80%" }
    db_storage = { ns = "AWS/RDS", metric = "FreeStorageSpace", stat = "Minimum", threshold = 2147483648, cmp = "LessThanThreshold",
      dims = { DBInstanceIdentifier = aws_db_instance.this.identifier }, desc = "RDS free storage below 2 GiB" }
    worker_cpu = { ns = "AWS/ECS", metric = "CPUUtilization", stat = "Average", threshold = 90, cmp = "GreaterThanThreshold",
      dims = { ClusterName = aws_ecs_cluster.this.name, ServiceName = "worker" }, desc = "Worker CPU above 90% (queue backlog likely)" }
  }
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each            = local.alarms
  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = each.value.desc
  namespace           = each.value.ns
  metric_name         = each.value.metric
  statistic           = each.value.stat
  period              = 300
  evaluation_periods  = 2
  threshold           = each.value.threshold
  comparison_operator = each.value.cmp
  dimensions          = each.value.dims
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

resource "aws_cloudwatch_dashboard" "this" {
  dashboard_name = local.name
  dashboard_body = jsonencode({
    widgets = [
      { type = "metric", width = 12, height = 6, properties = { title = "ALB requests and 5xx", region = local.region, stat = "Sum", period = 300,
        metrics = [["AWS/ApplicationELB", "RequestCount", "LoadBalancer", aws_lb.this.arn_suffix], [".", "HTTPCode_Target_5XX_Count", ".", "."]] } },
      { type = "metric", width = 12, height = 6, properties = { title = "ECS CPU", region = local.region, stat = "Average", period = 300,
        metrics = [["AWS/ECS", "CPUUtilization", "ClusterName", aws_ecs_cluster.this.name, "ServiceName", "api"], ["...", "worker"], ["...", "web"]] } },
      { type = "metric", width = 12, height = 6, properties = { title = "RDS", region = local.region, stat = "Average", period = 300,
        metrics = [["AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", aws_db_instance.this.identifier], [".", "DatabaseConnections", ".", "."]] } },
    ]
  })
}
