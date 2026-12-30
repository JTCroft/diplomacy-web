# Slow Diplomacy

A web version of the negotiation game for two to seven players, meant for
long-running play with friends. There are no deadlines: a turn resolves when
everyone who owes orders has submitted them. Negotiation happens elsewhere.

Rules are adjudicated by the [`diplomacy`](https://github.com/diplomacy/diplomacy)
package.

## Running a game

```bash
uv run diplomacy-web create-game
uv run diplomacy-web serve
```

`create-game` prints a private link to send to all the players. Each sets a
name and four-digit PIN; when the last joins, countries are assigned at random
and play starts. The link ends in a four-letter code, in either case. It is only
for joining, and stops working then.

The homepage also has a box for the code, so you can send just the address and
those four letters. Someone who isn't signed in sees three things there: signing
in, joining with a code, and practice against bots.

You can skip `create-game`: while there is no game, the homepage lets **anyone who
opens it** start one and take the first seat. On a public site, run `create-game`
first so that a stranger can't. Players waiting for the game to start see the code
and link to pass on.

Once a game has finished, any of its players can start the next one from the site.
The finished game is backed up and replaced. Whoever starts it keeps their seat;
everyone else joins again with the new code.

From then on the game is at the site's plain address. Devices stay signed in for
90 days after their last visit; others are asked for a name and PIN. Names are
unique, ignoring capitals and extra spaces, and use only the letters A to Z,
spaces and hyphens. Two players can have the same PIN.

To try it with phones on your own network, use your computer's address:

```bash
uv run diplomacy-web create-game --url http://192.168.1.20:5050
uv run diplomacy-web serve --host 0.0.0.0
```

## Fewer than seven players

Choose the number of players when starting a game on the site, or with
`create-game --players`. The setups are those under "Alternative way to play" in
[Wikipedia's article](https://en.wikipedia.org/wiki/Diplomacy_(game)#Alternative_way_to_play).

| `--players` | Who plays what |
|---|---|
| `7` | One country each (the default) |
| `6` | One country each, without Italy |
| `5` | One country each, without Germany and Italy |
| `4` | England; Austria and France; Germany and Turkey; Italy and Russia |
| `3` | Austria, England and Germany; Italy and Russia; France and Turkey |
| `3-no-italy` | Austria and England; France and Russia; Germany and Turkey |
| `3-lone-russia` | Russia; England, France and Germany; Austria, Italy and Turkey |
| `2` | England, France and Russia against Austria, Germany and Turkey, from 1914 |

- Units of countries that aren't played hold. Anyone can support them, and they are
  disbanded if dislodged.
- Someone with several countries gives all their orders together, but each country
  keeps its own supply centres and builds by itself. Their countries are shades of one colour.
- With two players nobody can enter Italy at first. After autumn 1914 a coin toss
  gives it to one of them, to play from spring 1915. The first to 24 centres in
  total wins.
- With three or four players, the first to 18 centres in total wins. The source
  doesn't give a number for these. In any game, the last player left also wins.

## Trying it against bots

**On the site:** *Start practice* on the homepage begins a game against bots.
Choose a name and PIN as in the real game, then use them to sign in on any device.
Practice has its own names and sign-in, so the same name can be used in both. Each
game is a file in `data/practice/`, never backed up. It is removed after 30 days
without a move, or sooner if there are more than 50. A forgotten practice PIN can't
be reset; start another game under a different name.

**From the command line**, for playing with other people or testing the bots:

```bash
uv run diplomacy-web practice
```

This prints a link to a throwaway game with every seat but one filled by bots. It works on
this computer and on phones on the same network. Join as a player would, and it
starts straight away. Bots submit within a second or so,
so each turn resolves when you submit. The game is in `data/practice.db`, apart
from the real game, and is never backed up.

| Option | Purpose |
|---|---|
| `--restart` | From a second terminal, start the running game again with the same players and new powers |
| `--new` | Discard the last practice game; otherwise it carries on |
| `--players 2` | With `--new`, use one of the smaller setups above |
| `--style random` | Bots give any legal orders, which turns up odd positions |
| `--bots N` | Fill fewer seats, to test with other people |
| `--port N` | Use this port, not 5051 or the first free one |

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
- The game ends when someone holds 18 centres (see above for fewer players), or all
  survivors vote for a draw.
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
