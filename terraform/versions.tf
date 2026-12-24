terraform {
  required_version = ">= 1.5.0"

  # State is local, which is fine for one person on one machine. Back up terraform.tfstate:
  # it is git-ignored, it holds the API key in plain text, and an apply without it tries to
  # create everything again. To share state, create a private, versioned S3 bucket outside
  # this configuration, uncomment this block and run `terraform init -migrate-state`.
  # use_lockfile needs Terraform 1.10 or newer.
  #
  # backend "s3" {
  #   bucket       = "<your-state-bucket>"
  #   key          = "infrarag/terraform.tfstate"
  #   region       = "ap-south-1"
  #   encrypt      = true
  #   use_lockfile = true
  # }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "Terraform"
      CostCenter  = "FreeTierFirst"
    }
  }
}
