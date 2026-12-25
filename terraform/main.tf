# Retrieve AWS Caller Identity for account ID interpolation
data "aws_caller_identity" "current" {}

# Generate random suffix for unique S3 bucket name
resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

locals {
  bucket_name = "${var.project_name}-storage-${random_string.suffix.result}"

  # A cross-region inference profile ID is a geography prefix plus the model ID,
  # e.g. apac.amazon.nova-micro-v1:0. Calling one needs access to the profile and
  # to the same model in every region it can route to.
  geo_prefix = "/^(global|us-gov|us|eu|apac|jp|au|ca)\\./"

  bedrock_resources = {
    for name, id in { embedding = var.embedding_model_id, llm = var.llm_model_id } :
    name => replace(id, local.geo_prefix, "") == id ? [
      "arn:aws:bedrock:${var.aws_region}::foundation-model/${id}"
      ] : [
      "arn:aws:bedrock:${var.aws_region}:${data.aws_caller_identity.current.account_id}:inference-profile/${id}",
      "arn:aws:bedrock:*::foundation-model/${replace(id, local.geo_prefix, "")}"
    ]
  }

  # Mirrors get_embedding_provider() in src/embeddings.py
  uses_local = contains(["local", "fastembed"], lower(var.embedding_provider))
  uses_mock  = !local.uses_local && (lower(var.embedding_provider) == "mock" || contains(["true", "1", "yes"], lower(var.use_mock_bedrock)))
  uses_titan = !local.uses_local && !local.uses_mock

  # Empty when neither is set. The precondition on the ask function rejects that.
  ask_image_uri = var.lambda_image_digest != "" ? "${aws_ecr_repository.ask_repo.repository_url}@${var.lambda_image_digest}" : var.lambda_image_uri
}

# ---------------------------------------------------------------------------
# S3 Storage (Runbooks & Search Index)
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "storage" {
  bucket        = local.bucket_name
  force_destroy = var.force_destroy_bucket
}

resource "aws_s3_bucket_public_access_block" "storage_block" {
  bucket = aws_s3_bucket.storage.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "storage_crypto" {
  bucket = aws_s3_bucket.storage.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# CloudWatch Log Groups (7-Day Retention for Cost Containment)
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "ingest_logs" {
  name              = "/aws/lambda/${var.project_name}-ingest"
  retention_in_days = 7
}

resource "aws_cloudwatch_log_group" "ask_logs" {
  name              = "/aws/lambda/${var.project_name}-ask"
  retention_in_days = 7
}

# ---------------------------------------------------------------------------
# IAM Roles & Policies (Separated Least-Privilege per Lambda)
# ---------------------------------------------------------------------------
# Ingest Role: logs only. The function refuses every request, so it needs no data access
resource "aws_iam_role" "lambda_ingest_exec" {
  name = "${var.project_name}-lambda-ingest-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
      }
    ]
  })
}

resource "aws_iam_policy" "lambda_ingest_policy" {
  name        = "${var.project_name}-ingest-policy"
  description = "Scoped permissions for S3 write, Bedrock embeddings, and CloudWatch logs" # Changing this text would replace the policy

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "CloudWatchLogsIngest"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "${aws_cloudwatch_log_group.ingest_logs.arn}:*"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_ingest_policy_attach" {
  role       = aws_iam_role.lambda_ingest_exec.name
  policy_arn = aws_iam_policy.lambda_ingest_policy.arn
}

# Ask Role: Read-ONLY access to the index and Bedrock InvokeModel
resource "aws_iam_role" "lambda_ask_exec" {
  name = "${var.project_name}-lambda-ask-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
      }
    ]
  })
}

resource "aws_iam_policy" "lambda_ask_policy" {
  name        = "${var.project_name}-ask-policy"
  description = "Read-only permissions for S3 faiss_index, Bedrock models, and CloudWatch logs"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "S3BucketListScoped"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [aws_s3_bucket.storage.arn]
        Condition = {
          StringLike = {
            "s3:prefix" = ["faiss_index/*", "faiss_index"]
          }
        }
      },
      {
        Sid      = "S3IndexReadOnly"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = ["${aws_s3_bucket.storage.arn}/faiss_index/*"]
      },
      {
        Sid      = "BedrockRuntimeAccess"
        Effect   = "Allow"
        Action   = ["bedrock:InvokeModel"]
        Resource = distinct(concat(local.bedrock_resources.embedding, local.bedrock_resources.llm))
      },
      {
        Sid    = "CloudWatchLogsAsk"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "${aws_cloudwatch_log_group.ask_logs.arn}:*"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_ask_policy_attach" {
  role       = aws_iam_role.lambda_ask_exec.name
  policy_arn = aws_iam_policy.lambda_ask_policy.arn
}

# ---------------------------------------------------------------------------
# Lambda Functions
# ---------------------------------------------------------------------------
# This function refuses every request (see the handler) and has no trigger. It is kept because
# it is already deployed. Terraform builds its one-file zip, so a clean clone needs no build step.
data "archive_file" "ingest" {
  type             = "zip"
  source_file      = "${path.module}/../src/lambda_handlers/ingest.py"
  output_path      = "${path.module}/build/ingest.zip"
  output_file_mode = "0644" # same hash on every machine
}

