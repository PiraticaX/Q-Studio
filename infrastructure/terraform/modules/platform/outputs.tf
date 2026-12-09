output "app_url" { value = "https://${local.fqdn}" }
output "alb_dns_name" { value = aws_lb.this.dns_name }
output "ecr_repositories" { value = { for k, r in aws_ecr_repository.this : k => r.repository_url } }
output "ecs_cluster" { value = aws_ecs_cluster.this.name }
output "private_subnet_ids" { value = var.private_subnet_ids }
output "api_security_group_id" { value = aws_security_group.api.id }
output "worker_security_group_id" { value = aws_security_group.worker.id }
output "migrate_task_definition" { value = aws_ecs_task_definition.migrate.family }
output "db_bootstrap_task_definition" { value = aws_ecs_task_definition.db_bootstrap.family }
output "rds_endpoint" { value = aws_db_instance.this.address }
output "objects_bucket" { value = aws_s3_bucket.objects.id }
output "secret_arns" { value = { for k, s in aws_secretsmanager_secret.app : k => s.arn } }
output "alarm_topic_arn" { value = aws_sns_topic.alarms.arn }
output "worker_task_role_arn" { value = aws_iam_role.worker.arn }
