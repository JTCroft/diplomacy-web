# Web Diplomacy

A web version of the negotiation game for two to seven players, meant for
long-running play with friends. There are no deadlines: a turn resolves when
everyone who owes orders has submitted them. Negotiation happens elsewhere.

Rules are adjudicated by the [`diplomacy`](https://github.com/diplomacy/diplomacy)
package.

## Running a game

```bash
uv run diplomacy-web serve
```

Start a game from the homepage, this only supports one game at a time. Games default 
to seven players, but common variants for 2-6 players are supported.

Anyone can start a game if no game is running, if there is a finished game only one 
of the players can start a new game since the old game is then cleared from the UI 
(though stored as a backup).

Players join from a link, or by entering a game code on the homepage, from then on 
the game is at the site's plain address. Devices stay signed in for 90 days after 
their last visit; others are asked for a name and PIN.

To try it with phones on your own network, use your computer's address:

```bash
uv run diplomacy-web serve --host 0.0.0.0
```

## Trying it against bots

*Start practice* on the homepage begins a game against bots.
Choose a name and PIN as in the real game, then use them to sign in on any device.
Practice has its own names and sign-in, so the same name can be used in both. Each
game is a file in `data/practice/`, never backed up.

The usual `simple` bots head for the nearest centres and support each other, but
don't negotiate or plan. They agree to a draw when you vote for one, and end the
game if you are knocked out. To see a bot's side, sign in as `Bot Ada` (or another
name from the standings) with PIN `0000`.

## Host commands

None of these shows anyone's orders.

| Command | Purpose |
|---|---|
| `status` | The links, the players and who is being waited for |
| `reset-pin NAME` | Sign out a player and print a single-use link to choose a new PIN |
| `remove-player NAME` | Free a place before the game starts |
| `replace-player NAME` | Print a single-use link for someone to take over a power |
| `set-url URL` | Change the address used in links |
| `restart-game` | Back up, wipe the game and let everyone join again with the same link |
| `restart-game --keep-players` | The same, but keep the names and PINs and deal new powers |
| `backup` | Save a copy now |
| `restore` | List the backups |
| `restore NAME` | Go back to a backup, after asking |

The game lives in `data/game.db`. Use `--db PATH` before the command, or set
`DIPLOMACY_DB`, for a different file; each file holds one game.

## Backups

While `serve` is running, a started game is copied to `data/backups/` at most
once a week, and only if it has changed since the last copy (visits don't count
as changes). A manual `backup` counts as that week's copy. Backups are never
deleted automatically.

`restore` works while the site is running unless the game file is damaged, in
which case stop the site first. It keeps the replaced game, and notes the
restore in the log that players see. Sign-ins and PINs go back to how they were
in the backup too.

### Sending them to S3

Set `DIPLOMACY_BACKUP_BUCKET` when running `serve`, `backup` or `restore`, and
every backup is also sent to that bucket. Failed uploads are retried hourly.
`restore` lists backups that are only in S3 and fetches them when chosen, so a
new machine can pick up a lost game.

`deploy/terraform` creates a private, encrypted, versioned bucket and a policy
that can add and read backups but not delete them. Creating it needs AWS admin
credentials:

```bash
cd deploy/terraform
terraform init
terraform apply -var backup_user=YOUR_IAM_USER -var site_name=unused.example.com \
  -target=aws_iam_user_policy_attachment.backups \
  -target=aws_s3_bucket_versioning.backups -target=aws_s3_bucket_policy.https_only
```

`backup_user` is an existing IAM user to give access to, for running the site on
your own computer. That makes only the bucket; [the deployment plan](deploy/DEPLOYMENT.md)
covers hosting the site as well. Then:

```bash
AWS_PROFILE=YOUR_PROFILE DIPLOMACY_BACKUP_BUCKET=BUCKET_NAME uv run diplomacy-web serve
```

Backups hold everyone's pending orders and PIN hashes, so keep the bucket private.

## How it behaves

- Orders can be changed or withdrawn until the last player submits. That
  resolves the turn immediately, so the last player is asked to confirm.
- Units without orders hold, dislodged units without orders disband, and builds
  not chosen are skipped. Units to disband must be chosen.
- Anyone can open the homepage, so it never shows or confirms who is playing.
- Ten wrong joining codes within ten minutes pause joining until they are ten
  minutes old, so the code can't be found by trying them all.
- After five wrong PINs a name is locked for an hour, and each wrong PIN after
  that doubles the wait, up to a day. Devices already signed in are unaffected,
  and `reset-pin` clears it.
- The game ends when someone holds 18 centres, or all survivors vote for a draw.
  Draw votes are secret and are cleared each time a turn resolves.

## Hosting

`serve` runs the site on gunicorn over plain HTTP. On the internet, put it behind
an HTTPS proxy on the same machine that sets `X-Forwarded-Proto`, such as Caddy;
sign-in cookies are then HTTPS-only. See the [deployment plan](deploy/DEPLOYMENT.md).

## Tests

```bash
uv run pytest
```

## Licence

[AGPL-3.0-or-later](LICENSE), like the `diplomacy` package. If you host a changed
version, offer its source to the people who use it: `SOURCE_URL` in `app.py` sets the link.