resource "aws_lambda_function" "ingest" {
  function_name    = "${var.project_name}-ingest"
  role             = aws_iam_role.lambda_ingest_exec.arn
  handler          = "ingest.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.ingest.output_path
  source_code_hash = data.archive_file.ingest.output_base64sha256
  timeout          = 10
  memory_size      = 128

  depends_on = [aws_cloudwatch_log_group.ingest_logs]
}

# ---------------------------------------------------------------------------
# Amazon ECR Repository for Sovereign Lambda Container Images
# ---------------------------------------------------------------------------
resource "aws_ecr_repository" "ask_repo" {
  name                 = "${var.project_name}-ask"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

# ECR never lets a later rule expire an image whose tags match an earlier rule.
# So an image tagged deployed-* is safe from the "last 3" rule. Add that tag before
# each apply; the CI job summary prints the command.
resource "aws_ecr_lifecycle_policy" "ask_repo_lifecycle" {
  repository = aws_ecr_repository.ask_repo.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Keep the last 3 deployed images"
        selection = {
          tagStatus     = "tagged"
          tagPrefixList = ["deployed-"]
          countType     = "imageCountMoreThan"
          countNumber   = 3
        }
        action = {
          type = "expire"
        }
      },
      {
        rulePriority = 2
        description  = "Expire other images outside the newest 3 to limit storage cost"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = 3
        }
        action = {
          type = "expire"
        }
      }
    ]
  })
}

# Counts questions per visitor IP address. 5 read and 5 write units fit the 25 that are always free
resource "aws_dynamodb_table" "visitor_limit" {
  name           = "${var.project_name}-visitor-limit"
  billing_mode   = "PROVISIONED"
  read_capacity  = 5
  write_capacity = 5
  hash_key       = "source_ip"

  attribute {
    name = "source_ip"
    type = "S"
  }

  # Deletes an address after its 24 hours are over
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
}

resource "aws_iam_role_policy" "ask_visitor_limit" {
  name = "${var.project_name}-visitor-limit"
  role = aws_iam_role.lambda_ask_exec.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["dynamodb:UpdateItem", "dynamodb:PutItem"]
        Resource = aws_dynamodb_table.visitor_limit.arn
      }
    ]
  })
}

resource "aws_lambda_function" "ask" {
  function_name = "${var.project_name}-ask"
  role          = aws_iam_role.lambda_ask_exec.arn
  package_type  = var.lambda_package_type
  image_uri     = var.lambda_package_type == "Image" ? local.ask_image_uri : null

  handler          = var.lambda_package_type == "Zip" ? "src.lambda_handlers.ask.handler" : null
  runtime          = var.lambda_package_type == "Zip" ? "python3.12" : null
  filename         = var.lambda_package_type == "Zip" ? "${path.module}/build/lambda_payload.zip" : null
  source_code_hash = var.lambda_package_type == "Zip" && fileexists("${path.module}/build/lambda_payload.zip") ? filebase64sha256("${path.module}/build/lambda_payload.zip") : null
  layers           = var.lambda_package_type == "Zip" ? var.lambda_layers : null
  timeout          = 30
  memory_size      = 1024

  environment {
    variables = {
      S3_BUCKET_NAME             = local.bucket_name
      EMBEDDING_PROVIDER         = var.embedding_provider
      EMBEDDING_DIMENSION        = tostring(var.embedding_dimension)
      BEDROCK_EMBEDDING_MODEL_ID = var.embedding_model_id
      BEDROCK_LLM_MODEL_ID       = var.llm_model_id
      USE_MOCK_BEDROCK           = var.use_mock_bedrock
      INFRARAG_API_KEY           = var.infrarag_api_key
      REQUIRE_API_KEY            = tostring(var.require_api_key)
      VISITOR_LIMIT_TABLE        = aws_dynamodb_table.visitor_limit.name
      UNLIMITED_IPS              = var.unlimited_ips
      PASSAGE_CHOOSER            = var.gemini_api_key == "" ? "none" : "gemini"
      GEMINI_API_KEY             = var.gemini_api_key
      INDEX_CACHE_PATH           = "/var/task/index_cache/local_bge_small"
      FASTEMBED_CACHE_PATH       = "/var/task/.cache/fastembed"
    }
  }

  lifecycle {
    precondition {
      condition     = var.lambda_package_type != "Image" || var.lambda_image_digest != "" || var.lambda_image_uri != ""
      error_message = "Set lambda_image_digest (sha256:... from the CI job summary) or lambda_image_uri. There is no default image, so an apply cannot roll production back by accident."
    }

    precondition {
      condition     = var.lambda_package_type != "Zip" || fileexists("${path.module}/build/lambda_payload.zip")
      error_message = "Package type Zip needs terraform/build/lambda_payload.zip, which nothing in this repository builds. It must hold src, its dependencies and the index. Use package type Image instead."
    }

    precondition {
      condition     = !local.uses_titan || contains([256, 512, 1024], var.embedding_dimension)
      error_message = "Titan Text Embeddings V2 returns 256, 512 or 1024 dimensions. Set embedding_dimension to the value the index was built with (scripts/build_live_index.py defaults to 1024)."
    }

    precondition {
      condition     = !local.uses_mock || var.embedding_dimension >= 865
      error_message = "The mock embeddings need embedding_dimension of at least 865; use 1024. They are active when embedding_provider is mock, or is bedrock while use_mock_bedrock is true."
    }
  }

  depends_on = [aws_cloudwatch_log_group.ask_logs]
}

