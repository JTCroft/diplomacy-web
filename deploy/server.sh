#!/bin/bash
# Steps shared by the GitHub workflows.
#   find               put INSTANCE_ID and STATE in the job's environment
#   run DOCUMENT [P=V] run one of our SSM documents on the server and wait
#   wait-for-site      wait until the site answers
set -euo pipefail

TAG=diplomacy-web
POLL_SECONDS=5
RUN_POLLS=120
SITE_POLLS=30

# INSTANCE_ID, STATE and SITE_URL come from the workflow.

find_server() {
  local id state
  read -r id state < <(aws ec2 describe-instances \
    --filters "Name=tag:Project,Values=$TAG" \
              Name=instance-state-name,Values=pending,running,stopping,stopped \
    --query 'Reservations[0].Instances[0].[InstanceId,State.Name]' --output text) || true
  if [ -z "${id:-}" ] || [ "$id" = None ]; then
    echo "::error::No $TAG server found"
    exit 1
  fi
  echo "The server is $state"
  { echo "INSTANCE_ID=$id"; echo "STATE=$state"; } >> "$GITHUB_ENV"
}

run_document() {
  local document=$1 command status=Pending
  shift
  # shellcheck disable=SC2153
  if [ "$STATE" != running ]; then
    echo "::error::The server is $STATE. Start it first."
    exit 1
  fi
  command=$(aws ssm send-command --instance-ids "$INSTANCE_ID" --document-name "$document" \
    ${1:+--parameters "$1"} --query Command.CommandId --output text)
  for _ in $(seq "$RUN_POLLS"); do
    sleep "$POLL_SECONDS"
    status=$(aws ssm get-command-invocation --command-id "$command" \
      --instance-id "$INSTANCE_ID" --query Status --output text 2> /dev/null || echo Pending)
    case $status in Pending | InProgress | Delayed) ;; *) break ;; esac
  done
  aws ssm get-command-invocation --command-id "$command" --instance-id "$INSTANCE_ID" \
    --query '[StandardOutputContent,StandardErrorContent]' --output text
  if [ "$status" != Success ]; then
    echo "::error::$document: $status"
    exit 1
  fi
}

wait_for_site() {
  for _ in $(seq "$SITE_POLLS"); do
    if curl -fs -m 5 -o /dev/null "$SITE_URL"; then
      echo "The site is up" | tee -a "$GITHUB_STEP_SUMMARY"
      return
    fi
    sleep "$POLL_SECONDS"
  done
  echo "::error::The server is running but the site isn't answering"
  exit 1
}

case $1 in
  find) find_server ;;
  run) shift && run_document "$@" ;;
  wait-for-site) wait_for_site ;;
esac
