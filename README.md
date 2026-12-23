# LockOut-Bot

Discord bot for running Codeforces lockout matches and knockout tournaments. We use it for CP Royale on the NJACK CP Discord server.

In a lockout match, both players get the same set of problems. The first person to get an accepted submission on a problem takes its points, and the problem is locked for the other player. The bot picks problems neither player has solved, watches Codeforces for submissions, keeps the score, and posts results. In a tournament it also reports each result to a Challonge bracket.

This is a fork of [iMayankGaurav/LockOut-Bot](https://github.com/iMayankGaurav/LockOut-Bot), which moved the original [Lockout Bot](https://github.com/pseudocoder10/Lockout-Bot) to slash commands and discord.py 2.

## Tournament matches

Tournament matches follow the CP Royale format:

- 5 problems. The ratings start at a base rating and go up by 100 each (for example 1200, 1300, 1400, 1500, 1600).
- The problems are worth 100, 200, 300, 400 and 500 points.
- 40 minutes.
- More points wins. If points are equal, the player whose last solve came earlier wins.

To play your bracket match, run `/tournament duel @opponent <rating>`. Your opponent gets Accept and Decline buttons. Accepting means you both agree on the difficulty. If you can't agree, an organiser starts the match with `/tournament admin_duel @player1 @player2 <rating>`, choosing the rating based on both players' ratings.

When the match ends, the bot posts the final score and the winner, and says when a tie on points was decided by time. It then posts a recap: every solve with the minute it came in, and a chart of both players' points over the match.

If you set up the tournament in the bot (`/tournament setup` and `/tournament begin`), it creates the Challonge bracket, checks that the two players are paired in it, and reports each result there automatically. If no tournament is set up in the bot, `duel` and `admin_duel` still work as standalone matches. You can also link a bracket you made on challonge.com yourself (see [Linking a Challonge bracket](#linking-a-challonge-bracket)); the bot then reports results to it. Otherwise organisers record the results on Challonge themselves. If points and times are both equal, the match is a draw and has to be replayed.

The format values are in `constants.py` (`DUEL_*`) if you need to change them.

## Commands

Type `/` in Discord to see every command with its options. The ones you'll use most:

| Command | What it does |
|---|---|
| `/handle identify <handle>` | Link your Codeforces handle. There's no ownership check; a handle can only be linked to one member, and organisers fix mistakes with `/handle remove` and `/handle set`. |
| `/handle import <file>` | Link everyone at once from the registration form exported as CSV (admin). The bot finds the Discord username and Codeforces handle columns, links what it can, and sends back a report of rows it couldn't match. |
| `/handle set @user <handle>` | Link a handle for someone else (admin). |
| `/tournament setup` | Create a tournament: single elimination, double elimination or Swiss (admin). |
| `/tournament register` | Join the tournament before it starts. |
| `/tournament begin` | First run creates the Challonge bracket and opens predictions. Second run starts the tournament (admin). |
| `/tournament matches` | List the open bracket matches. |
| `/tournament live` | Every match running in the server: players, score, problems left, end time and channel. |
| `/tournament void @player [replay] [reason]` | Cancel a running match with no result or rating change, e.g. after a judge problem. With `replay`, it restarts at once with the same settings and fresh problems (admin). |
| `/tournament duel` / `admin_duel` | Start an official tournament match (see above). |
| `/tournament bracket [refresh]` | The linked Challonge bracket: open matches, latest results and who is waiting for an opponent. `refresh` re-reads Challonge first (admin). |
| `/tournament challonge_link <participant> @user` | Tell the bot which Discord member a Challonge player is (admin). |
| `/tournament forcewin <handle> <scores>` | Advance a player without a match, e.g. for a no-show (admin). |
| `/tournament match_invalidate <n>` | Undo a reported result, along with the matches that depended on it (admin). |
| `/match challenge @user <rating>` | Casual 1v1 match outside the tournament. |
| `/round challenge @user ...` | Casual round for up to 5 players with your own problem count, ratings and points. |
| `/match ranklist` | Server Elo leaderboard. |
| `/profile [@user] [opponent]` | Matches played, wins/draws/losses, average points, hardest and fastest solve. With `opponent`, the head-to-head record. |
| `/practice [rating] [duration]` | Solo practice in the tournament format (5 problems, 100 to 500 points), new problems only, no rating change. With no rating, it starts a bit below your Codeforces rating. |

Players can't cancel a match they're in; only solo practice rounds can be cancelled by the player.

"Admin" means the Manage Server permission, one of the roles listed in `ADMIN_PRIVILEGE_ROLES`, or a Discord user ID listed in `ADMIN_USER_IDS` (both in `constants.py`). To copy someone's ID, turn on Developer Mode in Discord settings, then right-click their name and choose Copy User ID.

A few maintenance commands use the `.` prefix and only work for the user IDs in `OWNERS` (`constants.py`):

- `.update_db`: pull new problems from Codeforces.
- `.updateratings`: refresh players' Codeforces ratings.
- `.backup`: dump the database.

## Running it yourself

You need a Discord bot, and either Docker or Python 3.10+ with PostgreSQL. A Challonge API key is only needed if the bot runs the bracket (`/tournament setup`).

1. Create a bot in the [Discord developer portal](https://discord.com/developers/applications).
   - Turn on the **Message Content** intent. Match setup asks for some values in chat, and the bot won't connect without this intent.
   - Invite the bot with the `bot` and `applications.commands` scopes.
2. Create a PostgreSQL database and a user for the bot. The bot creates its own tables on first start.
3. Install the dependencies:

   ```bash
   git clone https://github.com/Nightwings24/LockOut-Bot.git
   cd LockOut-Bot
   pip install -r requirements.txt
   ```

4. Create a `.env` file in the project folder:

   ```
   LOCKOUT_BOT_TOKEN=your-discord-bot-token
   LOGGING_CHANNEL=id-of-a-channel-for-bot-logs
   DB_NAME=lockout
   DB_USERNAME=lockout
   DB_PASSWORD=...
   CHALLONGE_KEY=your-challonge-api-key
   # Where PostgreSQL runs, if not 127.0.0.1:5432
   DB_HOST=
   DB_PORT=
   ```

   Optional:

   ```
   # Private channel for organiser alerts (fast solves); defaults to LOGGING_CHANNEL
   ALERT_CHANNEL=
   # Only pick problems from contests held in or after this year
   PROBLEM_MIN_YEAR=2018
   # Seconds between Codeforces API requests (default 0.5)
   CF_API_MIN_INTERVAL=
   # Live page for spectators (see below)
   WEB_PORT=
   WEB_HOST=
   WEB_TITLE=
   WEB_GUILD=
   ```

5. Put your Discord user ID in `OWNERS` in `constants.py`.
6. Start the bot:

   ```bash
   python main.py
   ```

   To keep it running on a server and restart it after a crash or reboot, use the systemd unit in `deploy/lockout-bot.service` (instructions are at the top of the file).

### With Docker

`compose.yaml` runs the bot and PostgreSQL together, so steps 2, 3 and 6 above aren't needed. Fill in `.env` as in step 4 (leave `DB_HOST` and `DB_PORT` out), set `OWNERS`, then:

```bash
docker compose up -d --build
docker compose logs -f bot
```

The database is kept in a Docker volume, and backups are written to `data/backup` on the host. After pulling new code, run `docker compose up -d --build` again.

On first start the bot downloads the Codeforces problem set, which takes about 10 seconds. It skips problems whose names aren't in English. After that:

- Matches are checked every 20 seconds.
- New problems are pulled every day at 08:00 IST.
- Player ratings are refreshed every hour.
- The database is backed up every 6 hours with `pg_dump`, so install the PostgreSQL client tools if you want backups.

Errors and job status go to `LOGGING_CHANNEL`.

If Codeforces stops responding for more than 2 minutes during matches, the bot tells the players that the clock is paused. When Codeforces is back, it adds the lost minutes to every running match.

### Live page for spectators

Set `WEB_PORT` (for example `8080`) and the bot serves a scoreboard of every running match at `http://<host>:<port>/`. It shows each player's score, which problems are solved and by whom, and the time left, and refreshes every 10 seconds. Only Codeforces handles appear on it, never Discord names. The page title comes from `WEB_TITLE`, and `WEB_GUILD` limits it to one server's matches.

By default it listens on `127.0.0.1` only. Set `WEB_HOST=0.0.0.0` to open it to the network, or put it behind a reverse proxy. With Docker, uncomment the `ports` lines in `compose.yaml`. The page itself is `web/live.html`, and the data behind it is at `/api/live` as JSON.

### Linking a Challonge bracket

If you run the bracket on challonge.com yourself, the bot can read it and report results to it:

1. Create an app in the Challonge developer portal (connect.challonge.com) and set its OAuth URL. Put `CHALLONGE_CLIENT_ID`, `CHALLONGE_CLIENT_SECRET` and, if it isn't the GitHub repo, `CHALLONGE_REDIRECT_URI` in `.env`.
2. Set `CHALLONGE_TOURNAMENT` to the bracket's URL slug (the part after `challonge.com/`) and `CHALLONGE_GUILD` to your server's ID.
3. Run `python scripts/challonge_auth.py`, open the link it prints while logged in as the account that created the bracket, and click Authorize. Then run `python scripts/challonge_auth.py <address you landed on>`.
4. Link each Challonge player to their Discord account with `/tournament challonge_link`.

When a 1v1 between two linked players ends, the bot finds their open match in the bracket and sends the score, with the winner advancing. Full draws are not sent; the bot asks organisers to replay. `/tournament bracket` shows the bracket in Discord, and the live page shows the open matches and latest results under the running games.

Challonge's free plan allows 500 API requests a month, so the bot counts every request and stops at `CHALLONGE_MONTHLY_LIMIT` (450 by default). Reads stop `CHALLONGE_REPORT_RESERVE` (100) requests earlier, so reporting results keeps working. The bracket is saved in `data/challonge/` and only re-read while matches are running, at most every `CHALLONGE_CACHE_MINUTES` (10), or after a result was reported. An idle bracket costs nothing, and the live page never calls Challonge itself. A reported match costs 1 request.

### Fast-solve alerts

When a player in a match solves a problem much faster than its rating suggests, the bot posts a private note to `ALERT_CHANNEL` with the time taken, the player's rating and a link to the submission, so an organiser can take a look. It is a hint, not proof: strong players are fast, and problems well below a player's rating are never flagged. The thresholds are the `FAST_SOLVE_*` settings in `constants.py`; set `FAST_SOLVE_ALERTS = False` to turn the alerts off.

### Excluding problem setters

The bot never gives a player a problem that either player has already submitted to. If a participant has set Codeforces rounds, you can also keep problems from those contests out of their matches. Create `data/authors.json` mapping contest IDs to the setters' handles:

```json
{
  "1915": ["some_setter", "another_setter"],
  "1986": ["some_setter"]
}
```

The file is read each time a match picks problems, so changes apply without a restart. Without the file, no contests are excluded.

## Credits

- Original bot: [pseudocoder10/Lockout-Bot](https://github.com/pseudocoder10/Lockout-Bot), MIT licensed. See `LICENSE`.
- Slash-command rewrite: [iMayankGaurav](https://github.com/iMayankGaurav/LockOut-Bot).
- Inspired by the [TLE](https://github.com/cheran-senthil/TLE) bot and the lockout streams by ecnerwala and scott_wu.
- Elo calculation is based on [FigBug/Multiplayer-ELO](https://github.com/FigBug/Multiplayer-ELO).
