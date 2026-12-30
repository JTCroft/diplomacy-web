# Who may do what. deploy/DEPLOYMENT.md explains each role.

variable "github_repo" {
  description = "owner/name of the repository whose workflows control the server."
  type        = string
  default     = "JTCroft/diplomacy-web"
}

variable "github_owner_id" {
  description = "Numeric GitHub ID of the repository's owner."
  type        = string
  default     = "151382335"
}

variable "github_repo_id" {
  description = "Numeric GitHub ID of the repository. Empty skips the GitHub role."
  type        = string
  default     = "1518521813"
}

variable "create_github_connection" {
  description = "Create the account's GitHub OIDC provider. Leave false if the account already has one, as AWS allows only one."
  type        = bool
  default     = false
}

variable "operator_user" {
  description = "Existing IAM user to give day-to-day access to the server. Empty for none."
  type        = string
  default     = ""
}

locals {
  project       = "diplomacy-web"
  github_issuer = "https://token.actions.githubusercontent.com"
  account_id    = data.aws_caller_identity.current.account_id
  all_instances = "arn:aws:ec2:${var.aws_region}:${local.account_id}:instance/*"

  # Repositories created since 15 July 2026 identify themselves with IDs as
  # well as names, so nobody can take over access by reusing the names.
  github_names   = split("/", var.github_repo)
  github_subject = "repo:${local.github_names[0]}@${var.github_owner_id}/${local.github_names[1]}@${var.github_repo_id}:ref:refs/heads/main"
}

# --- The server ---------------------------------------------------------------

data "aws_iam_policy_document" "assume_server" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "server" {
  name               = "diplomacy-web-server"
  assume_role_policy = data.aws_iam_policy_document.assume_server.json
}

resource "aws_iam_role_policy_attachment" "server_backups" {
  role       = aws_iam_role.server.name
  policy_arn = aws_iam_policy.backups.arn
}

resource "aws_iam_role_policy_attachment" "server_ssm" {
  role       = aws_iam_role.server.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "server" {
  name = "diplomacy-web-server"
  role = aws_iam_role.server.name
}

# --- Starting, stopping and finding the server --------------------------------

data "aws_iam_policy_document" "power" {
  statement {
    sid       = "StartStopThisServer"
    actions   = ["ec2:StartInstances", "ec2:StopInstances"]
    resources = [local.all_instances]

    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Project"
      values   = [local.project]
    }
  }

  statement {
    sid       = "FindServer" # AWS can't limit this one to a resource.
    actions   = ["ec2:DescribeInstances"]
    resources = ["*"]
  }
}

# --- GitHub workflows ---------------------------------------------------------

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_github_connection ? 1 : 0
  url            = local.github_issuer
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.github_repo_id == "" || var.create_github_connection ? 0 : 1
  url   = local.github_issuer
}

data "aws_iam_policy_document" "assume_github" {
  count = var.github_repo_id == "" ? 0 : 1

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type = "Federated"
      identifiers = concat(
        aws_iam_openid_connect_provider.github[*].arn,
        data.aws_iam_openid_connect_provider.github[*].arn,
      )
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [local.github_subject]
    }
  }
}

data "aws_iam_policy_document" "github" {
  source_policy_documents = [data.aws_iam_policy_document.power.json]

  # Sending needs both the server and the script to be allowed.
  statement {
    sid       = "RunOnThisServer"
    actions   = ["ssm:SendCommand"]
    resources = [local.all_instances]

    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/Project"
      values   = [local.project]
    }
  }

  statement {
    sid       = "RunOnlyTheseScripts"
    actions   = ["ssm:SendCommand"]
    resources = [aws_ssm_document.update.arn, aws_ssm_document.restart_game.arn]
  }

  statement {
    sid       = "ReadScriptResults" # AWS can't limit this one to a resource.
    actions   = ["ssm:GetCommandInvocation"]
    resources = ["*"]
  }
}

resource "aws_iam_role" "github" {
  count              = var.github_repo_id == "" ? 0 : 1
  name               = "diplomacy-web-github"
  assume_role_policy = data.aws_iam_policy_document.assume_github[0].json
}

resource "aws_iam_role_policy" "github" {
  count  = var.github_repo_id == "" ? 0 : 1
  name   = "control-server"
  role   = aws_iam_role.github[0].id
  policy = data.aws_iam_policy_document.github.json
}

output "github_role_arn" {
  description = "Value for the AWS_ROLE_ARN secret in the GitHub repository."
  value       = one(aws_iam_role.github[*].arn)
}

# --- You, day to day ----------------------------------------------------------

data "aws_iam_policy_document" "operator" {
  source_policy_documents = [data.aws_iam_policy_document.power.json]

  statement {
    sid       = "ShellOnThisServer"
    actions   = ["ssm:StartSession"]
    resources = [local.all_instances]

    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/Project"
      values   = [local.project]
    }
  }

  statement {
    sid       = "ShellSessionSettings"
    actions   = ["ssm:StartSession"]
    resources = ["arn:aws:ssm:${var.aws_region}:${local.account_id}:document/SSM-SessionManagerRunShell"]
  }

  statement {
    sid       = "EndOwnSessions"
    actions   = ["ssm:TerminateSession", "ssm:ResumeSession"]
    resources = ["arn:aws:ssm:*:*:session/$${aws:username}-*"]
  }
}

resource "aws_iam_policy" "operator" {
  name        = "diplomacy-web-operator"
  description = "Start, stop and open a shell on the diplomacy-web server."
  policy      = data.aws_iam_policy_document.operator.json
}

resource "aws_iam_user_policy_attachment" "operator" {
  count      = var.operator_user == "" ? 0 : 1
  user       = var.operator_user
  policy_arn = aws_iam_policy.operator.arn
}
