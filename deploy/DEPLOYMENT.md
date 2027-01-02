# Deployment plan

One small, always-on AWS server in London, controlled from GitHub, with weekly
backups in S3.

## What exists

| Part | State |
|---|---|
| Server, bucket, roles and scripts (`terraform/`, `commands/`, `first-boot.sh.tftpl`) | Written and validated, not applied |
| Workflows (`.github/workflows/`) | Written, need the server and two secrets |
| Production web server in the app (gunicorn) | Done |

## Shape

- **Server:** one `t4g.micro`, tagged `Project=diplomacy-web`. Every permission
  below depends on that tag.
- **Web:** Caddy provides HTTPS and passes requests to gunicorn on
  `127.0.0.1:5050`. Ports 80 and 443 are open; there is no SSH.
- **Address:** a fixed (Elastic) IP and a subdomain in a Route 53 zone the
  account already has. The server therefore needs no permission to change DNS.
- **Game:** `/var/lib/diplomacy-web/game.db`, on its own small disk that
  outlives the server. Code is in `/opt/diplomacy-web`.
- **App user:** the site runs as an unprivileged `diplomacy` user. A
  `diplomacy-web` wrapper on the path runs host commands as that user with the
  site's settings from `/etc/diplomacy-web.env`.
- **Always on**, because friends visit whenever they like.
  Stopping by hand is safe: the game is on disk and nothing has a deadline.

- **Updates:** Amazon Linux installs its security updates daily. Kernel ones take
  effect after a stop and start. Caddy and uv stay at the versions in
  `first-boot.sh.tftpl`.

## Roles

| Identity | Used by | Lives |
|---|---|---|
| Your admin login | You, only for `terraform apply` | Exists |
| `diplomacy-web-server` role | The server | New |
| `diplomacy-web-github` role | GitHub workflows | New |
| `diplomacy-web-operator` policy | Your everyday IAM user | New, attached to an existing user |

No access keys are created or stored in GitHub or on the server.

### `diplomacy-web-server`

Can be assumed only by EC2.

| Permission | On | Why |
|---|---|---|
| `s3:PutObject`, `s3:GetObject` | The backup bucket's objects | Send and fetch backups |
| `s3:ListBucket` | The backup bucket | See what has been sent |
| `AmazonSSMManagedInstanceCore` (AWS managed) | - | Accept shell sessions and workflow scripts without SSH |

It can't delete backups, change DNS or control any server. The AWS managed
policy also lets it read Parameter Store values in the account, so don't keep
unrelated secrets there.

### `diplomacy-web-github`

Can be assumed only by workflows on the `main` branch of this repository,
matched by GitHub's permanent IDs as well as names.

| Permission | On | Why |
|---|---|---|
| `ec2:StartInstances`, `ec2:StopInstances` | Servers tagged `diplomacy-web` | Start and stop |
| `ec2:DescribeInstances` | All (AWS can't narrow it) | Find the server |
| `ssm:SendCommand` | Tagged servers, and only our two scripts | Update, restart the game |
| `ssm:GetCommandInvocation` | All (AWS can't narrow it) | Read the scripts' output |

It can't run other commands, which could read orders. Pushing to `main` and
running Update still puts new code on the server, so protect that branch.

### `diplomacy-web-operator`

| Permission | On | Why |
|---|---|---|
| `ec2:StartInstances`, `ec2:StopInstances` | Tagged servers | Start and stop |
| `ec2:DescribeInstances` | All | Find the server |
| `ssm:StartSession` | Tagged servers | Shell for `reset-pin` and similar |
| `ssm:TerminateSession`, `ssm:ResumeSession` | Your own sessions | Tidy up |

A shell can read the database, so this is where the honour rule applies.

Attach it to a user with no broader EC2 permissions, or the limits above mean little.

## Workflows

Run from GitHub's website or mobile app, under Actions.

| Workflow | Does |
|---|---|
| Site: start / stop / status | Controls the server and checks the site answers |
| Site: update | Backs up, deploys `main`, and goes back to the old version if the new one doesn't start |
| Restart game | After you type `WIPE`: backs up, then wipes the game. Anyone can then start a new one from the homepage, or the same players are dealt new powers |
| Tests | Runs the tests on every push to `main` and on pull requests |

Restart game changes nothing if the backup can't be saved and sent to S3. To
undo it, use `restore` on the server.

`create-game`, `reset-pin` and `replace-player` are deliberately not workflows:
they print private links, and logs on a public repository are public.

## Steps

1. **Fill in the settings:** create `deploy/terraform/terraform.tfvars`, which git
   ignores:

   ```hcl
   site_name     = "diplomacy.example.com"
   operator_user = "YOUR_IAM_USER" # Optional: an existing user for daily use.
   ```

2. **Apply**, with admin credentials, having read the plan it shows:

   ```bash
   cd deploy/terraform
   terraform init
   terraform apply
   ```

   AWS allows one GitHub connection (OIDC provider) per account. If
   `aws iam list-open-id-connect-providers` doesn't list
   `token.actions.githubusercontent.com`, add `create_github_connection = true`
   to the settings. Keep `terraform.tfstate`: it is how Terraform knows what it made.
3. **Create the game straight away.** The server takes a few minutes to set itself
   up, and until there is a game, anyone who opens the site can start one. Open a
   shell with the command from `terraform output -raw shell`, then:

   ```bash
   sudo tail -f /var/log/cloud-init-output.log   # Until "The server is ready"
   sudo diplomacy-web create-game --players 7
   ```

   The shell command needs AWS's Session Manager plugin.
4. **Set the repository's secrets** (Settings, Secrets and variables, Actions,
   Secrets): `AWS_ROLE_ARN` from `terraform output -raw github_role_arn`, and
   `SITE_URL` from `terraform output -raw site_url`. Neither gives access by itself,
   but as secrets they are hidden in the logs, which are public.
5. **Protect `main`:** require pull requests or block force pushes.
6. **Rehearse** before inviting anyone: Status, Stop, Start, Update and Restart
   game, then restore a backup from S3.
7. **Send the private joining link** to your friends; `sudo diplomacy-web status`
   shows it again. Once everyone has joined, everyone uses the site's plain address.

## Rebuilding the server

Later applies leave a working server alone, even if `first-boot.sh.tftpl` or
Amazon's image has changed. To replace it, keeping the game's disk and the address:

```bash
terraform apply -replace=aws_instance.site
```

Terraform refuses to delete the game's disk or the backups.

## Cost

Approximate London prices for running all month; check them before applying.

| Item | Per month |
|---|---|
| `t4g.micro` | $7 |
| Public IP address | $3.65 |
| Disks | $1 |
| S3 | Pennies |
| **Total** | **About $12** |

Stopping the server saves only the first line. A `t4g.nano` would halve that
line, but has just 512 MB of memory.
