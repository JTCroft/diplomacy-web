# Private bucket for game backups. Everything else about hosting is separate.

terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = { Project = "diplomacy-web" }
  }
}

variable "aws_region" {
  description = "AWS region for the bucket."
  type        = string
  default     = "eu-west-2"
}

variable "backup_user" {
  description = "Existing IAM user to give backup access, for running the site on your own computer. Empty for none."
  type        = string
  default     = ""
}

data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "backups" {
  bucket = "diplomacy-web-backups-${data.aws_caller_identity.current.account_id}"

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_public_access_block" "backups" {
  bucket                  = aws_s3_bucket.backups.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# New objects are encrypted by S3 by default; versioning undoes overwrites.
resource "aws_s3_bucket_versioning" "backups" {
  bucket = aws_s3_bucket.backups.id

  versioning_configuration {
    status = "Enabled"
  }
}

data "aws_iam_policy_document" "https_only" {
  statement {
    sid       = "HttpsOnly"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.backups.arn, "${aws_s3_bucket.backups.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "https_only" {
  bucket     = aws_s3_bucket.backups.id
  policy     = data.aws_iam_policy_document.https_only.json
  depends_on = [aws_s3_bucket_public_access_block.backups]
}

# Add and read backups, but never delete them.
data "aws_iam_policy_document" "backups" {
  statement {
    sid       = "ListBackups"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.backups.arn]
  }

  statement {
    sid       = "AddAndReadBackups"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.backups.arn}/*"]
  }
}

resource "aws_iam_policy" "backups" {
  name        = "diplomacy-web-backups"
  description = "Add and read diplomacy-web game backups."
  policy      = data.aws_iam_policy_document.backups.json
}

resource "aws_iam_user_policy_attachment" "backups" {
  count      = var.backup_user == "" ? 0 : 1
  user       = var.backup_user
  policy_arn = aws_iam_policy.backups.arn
}

output "bucket" {
  description = "Value for DIPLOMACY_BACKUP_BUCKET."
  value       = aws_s3_bucket.backups.bucket
}

output "policy_arn" {
  description = "Attach to the server's role when the site is hosted."
  value       = aws_iam_policy.backups.arn
}
