# The server: one small instance, a disk for the game that outlives it, a fixed
# address and its DNS record. It uses the account's default network.

variable "site_name" {
  description = "Full DNS name of the site, such as diplomacy.example.com. Its domain must be a Route 53 zone in this account."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+){2,}$", var.site_name))
    error_message = "Give a lower case name with a subdomain and no https://, such as diplomacy.example.com."
  }
}

variable "instance_type" {
  description = "An arm64 (t4g) instance type."
  type        = string
  default     = "t4g.micro"
}

locals {
  # /dev/sdf is only a request: the server finds the disk by its ID.
  game_disk = "/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${replace(aws_ebs_volume.game.id, "-", "")}"
}

data "aws_route53_zone" "site" {
  name = join(".", slice(split(".", var.site_name), 1, length(split(".", var.site_name))))
}

data "aws_subnets" "default" {
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

data "aws_subnet" "site" {
  id = sort(data.aws_subnets.default.ids)[0]
}

data "aws_ami" "amazon_linux" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-kernel-*-arm64"] # Not the minimal one, which lacks SSM.
  }
}

resource "aws_security_group" "site" {
  name        = "diplomacy-web"
  description = "Web traffic in. No SSH: use Session Manager."
  vpc_id      = data.aws_subnet.site.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each          = { http = 80, https = 443 }
  security_group_id = aws_security_group.site.id
  description       = each.key
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.site.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_ebs_volume" "game" {
  availability_zone = data.aws_subnet.site.availability_zone
  size              = 1
  type              = "gp3"
  encrypted         = true
  tags              = { Name = "diplomacy-web-game" }

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [availability_zone]
  }
}

resource "aws_eip" "site" {
  domain = "vpc"
}

resource "aws_route53_record" "site" {
  zone_id = data.aws_route53_zone.site.zone_id
  name    = var.site_name
  type    = "A"
  ttl     = 300
  records = [aws_eip.site.public_ip]
}

resource "aws_instance" "site" {
  ami                    = data.aws_ami.amazon_linux.id
  instance_type          = var.instance_type
  subnet_id              = data.aws_subnet.site.id
  vpc_security_group_ids = [aws_security_group.site.id]
  iam_instance_profile   = aws_iam_instance_profile.server.name
  tags                   = { Name = "diplomacy-web" }

  user_data = templatefile("${path.module}/../first-boot.sh.tftpl", {
    address   = aws_eip.site.public_ip
    bucket    = aws_s3_bucket.backups.bucket
    game_disk = local.game_disk
    region    = var.aws_region
    repo      = "https://github.com/${var.github_repo}.git"
    site_name = var.site_name
  })

  root_block_device {
    volume_size = 8
    volume_type = "gp3"
    encrypted   = true
  }

  credit_specification {
    cpu_credits = "standard" # Slows down when busy for long, instead of costing more.
  }

  metadata_options {
    http_tokens = "required"
  }

  # New images and script edits don't rebuild a working server. To rebuild it:
  # terraform apply -replace=aws_instance.site
  lifecycle {
    ignore_changes = [ami, user_data, subnet_id]
  }

  depends_on = [
    aws_iam_role_policy_attachment.server_backups,
    aws_iam_role_policy_attachment.server_ssm,
    aws_vpc_security_group_egress_rule.all,
  ]
}

resource "aws_volume_attachment" "game" {
  device_name                    = "/dev/sdf"
  volume_id                      = aws_ebs_volume.game.id
  instance_id                    = aws_instance.site.id
  stop_instance_before_detaching = true
}

resource "aws_eip_association" "site" {
  allocation_id = aws_eip.site.id
  instance_id   = aws_instance.site.id
}

output "site_url" {
  description = "Value for the SITE_URL secret in the GitHub repository."
  value       = "https://${var.site_name}"
}

output "shell" {
  description = "Opens a shell on the server."
  value       = "aws ssm start-session --region ${var.aws_region} --target ${aws_instance.site.id}"
}
