output "api_gateway_endpoint" {
  description = "Base URL of the API Gateway HTTP API"
  value       = aws_apigatewayv2_stage.default.invoke_url
}

output "s3_bucket_name" {
  description = "Name of the S3 bucket storing runbooks and the search index"
  value       = aws_s3_bucket.storage.id
}

output "ingest_lambda_arn" {
  description = "ARN of the Ingest Lambda function"
  value       = aws_lambda_function.ingest.arn
}

output "ask_lambda_arn" {
  description = "ARN of the Ask Lambda function"
  value       = aws_lambda_function.ask.arn
}

output "ecr_repository_url" {
  description = "URL of the ECR repository for sovereign container images"
  value       = aws_ecr_repository.ask_repo.repository_url
}

output "ops_agent_sns_topic_arn" {
  description = "ARN of the optional AWS Ops Agent alerts SNS topic (null when enable_ops_agent = false)"
  value       = var.enable_ops_agent ? aws_sns_topic.ops_agent_alerts[0].arn : null
}