# A warning only: with no key set, /ask stays closed and answers 401.
check "ask_api_key" {
  assert {
    condition     = !var.require_api_key || var.infrarag_api_key != ""
    error_message = "require_api_key is true but infrarag_api_key is empty, so /ask will reject every request. Set a key, or set require_api_key=false for a public demo."
  }
}

# ---------------------------------------------------------------------------
# API Gateway HTTP API ($0 Free Tier eligible) with Rate Limiting
# ---------------------------------------------------------------------------
resource "aws_apigatewayv2_api" "http_api" {
  name          = "${var.project_name}-api"
  protocol_type = "HTTP"

  cors_configuration {
    allow_origins = ["*"]
    allow_methods = ["GET", "POST", "OPTIONS"]
    allow_headers = ["Content-Type", "Authorization", "x-api-key"]
  }
}


resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http_api.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 10
    throttling_rate_limit  = 5
  }
}

# Route /ask (Ingest is kept private and not exposed via public API Gateway)
resource "aws_apigatewayv2_integration" "ask_integration" {
  api_id                 = aws_apigatewayv2_api.http_api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.ask.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "ask_route" {
  api_id    = aws_apigatewayv2_api.http_api.id
  route_key = "POST /ask"
  target    = "integrations/${aws_apigatewayv2_integration.ask_integration.id}"
}

resource "aws_lambda_permission" "apigw_ask" {
  statement_id  = "AllowAPIGatewayInvokeAsk"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.ask.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http_api.execution_arn}/*/*/ask"
}

resource "aws_apigatewayv2_route" "health_route" {
  api_id    = aws_apigatewayv2_api.http_api.id
  route_key = "GET /health"
  target    = "integrations/${aws_apigatewayv2_integration.ask_integration.id}"
}

resource "aws_lambda_permission" "apigw_health" {
  statement_id  = "AllowAPIGatewayInvokeHealth"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.ask.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http_api.execution_arn}/*/*/health"
}

# ---------------------------------------------------------------------------
# Opt-in AWS Ops Agent (formerly AWS DevOps Agent) CloudWatch Alarm Hooks
# Disabled by default (enable_ops_agent = false) to enforce $0.00 baseline.
# ---------------------------------------------------------------------------
resource "aws_sns_topic" "ops_agent_alerts" {
  count = var.enable_ops_agent ? 1 : 0
  name  = "${var.project_name}-ops-agent-alerts-${var.environment}"
}

# SNS cannot send the HMAC signature or bearer token that Ops Agent webhooks require.
# This only works with an endpoint that accepts plain SNS messages, such as your own
# signing relay. See docs/aws-ops-agent.md.
resource "aws_sns_topic_subscription" "ops_agent_webhook" {
  count     = var.enable_ops_agent && var.ops_agent_webhook_url != "" ? 1 : 0
  topic_arn = aws_sns_topic.ops_agent_alerts[0].arn
  protocol  = "https"
  endpoint  = var.ops_agent_webhook_url
}

resource "aws_cloudwatch_metric_alarm" "ask_lambda_errors" {
  count               = var.enable_ops_agent ? 1 : 0
  alarm_name          = "${var.project_name}-ask-errors-${var.environment}"
  alarm_description   = "Triggers AWS Ops Agent investigation on sustained infrarag-ask Lambda errors."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 1
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.ask.function_name
  }

  alarm_actions = [aws_sns_topic.ops_agent_alerts[0].arn]
}

resource "aws_cloudwatch_metric_alarm" "ask_lambda_duration" {
  count               = var.enable_ops_agent ? 1 : 0
  alarm_name          = "${var.project_name}-ask-duration-${var.environment}"
  alarm_description   = "Triggers AWS Ops Agent investigation when infrarag-ask average duration exceeds 5s."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Duration"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Average"
  threshold           = 5000
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.ask.function_name
  }

  alarm_actions = [aws_sns_topic.ops_agent_alerts[0].arn]
}

resource "aws_cloudwatch_metric_alarm" "apigw_5xx_errors" {
  count               = var.enable_ops_agent ? 1 : 0
  alarm_name          = "${var.project_name}-apigw-5xx-${var.environment}"
  alarm_description   = "Triggers AWS Ops Agent investigation on API Gateway 5xx responses."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "5xx"
  namespace           = "AWS/ApiGateway"
  period              = 300
  statistic           = "Sum"
  threshold           = 1
  treat_missing_data  = "notBreaching"

  dimensions = {
    ApiId = aws_apigatewayv2_api.http_api.id
  }

  alarm_actions = [aws_sns_topic.ops_agent_alerts[0].arn]
}
