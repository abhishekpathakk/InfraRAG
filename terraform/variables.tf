variable "aws_region" {
  description = "AWS deployment region (default: ap-south-1 Mumbai)"
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Project name prefix for all AWS resources"
  type        = string
  default     = "infrarag"
}

variable "environment" {
  description = "Deployment environment (e.g., dev, prod)"
  type        = string
  default     = "dev"
}

variable "embedding_model_id" {
  description = "Amazon Bedrock embedding model ID"
  type        = string
  default     = "amazon.titan-embed-text-v2:0"
}

variable "llm_model_id" {
  description = "Amazon Bedrock LLM model ID"
  type        = string
  default     = "amazon.nova-micro-v1:0"
}

variable "infrarag_api_key" {
  description = "API key for the /ask endpoint, sent by callers as x-api-key. Always enforced when non-empty"
  type        = string
  default     = ""
  sensitive   = true
}

variable "require_api_key" {
  description = "When true, /ask rejects every request without a valid x-api-key, even if no key is configured. For a public demo, set this to false and leave infrarag_api_key empty: anyone can then call /ask, limited only by API Gateway throttling. The bundled page sends no key, so it only works when this is false"
  type        = bool
  default     = true
}

variable "unlimited_ips" {
  description = "Comma-separated IPv4 addresses with no question limit. Every other address gets 5 questions, then is blocked for 24 hours. Keep real addresses out of git"
  type        = string
  default     = ""
  sensitive   = true
}

variable "gemini_api_key" {
  description = "Google Gemini API key. When set, Gemini chooses which passages to quote, and questions are sent to Google. Keep it out of git"
  type        = string
  default     = ""
  sensitive   = true
}

variable "use_mock_bedrock" {
  description = "Set to true for zero-cost free-tier mock execution, or false for live Amazon Bedrock models"
  type        = string
  default     = "true"
}

variable "embedding_provider" {
  description = "Embedding provider for Lambda execution (default: local for benchmarked neural pipeline, or bedrock/mock when configured)"
  type        = string
  default     = "local"
}

variable "embedding_dimension" {
  description = "Embedding vector dimension matching active model (384 for BAAI/bge-small-en-v1.5; 256, 512 or 1024 for Titan Text Embeddings V2; 1024 for mock)"
  type        = number
  default     = 384
}

variable "lambda_layers" {
  description = "Optional list of Lambda Layer ARNs for the ask function, used only with package type Zip"
  type        = list(string)
  default     = []
}

variable "lambda_package_type" {
  description = "Lambda package type: 'Image' for sovereign container image (benchmarked neural pipeline), or 'Zip' for legacy zip payload"
  type        = string
  default     = "Image"
}

variable "lambda_image_uri" {
  description = "Full ECR image URI for the /ask Lambda function, used when lambda_image_digest is empty. The :latest tag is rejected because it is stale"
  type        = string
  default     = ""

  validation {
    condition     = !endswith(var.lambda_image_uri, ":latest")
    error_message = "Do not deploy :latest. Use lambda_image_digest, or a URI with a commit tag or digest."
  }
}

variable "lambda_image_digest" {
  description = "SHA-256 digest of the ECR container image to deploy (sha256:...), shown in the CI job summary. Required for package type Image unless lambda_image_uri is set"
  type        = string
  default     = ""

  validation {
    condition     = var.lambda_image_digest == "" || can(regex("^sha256:[0-9a-f]{64}$", var.lambda_image_digest))
    error_message = "lambda_image_digest must be sha256: followed by 64 lowercase hex characters."
  }
}

variable "force_destroy_bucket" {
  description = "When true, terraform destroy also deletes every object in the storage bucket. To tear down, apply with true first, then destroy"
  type        = bool
  default     = false
}

variable "enable_ops_agent" {
  description = "Opt-in toggle for AWS Ops Agent CloudWatch alarms and SNS webhook hooks (default false = $0.00)"
  type        = bool
  default     = false
}

variable "ops_agent_webhook_url" {
  description = "Optional HTTPS endpoint for alarm messages. It must accept plain SNS messages; an AWS Ops Agent webhook does not, because SNS cannot send its signature or token"
  type        = string
  default     = ""
  sensitive   = true
}

