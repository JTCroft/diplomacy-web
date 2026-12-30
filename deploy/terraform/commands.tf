# The only things GitHub may run on the server. Each is a fixed script, so
# access to the workflows is not access to a shell. The `diplomacy-web` command
# is a wrapper that runs as the unprivileged app user with the site's settings.

resource "aws_ssm_document" "update" {
  name            = "diplomacy-web-update"
  document_type   = "Command"
  document_format = "JSON"

  content = jsonencode({
    schemaVersion = "2.2"
    description   = "Back up the game, then deploy the main branch, going back if it fails."
    mainSteps = [{
      action = "aws:runShellScript"
      name   = "update"
      inputs = {
        timeoutSeconds = "480"
        runCommand     = split("\n", file("${path.module}/../commands/update.sh"))
      }
    }]
  })
}

resource "aws_ssm_document" "restart_game" {
  name            = "diplomacy-web-restart-game"
  document_type   = "Command"
  document_format = "JSON"

  content = jsonencode({
    schemaVersion = "2.2"
    description   = "Back up the game, then wipe it and start again."
    parameters = {
      KeepPlayers = {
        type          = "String"
        description   = "Keep the same players and deal new powers."
        default       = "no"
        allowedValues = ["yes", "no"]
      }
    }
    mainSteps = [{
      action = "aws:runShellScript"
      name   = "restartGame"
      inputs = {
        timeoutSeconds = "120"
        runCommand = [
          "set -eu",
          "option=",
          "if [ '{{ KeepPlayers }}' = yes ]; then option=--keep-players; fi",
          # Output can end up in public workflow logs. It has no names or links.
          "/usr/local/bin/diplomacy-web restart-game --yes $option",
        ]
      }
    }]
  })
}
